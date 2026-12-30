"""Idempotent loader for grade scales and DRAFT rulebooks from YAML seed files.

Usage:
    python backend/scripts/load_rulebooks.py [--dry-run] [--standard N]

Never inserts students, marks, or users.
"""
from __future__ import annotations

import argparse
import asyncio
import sys
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any, Optional

import yaml
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.date_utils import get_current_academic_year
from app.database import AsyncSessionLocal
from app.models.exam_type import ExamType
from app.models.result_scheme import (
    GradeBand,
    GradingScale,
    ResultScheme,
    SchemeComponent,
    SchemeExam,
    SchemeExamSource,
    SchemeSubject,
    SchemeSubjectGroup,
)
from app.models.subject import Subject

DEFAULT_SEED_DIR = BACKEND_DIR / "seed"

# Bidirectional alias groups for matching subject names in the database.
SUBJECT_ALIAS_GROUPS: tuple[tuple[str, ...], ...] = (
    ("maths", "mathematics", "math"),
    ("work experience", "karyanubhav", "work_experience"),
    ("water safety", "jal suraksha", "ws", "w.s", "w.s."),
    ("pe", "p.e", "sharirik shikshan", "physical education"),
    ("art", "drawing", "kala", "kalaa"),
    ("r.s.p", "rsp"),
    ("environmental studies", "evs", "parisar abhayaas", "aaplya sabhovtaalche jag"),
    ("social science", "s science", "social.science", "sst"),
)

EXAM_TYPE_ALIAS_GROUPS: tuple[tuple[str, ...], ...] = (
    ("sem i", "sem 1", "semester 1", "semester i"),
    ("sem ii", "sem 2", "semester 2", "semester ii"),
    ("annual", "final"),
    ("pat", "pat-3", "pat 3"),
)


def _norm(name: str) -> str:
    return " ".join(name.strip().lower().split())


def _build_alias_lookup(
    rows: list[Any],
    name_attr: str,
    alias_groups: tuple[tuple[str, ...], ...],
) -> dict[str, Any]:
    """Map normalized canonical names and aliases to DB rows."""
    by_norm = {_norm(getattr(r, name_attr)): r for r in rows}
    lookup = dict(by_norm)
    for group in alias_groups:
        matched = next((by_norm[k] for k in group if k in by_norm), None)
        if matched is not None:
            for k in group:
                lookup.setdefault(k, matched)
    return lookup


@dataclass
class LoadReport:
    academic_year: str
    dry_run: bool
    missing_subjects: list[str] = field(default_factory=list)
    missing_exam_types: list[str] = field(default_factory=list)
    scales_created: list[str] = field(default_factory=list)
    scales_reused: list[str] = field(default_factory=list)
    schemes_created: list[str] = field(default_factory=list)
    schemes_skipped: list[str] = field(default_factory=list)

    @property
    def has_missing(self) -> bool:
        return bool(self.missing_subjects or self.missing_exam_types)


def _format_standard_report(spec: dict[str, Any], academic_year: str, status_note: str) -> str:
    std = spec["class_name"]
    subjects = spec.get("subjects", [])
    exams = spec.get("exams", [])
    total_marks = sum(
        Decimal(str(s.get("max_marks", 0)))
        for s in subjects
        if s.get("counts_in_total", True) and s.get("kind", "SCORED") == "SCORED"
    )
    final_exam = next((e["exam_type"] for e in exams if e.get("is_final")), "None")

    lines = [
        f"Standard {std} ({academic_year}) [{status_note}]:",
        f"  Subjects ({len(subjects)}), Total scored max: {total_marks}, Final exam: {final_exam}",
        f"  Overall pass_percent: {spec.get('pass_percent', 35)}%",
    ]
    for s in subjects:
        parts = ", ".join(f"{c['code']}({c['max_marks']})" for c in s.get("components", []))
        if not s.get("counts_in_pass", True):
            pass_rule = "counts_in_pass=false"
        elif s.get("pass_marks") is not None:
            pass_rule = f"pass_marks={s['pass_marks']}"
        else:
            pass_rule = f"pass_percent={s.get('pass_percent', spec.get('pass_percent', 35))}%"
        lines.append(
            f"    - {s['name']} [{s.get('kind', 'SCORED')}, {pass_rule}]: {parts}"
        )
    return "\n".join(lines)


async def load_rulebooks(
    session: AsyncSession,
    *,
    dry_run: bool = False,
    standard: Optional[str] = None,
    seed_dir: Optional[Path] = None,
) -> LoadReport:
    root = seed_dir or DEFAULT_SEED_DIR
    scales_file = root / "grade_scales.yaml"
    rulebooks_dir = root / "rulebooks"

    scales_data = yaml.safe_load(scales_file.read_text(encoding="utf-8")) or {}
    scale_specs: list[dict[str, Any]] = scales_data.get("scales", [])

    rulebook_files = sorted(rulebooks_dir.glob("*.yaml"))
    if standard is not None:
        target_std = str(standard).strip()
        rulebook_files = [
            f for f in rulebook_files
            if str((yaml.safe_load(f.read_text(encoding="utf-8")) or {}).get("class_name", "")).strip() == target_std
        ]
        if not rulebook_files:
            raise ValueError(f"No rulebook YAML found for standard {target_std!r} in {rulebooks_dir}")

    raw_specs: list[dict[str, Any]] = [
        yaml.safe_load(f.read_text(encoding="utf-8")) for f in rulebook_files
    ]
    rulebook_specs: list[dict[str, Any]] = []
    for spec in raw_specs:
        if not spec.get("enabled", True):
            print(f"Skipping Std {spec.get('class_name')}: disabled (enabled: false).")
            continue
        rulebook_specs.append(spec)

    academic_year = get_current_academic_year()
    report = LoadReport(academic_year=academic_year, dry_run=dry_run)

    # Load existing DB Subjects and ExamTypes
    db_subjects = list((await session.execute(select(Subject))).scalars().all())
    db_exam_types = list((await session.execute(select(ExamType))).scalars().all())
    subject_lookup = _build_alias_lookup(db_subjects, "subject_name", SUBJECT_ALIAS_GROUPS)
    exam_type_lookup = _build_alias_lookup(db_exam_types, "name", EXAM_TYPE_ALIAS_GROUPS)

    # Pre-validate every referenced Subject and enabled ExamType before any write
    missing_subj_set: list[str] = []
    missing_exam_set: list[str] = []
    for spec in rulebook_specs:
        for s in spec.get("subjects", []):
            if s.get("optional", False):
                continue
            if _norm(s["name"]) not in subject_lookup and s["name"] not in missing_subj_set:
                missing_subj_set.append(s["name"])
        for e in spec.get("exams", []):
            if not e.get("enabled", True) or e.get("quick_setup_only", False):
                continue
            if _norm(e["exam_type"]) not in exam_type_lookup and e["exam_type"] not in missing_exam_set:
                missing_exam_set.append(e["exam_type"])
            for sf in e.get("subject_filter") or []:
                if _norm(sf) not in subject_lookup and sf not in missing_subj_set:
                    missing_subj_set.append(sf)

    report.missing_subjects = missing_subj_set
    report.missing_exam_types = missing_exam_set
    if report.has_missing:
        if report.missing_subjects:
            print("Missing subjects in DB:", ", ".join(report.missing_subjects))
        if report.missing_exam_types:
            print("Missing exam types in DB:", ", ".join(report.missing_exam_types))
        print("Aborting without writing any changes.")
        return report

    # Load or reuse GradingScales
    existing_scales = list((await session.execute(select(GradingScale))).scalars().all())
    scale_by_name: dict[str, GradingScale] = {s.name: s for s in existing_scales}

    for sc_spec in scale_specs:
        sc_name = sc_spec["name"]
        if sc_name in scale_by_name:
            report.scales_reused.append(sc_name)
            continue
        report.scales_created.append(sc_name)
        if not dry_run:
            scale = GradingScale(name=sc_name, basis=sc_spec["basis"])
            session.add(scale)
            await session.flush()
            for idx, b in enumerate(sc_spec.get("bands", []), start=1):
                session.add(
                    GradeBand(
                        scale_id=scale.id,
                        grade=b["grade"],
                        min_value=Decimal(str(b["min_value"])),
                        remark=b.get("remark"),
                        grade_point=(
                            Decimal(str(b["grade_point"]))
                            if b.get("grade_point") is not None
                            else None
                        ),
                        is_fail=bool(b.get("is_fail", False)),
                        sort_order=int(b.get("sort_order", idx)),
                    )
                )
            scale_by_name[sc_name] = scale

    # Load each rulebook as DRAFT if no DRAFT exists for (class_name, academic_year)
    for spec in rulebook_specs:
        class_name = str(spec["class_name"])
        existing_draft = (
            await session.execute(
                select(ResultScheme).where(
                    ResultScheme.class_name == class_name,
                    ResultScheme.academic_year == academic_year,
                    ResultScheme.status == "DRAFT",
                )
            )
        ).scalar_one_or_none()

        if existing_draft is not None:
            report.schemes_skipped.append(class_name)
            print(f"Skipping Std {class_name} ({academic_year}): DRAFT already exists (id={existing_draft.id}).")
            print(_format_standard_report(spec, academic_year, "SKIPPED - DRAFT EXISTS"))
            continue

        report.schemes_created.append(class_name)
        if dry_run:
            print(_format_standard_report(spec, academic_year, "DRY RUN - WOULD CREATE"))
            continue

        max_ver = (
            await session.execute(
                select(func.max(ResultScheme.version)).where(
                    ResultScheme.class_name == class_name,
                    ResultScheme.academic_year == academic_year,
                )
            )
        ).scalar_one_or_none()
        next_version = (max_ver or 0) + 1

        overall_scale_name = spec.get("overall_scale")
        overall_scale = scale_by_name.get(overall_scale_name) if overall_scale_name else None

        scheme = ResultScheme(
            class_name=class_name,
            academic_year=academic_year,
            version=next_version,
            name=spec.get("name") or f"Std {class_name} {academic_year}",
            status="DRAFT",
            overall_scale_id=overall_scale.id if overall_scale else None,
            pass_percent=Decimal(str(spec.get("pass_percent", 35))),
            percent_decimals=int(spec.get("percent_decimals", 2)),
            rounding_mode=spec.get("rounding_mode", "HALF_UP"),
            rank_scope=spec.get("rank_scope", "SECTION"),
            rank_basis=spec.get("rank_basis", "PERCENT"),
            rank_include_failed=bool(spec.get("rank_include_failed", True)),
            missing_source_policy=spec.get("missing_source_policy", "TREAT_AS_ZERO"),
        )
        session.add(scheme)
        await session.flush()

        # Create SchemeExams (skip disabled exams)
        exam_by_name: dict[str, SchemeExam] = {}
        direct_exams: list[SchemeExam] = []
        enabled_exams = [
            e
            for e in spec.get("exams", [])
            if e.get("enabled", True) and not e.get("quick_setup_only", False)
        ]
        for idx, ex_spec in enumerate(enabled_exams, start=1):
            et = exam_type_lookup[_norm(ex_spec["exam_type"])]
            ex_scale_name = ex_spec.get("grade_scale")
            ex_scale = scale_by_name.get(ex_scale_name) if ex_scale_name else None

            subj_filter_str: Optional[str] = None
            if ex_spec.get("subject_filter"):
                sf_ids = [str(subject_lookup[_norm(n)].id) for n in ex_spec["subject_filter"]]
                subj_filter_str = ",".join(sf_ids)

            comp_filter_str: Optional[str] = None
            if ex_spec.get("component_filter"):
                comp_filter_str = ",".join(ex_spec["component_filter"])

            se = SchemeExam(
                scheme_id=scheme.id,
                exam_type_id=et.id,
                kind=ex_spec.get("kind", "DIRECT"),
                display_order=int(ex_spec.get("display_order", idx)),
                method=ex_spec.get("method"),
                normalize_to=(
                    Decimal(str(ex_spec["normalize_to"]))
                    if ex_spec.get("normalize_to") is not None
                    else None
                ),
                best_of_n=ex_spec.get("best_of_n"),
                subject_round_decimals=ex_spec.get("subject_round_decimals"),
                subject_round_mode=ex_spec.get("subject_round_mode"),
                is_final=bool(ex_spec.get("is_final", False)),
                component_filter=comp_filter_str,
                subject_filter=subj_filter_str,
                grade_scale_id=ex_scale.id if ex_scale else None,
                pass_marks=(
                    Decimal(str(ex_spec["pass_marks"]))
                    if ex_spec.get("pass_marks") is not None
                    else None
                ),
            )
            session.add(se)
            await session.flush()
            exam_by_name[_norm(ex_spec["exam_type"])] = se
            if se.kind == "DIRECT":
                direct_exams.append(se)

        # Link SchemeExamSource for DERIVED exams
        for ex_spec in enabled_exams:
            if ex_spec.get("kind") == "DERIVED":
                derived_se = exam_by_name[_norm(ex_spec["exam_type"])]
                for src_item in ex_spec.get("sources", []):
                    if isinstance(src_item, dict):
                        src_name = src_item["exam_type"]
                        weight = Decimal(str(src_item["weight"])) if src_item.get("weight") is not None else None
                    else:
                        src_name = str(src_item)
                        weight = None
                    src_se = exam_by_name[_norm(src_name)]
                    session.add(
                        SchemeExamSource(
                            derived_exam_id=derived_se.id,
                            source_exam_id=src_se.id,
                            weight=weight,
                        )
                    )

        # Create SchemeSubjectGroups (if any)
        group_by_code: dict[str, SchemeSubjectGroup] = {}
        for g_idx, grp_spec in enumerate(spec.get("groups", []), start=1):
            grp_code = grp_spec["code"].strip().upper()
            grp = SchemeSubjectGroup(
                scheme_id=scheme.id,
                code=grp_code,
                name_en=grp_spec["name_en"],
                name_mr=grp_spec.get("name_mr"),
                counts_in_total=bool(grp_spec.get("counts_in_total", True)),
                counts_in_pass=bool(grp_spec.get("counts_in_pass", True)),
                pass_percent=(
                    Decimal(str(grp_spec["pass_percent"]))
                    if grp_spec.get("pass_percent") is not None
                    else None
                ),
                pass_marks=(
                    Decimal(str(grp_spec["pass_marks"]))
                    if grp_spec.get("pass_marks") is not None
                    else None
                ),
                display_order=int(grp_spec.get("display_order", g_idx)),
            )
            session.add(grp)
            await session.flush()
            group_by_code[grp_code] = grp

        # Create SchemeSubjects & SchemeComponents on each DIRECT exam
        for idx, subj_spec in enumerate(spec.get("subjects", []), start=1):
            db_subj = subject_lookup.get(_norm(subj_spec["name"]))
            if db_subj is None:
                continue
            subj_scale_name = subj_spec.get("grade_scale")
            subj_scale = scale_by_name.get(subj_scale_name) if subj_scale_name else None
            grp_code = subj_spec.get("group_code")
            grp_obj = group_by_code.get(grp_code.strip().upper()) if grp_code else None

            session.add(
                SchemeSubject(
                    scheme_id=scheme.id,
                    subject_id=db_subj.id,
                    kind=subj_spec.get("kind", "SCORED"),
                    slot_code=subj_spec.get("slot_code"),
                    counts_in_total=bool(subj_spec.get("counts_in_total", True)),
                    max_marks=(
                        Decimal(str(subj_spec["max_marks"]))
                        if subj_spec.get("max_marks") is not None
                        else None
                    ),
                    pass_percent=(
                        Decimal(str(subj_spec["pass_percent"]))
                        if subj_spec.get("pass_percent") is not None
                        else None
                    ),
                    pass_marks=(
                        Decimal(str(subj_spec["pass_marks"]))
                        if subj_spec.get("pass_marks") is not None
                        else None
                    ),
                    counts_in_pass=bool(subj_spec.get("counts_in_pass", True)),
                    show_grade=(
                        True
                        if subj_spec.get("kind", "SCORED") == "GRADE_ONLY"
                        else bool(subj_spec.get("show_grade", True))
                    ),
                    grade_scale_id=subj_scale.id if subj_scale else None,
                    group_id=grp_obj.id if grp_obj else None,
                    display_order=int(subj_spec.get("display_order", idx)),
                )
            )

            for se in direct_exams:
                for c_idx, comp_spec in enumerate(subj_spec.get("components", []), start=1):
                    session.add(
                        SchemeComponent(
                            scheme_exam_id=se.id,
                            subject_id=db_subj.id,
                            code=comp_spec["code"],
                            display_label=comp_spec.get("label", comp_spec["code"]),
                            max_marks=Decimal(str(comp_spec["max_marks"])),
                            include_in_total=bool(comp_spec.get("include_in_total", True)),
                            include_in_pass=bool(comp_spec.get("include_in_pass", True)),
                            is_required=bool(comp_spec.get("is_required", True)),
                            display_order=int(comp_spec.get("display_order", c_idx)),
                        )
                    )

        await session.flush()
        print(_format_standard_report(spec, academic_year, f"CREATED DRAFT v{next_version}"))

    if not dry_run:
        await session.commit()
    return report


async def _run_cli(dry_run: bool, standard: Optional[str]) -> int:
    async with AsyncSessionLocal() as session:
        report = await load_rulebooks(session, dry_run=dry_run, standard=standard)
        return 1 if report.has_missing else 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Load Std 1-9 rulebooks as DRAFT.")
    parser.add_argument("--dry-run", action="store_true", help="Validate and print report without writing.")
    parser.add_argument("--standard", type=str, default=None, help="Load only standard N (e.g. 1, 2, 9).")
    args = parser.parse_args()
    return asyncio.run(_run_cli(dry_run=args.dry_run, standard=args.standard))


if __name__ == "__main__":
    raise SystemExit(main())
