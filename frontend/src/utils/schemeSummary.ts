import type {
  GradingScaleDTO,
  ResultSchemeDetailDTO,
  SchemeExamDTO,
} from '../api/results';

export interface ExamSummaryData {
  examTypeId: number;
  examName: string;
  isDerived: boolean;
  isFinal: boolean;
  method?: string | null;
  sourceNames: string[];
  grandMax: number;
  rankBasis: 'PERCENT' | 'TOTAL';
  itemLines: string[];
  passRules: string[];
  overallGradeLine: string;
  ownGradeTablesLine: string | null;
  subjectGradesLine: string | null;
  groupTotalsNote: string | null;
  passFailLine: string;
}

export function buildExamSummary(
  scheme: ResultSchemeDetailDTO,
  ex: SchemeExamDTO,
  scales: GradingScaleDTO[],
  examNameById: Map<number, string>,
  subjectNameById: Map<number, string>,
): ExamSummaryData {
  const exName = examNameById.get(ex.exam_type_id) || `Exam ${ex.exam_type_id}`;
  const examScale =
    (ex.grade_scale_id ? scales.find((s) => s.id === ex.grade_scale_id) : null) ||
    scheme.overall_scale ||
    null;
  const rulebookScaleName = scheme.overall_scale ? scheme.overall_scale.name : 'None';
  const overallScaleName = examScale ? examScale.name : 'None';
  const showPF = ex.show_pass_fail !== false;
  const overallGradeLine = `Overall grade table: ${overallScaleName}`;

  if (ex.kind === 'DERIVED') {
    const sourceNames = (ex.sources || []).map((src) => {
      const srcSe = scheme.exams.find((e) => e.id === src.source_exam_id);
      return srcSe
        ? examNameById.get(srcSe.exam_type_id) || String(srcSe.exam_type_id)
        : String(src.source_exam_id ?? src.source_exam_type_id);
    });
    const ownScaleEntries: string[] = [];
    if (showPF) {
      for (const ss of scheme.subjects) {
        if (!ss.grade_scale_id) continue;
        const sScale = scales.find((sc) => sc.id === ss.grade_scale_id);
        if (!sScale) continue;
        const sName = subjectNameById.get(ss.subject_id) || `Subject ${ss.subject_id}`;
        ownScaleEntries.push(`${sName} = ${sScale.name}`);
      }
    }
    const gradeShownNames: string[] = [];
    if (showPF) {
      for (const ss of scheme.subjects) {
        if (ss.kind === 'GRADE_ONLY' || (ss.show_grade !== false && !ss.group_id)) {
          gradeShownNames.push(subjectNameById.get(ss.subject_id) || `Subject ${ss.subject_id}`);
        }
      }
    }
    const hasGroups = (scheme.groups || []).length > 0;
    return {
      examTypeId: ex.exam_type_id,
      examName: exName,
      isDerived: true,
      isFinal: Boolean(ex.is_final),
      method: ex.method,
      sourceNames,
      grandMax: 0,
      rankBasis: scheme.rank_basis,
      itemLines: [],
      passRules: [],
      overallGradeLine,
      ownGradeTablesLine:
        showPF && ownScaleEntries.length > 0
          ? `Own grade tables (used in all exams that show subject grades): ${ownScaleEntries.join(', ')}, other subjects = ${rulebookScaleName}`
          : null,
      subjectGradesLine: showPF
        ? `Subject grades shown for: ${gradeShownNames.length > 0 ? gradeShownNames.join(', ') : 'None'}`
        : 'Subject grades: not shown, only the overall grade',
      groupTotalsNote: hasGroups ? 'Group totals only' : null,
      passFailLine: `Pass/Fail shown: ${showPF ? 'Yes' : 'No'}`,
    };
  }

  const groups = scheme.groups || [];
  const groupById = new Map(groups.map((g) => [g.id, g]));
  const subjTotals = new Map<number, number>();
  for (const c of ex.components) {
    if (c.include_in_total) {
      subjTotals.set(c.subject_id, (subjTotals.get(c.subject_id) ?? 0) + Number(c.max_marks));
    }
  }
  const activeSubjs = scheme.subjects.filter((s) => (subjTotals.get(s.subject_id) ?? 0) > 0);
  const slotMax = new Map<string, number>();
  const seenGroups = new Set<number>();
  let grandMax = 0;
  const itemLines: string[] = [];
  const passRules: string[] = [];
  const ownScaleEntries: string[] = [];
  const gradeShownNames: string[] = [];

  for (const ss of activeSubjs) {
    const sName = subjectNameById.get(ss.subject_id) || `Subject ${ss.subject_id}`;
    const tot = subjTotals.get(ss.subject_id) ?? 0;
    const sScale = ss.grade_scale_id ? scales.find((sc) => sc.id === ss.grade_scale_id) : null;
    if (showPF && sScale) {
      ownScaleEntries.push(`${sName} = ${sScale.name}`);
    }
    if (ss.kind === 'GRADE_ONLY') {
      if (showPF) gradeShownNames.push(sName);
      itemLines.push(`${sName}: ${tot} (grade only${sScale ? `, ${sScale.name}` : ''})`);
      continue;
    }
    if (ss.group_id && groupById.has(ss.group_id)) {
      if (!seenGroups.has(ss.group_id)) {
        seenGroups.add(ss.group_id);
        const grp = groupById.get(ss.group_id)!;
        const members = activeSubjs.filter((m) => m.group_id === grp.id);
        const grpTot = members.reduce((sum, m) => sum + (subjTotals.get(m.subject_id) ?? 0), 0);
        if (grp.counts_in_total) grandMax += grpTot;
        itemLines.push(
          `${grp.name_en} (${members.map((m) => subjectNameById.get(m.subject_id) || m.subject_id).join(' + ')}): ${grpTot}`,
        );
        if (showPF && grp.counts_in_pass) {
          const minVal = grp.pass_marks != null ? `${grp.pass_marks} marks` : `${scheme.pass_percent}%`;
          passRules.push(`${grp.name_en} (${minVal})`);
        }
      }
      continue;
    }
    itemLines.push(`${sName}: ${tot}`);
    if (showPF && ss.show_grade !== false) {
      gradeShownNames.push(sName);
    }
    if (ss.counts_in_total) {
      const sk = (ss.slot_code || '').trim().toUpperCase();
      if (!sk) grandMax += tot;
      else slotMax.set(sk, Math.max(slotMax.get(sk) ?? 0, tot));
    }
    if (showPF && ss.counts_in_pass !== false) {
      const minVal = ss.pass_marks != null ? `${ss.pass_marks} marks` : `${scheme.pass_percent}%`;
      passRules.push(`${sName} (${minVal})`);
    }
  }
  slotMax.forEach((v) => {
    grandMax += v;
  });

  return {
    examTypeId: ex.exam_type_id,
    examName: exName,
    isDerived: false,
    isFinal: Boolean(ex.is_final),
    sourceNames: [],
    grandMax,
    rankBasis: scheme.rank_basis,
    itemLines,
    passRules,
    overallGradeLine,
    ownGradeTablesLine:
      showPF && ownScaleEntries.length > 0
        ? `Own grade tables (used in all exams that show subject grades): ${ownScaleEntries.join(', ')}, other subjects = ${rulebookScaleName}`
        : null,
    subjectGradesLine: showPF
      ? `Subject grades shown for: ${gradeShownNames.length > 0 ? gradeShownNames.join(', ') : 'None'}`
      : 'Subject grades: not shown, only the overall grade',
    groupTotalsNote: seenGroups.size > 0 ? 'Group totals only' : null,
    passFailLine: `Pass/Fail shown: ${showPF ? 'Yes' : 'No'}`,
  };
}
