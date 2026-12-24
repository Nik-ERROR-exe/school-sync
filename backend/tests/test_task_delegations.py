import pytest
from fastapi import Depends, FastAPI
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, require_any_module, require_module
from app.core.modules import ModuleKey
from app.core.security import create_access_token, get_password_hash
from app.main import app
from app.models.task_delegation import TaskDelegation
from app.models.teacher import Teacher


async def _make_user(
    db: AsyncSession,
    *,
    email: str,
    name: str,
    role: str = "TEACHER",
    status: str = "ACTIVE",
    teacher_id: str | None = None,
) -> Teacher:
    user = Teacher(
        teacher_id=teacher_id,
        name=name,
        email=email,
        password_hash=get_password_hash("Secret123!"),
        role=role,
        status=status,
        max_lectures_per_day=4,
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return user


def _auth_header(user: Teacher) -> dict[str, str]:
    token = create_access_token({"sub": str(user.id), "role": user.role})
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_delegation_lifecycle_and_audit_history(db: AsyncSession, async_client):
    admin = await _make_user(
        db, email="admin@school.edu", name="Admin", role="ADMIN", teacher_id="ADM001"
    )
    t1 = await _make_user(
        db, email="t1@school.edu", name="Teacher One", role="TEACHER", teacher_id="T001"
    )
    t2 = await _make_user(
        db, email="t2@school.edu", name="Teacher Two", role="TEACHER", teacher_id="T002"
    )

    # Initially all 10 modules have holder = null
    r_list = await async_client.get(
        "/api/v1/admin/delegations/", headers=_auth_header(admin)
    )
    assert r_list.status_code == 200, r_list.text
    items = r_list.json()
    assert len(items) == len(ModuleKey)
    assert {i["module_key"] for i in items} == {m.value for m in ModuleKey}
    assert all(i["holder"] is None for i in items)

    # Assign CLASSES to t1 and STUDENTS to t1 (one teacher can hold many modules)
    r_assign1 = await async_client.put(
        "/api/v1/admin/delegations/CLASSES",
        json={"teacher_id": t1.id, "note": "Temp duty"},
        headers=_auth_header(admin),
    )
    assert r_assign1.status_code == 200, r_assign1.text
    assert r_assign1.json()["holder"]["id"] == t1.id
    assert r_assign1.json()["holder"]["note"] == "Temp duty"

    r_assign2 = await async_client.put(
        "/api/v1/admin/delegations/STUDENTS",
        json={"teacher_id": t1.id},
        headers=_auth_header(admin),
    )
    assert r_assign2.status_code == 200

    # Different module held by different teacher
    r_assign3 = await async_client.put(
        "/api/v1/admin/delegations/TIMETABLE",
        json={"teacher_id": t2.id},
        headers=_auth_header(admin),
    )
    assert r_assign3.status_code == 200

    # Check /auth/me reflects active delegated_modules for t1 and t2, empty for admin
    me_t1 = await async_client.get("/api/v1/auth/me", headers=_auth_header(t1))
    assert me_t1.status_code == 200
    assert set(me_t1.json()["delegated_modules"]) == {"CLASSES", "STUDENTS"}

    me_t2 = await async_client.get("/api/v1/auth/me", headers=_auth_header(t2))
    assert me_t2.status_code == 200
    assert me_t2.json()["delegated_modules"] == ["TIMETABLE"]

    me_admin = await async_client.get("/api/v1/auth/me", headers=_auth_header(admin))
    assert me_admin.status_code == 200
    assert me_admin.json()["delegated_modules"] == []

    # Reassign CLASSES atomically from t1 to t2
    r_reassign = await async_client.put(
        "/api/v1/admin/delegations/CLASSES",
        json={"teacher_id": t2.id, "note": "Handover"},
        headers=_auth_header(admin),
    )
    assert r_reassign.status_code == 200
    assert r_reassign.json()["holder"]["id"] == t2.id

    # Verify old row was soft-revoked (not deleted)
    rows = (
        await db.execute(
            select(TaskDelegation)
            .where(TaskDelegation.module_key == "CLASSES")
            .order_by(TaskDelegation.id)
        )
    ).scalars().all()
    assert len(rows) == 2
    assert rows[0].teacher_id == t1.id
    assert rows[0].revoked_at is not None
    assert rows[0].revoked_by_id == admin.id
    assert rows[1].teacher_id == t2.id
    assert rows[1].revoked_at is None

    # Self-reassign same module to t2 with updated note
    r_self_reassign = await async_client.put(
        "/api/v1/admin/delegations/CLASSES",
        json={"teacher_id": t2.id, "note": "Updated note"},
        headers=_auth_header(admin),
    )
    assert r_self_reassign.status_code == 200
    assert r_self_reassign.json()["holder"]["note"] == "Updated note"

    # Revoke CLASSES
    r_revoke = await async_client.delete(
        "/api/v1/admin/delegations/CLASSES", headers=_auth_header(admin)
    )
    assert r_revoke.status_code == 200

    # Revoking again returns 404
    r_revoke_again = await async_client.delete(
        "/api/v1/admin/delegations/CLASSES", headers=_auth_header(admin)
    )
    assert r_revoke_again.status_code == 404

    # /auth/me immediately removes revoked module
    me_t2_after = await async_client.get("/api/v1/auth/me", headers=_auth_header(t2))
    assert me_t2_after.json()["delegated_modules"] == ["TIMETABLE"]

    # History endpoint returns all 4 records including revoked ones
    r_hist = await async_client.get(
        "/api/v1/admin/delegations/history?limit=10&offset=0",
        headers=_auth_header(admin),
    )
    assert r_hist.status_code == 200
    assert r_hist.json()["total"] == 5
    assert len(r_hist.json()["items"]) == 5


@pytest.mark.asyncio
async def test_delegation_validation_and_non_admin_blocked(db: AsyncSession, async_client):
    admin = await _make_user(
        db, email="admin2@school.edu", name="Admin", role="ADMIN", teacher_id="ADM002"
    )
    active_t = await _make_user(
        db, email="active@school.edu", name="Active", role="TEACHER", status="ACTIVE", teacher_id="T010"
    )
    pending_t = await _make_user(
        db, email="pending@school.edu", name="Pending", role="TEACHER", status="PENDING"
    )
    inactive_t = await _make_user(
        db, email="inactive@school.edu", name="Inactive", role="TEACHER", status="INACTIVE", teacher_id="T011"
    )

    # Cannot assign ADMIN, PENDING, INACTIVE, or missing user
    for bad_id in (admin.id, pending_t.id, inactive_t.id, 999999):
        r = await async_client.put(
            "/api/v1/admin/delegations/CLASSES",
            json={"teacher_id": bad_id},
            headers=_auth_header(admin),
        )
        assert r.status_code == 400

    # Assign to active_t, then ensure active_t STILL cannot access /admin/delegations
    r_ok = await async_client.put(
        "/api/v1/admin/delegations/TEACHERS",
        json={"teacher_id": active_t.id},
        headers=_auth_header(admin),
    )
    assert r_ok.status_code == 200

    for method, url, kwargs in [
        ("get", "/api/v1/admin/delegations/", {}),
        ("get", "/api/v1/admin/delegations/history", {}),
        ("put", "/api/v1/admin/delegations/CLASSES", {"json": {"teacher_id": active_t.id}}),
        ("delete", "/api/v1/admin/delegations/TEACHERS", {}),
    ]:
        res = await getattr(async_client, method)(
            url, headers=_auth_header(active_t), **kwargs
        )
        assert res.status_code == 403


@pytest.mark.asyncio
async def test_partial_unique_index_prevents_two_active_holders(db: AsyncSession):
    admin = await _make_user(
        db, email="admin3@school.edu", name="Admin", role="ADMIN", teacher_id="ADM003"
    )
    t1 = await _make_user(
        db, email="t3a@school.edu", name="T3A", role="TEACHER", teacher_id="T020"
    )
    t2 = await _make_user(
        db, email="t3b@school.edu", name="T3B", role="TEACHER", teacher_id="T021"
    )

    db.add(TaskDelegation(module_key="PROMOTION", teacher_id=t1.id, assigned_by_id=admin.id))
    await db.commit()

    db.add(TaskDelegation(module_key="PROMOTION", teacher_id=t2.id, assigned_by_id=admin.id))
    with pytest.raises(IntegrityError):
        await db.commit()
    await db.rollback()


@pytest.mark.asyncio
async def test_require_module_and_require_any_module_dependencies(db: AsyncSession):
    admin = await _make_user(
        db, email="admin4@school.edu", name="Admin", role="ADMIN", teacher_id="ADM004"
    )
    t1 = await _make_user(
        db, email="t4a@school.edu", name="T4A", role="TEACHER", teacher_id="T030"
    )
    t2 = await _make_user(
        db, email="t4b@school.edu", name="T4B", role="TEACHER", teacher_id="T031"
    )

    deleg = TaskDelegation(module_key="CLASSES", teacher_id=t1.id, assigned_by_id=admin.id)
    db.add(deleg)
    await db.commit()

    dep_classes = require_module(ModuleKey.CLASSES)
    dep_any = require_any_module(ModuleKey.CLASSES, ModuleKey.STUDENTS)

    # Admin passes
    assert (await dep_classes(current_user=admin, db=db)).id == admin.id
    assert (await dep_any(current_user=admin, db=db)).id == admin.id

    # t1 passes
    assert (await dep_classes(current_user=t1, db=db)).id == t1.id
    assert (await dep_any(current_user=t1, db=db)).id == t1.id

    # t2 gets 403
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as exc1:
        await dep_classes(current_user=t2, db=db)
    assert exc1.value.status_code == 403
    assert exc1.value.detail == "Module not delegated to you"

    # Non-ACTIVE t1 loses access even if row is not revoked
    t1.status = "INACTIVE"
    await db.commit()
    with pytest.raises(HTTPException) as exc2:
        await dep_classes(current_user=t1, db=db)
    assert exc2.value.status_code == 403

    # Restore ACTIVE, revoke row -> immediately 403
    t1.status = "ACTIVE"
    from datetime import datetime
    deleg.revoked_at = datetime.utcnow()
    await db.commit()
    with pytest.raises(HTTPException) as exc3:
        await dep_classes(current_user=t1, db=db)
    assert exc3.value.status_code == 403


@pytest.mark.asyncio
async def test_phase2_classes_delegation_and_lookup(db: AsyncSession, async_client):
    admin = await _make_user(
        db, email="admin_cls@school.edu", name="Admin", role="ADMIN", teacher_id="ADM010"
    )
    t_cls = await _make_user(
        db, email="t_cls@school.edu", name="Classes Del", role="TEACHER", teacher_id="T101"
    )
    t_stu = await _make_user(
        db, email="t_stu@school.edu", name="Students Del", role="TEACHER", teacher_id="T102"
    )
    t_sub = await _make_user(
        db, email="t_sub@school.edu", name="Sub Del", role="TEACHER", teacher_id="T103"
    )
    t_plain = await _make_user(
        db, email="t_plain@school.edu", name="Plain", role="TEACHER", teacher_id="T104"
    )

    # Delegate CLASSES -> t_cls, STUDENTS -> t_stu, SUBSTITUTE -> t_sub
    assert (await async_client.put(
        "/api/v1/admin/delegations/CLASSES",
        json={"teacher_id": t_cls.id},
        headers=_auth_header(admin),
    )).status_code == 200
    assert (await async_client.put(
        "/api/v1/admin/delegations/STUDENTS",
        json={"teacher_id": t_stu.id},
        headers=_auth_header(admin),
    )).status_code == 200
    assert (await async_client.put(
        "/api/v1/admin/delegations/SUBSTITUTE",
        json={"teacher_id": t_sub.id},
        headers=_auth_header(admin),
    )).status_code == 200

    # Plain teacher & SUBSTITUTE delegate cannot read or write /admin/classes/
    for u in (t_plain, t_sub):
        assert (await async_client.get("/api/v1/admin/classes/", headers=_auth_header(u))).status_code == 403
        assert (await async_client.post(
            "/api/v1/admin/classes/",
            json={"class_name": "5", "division": "A"},
            headers=_auth_header(u),
        )).status_code == 403

    # STUDENTS delegate can read lookup GET /admin/classes/ but NOT write POST
    assert (await async_client.get("/api/v1/admin/classes/", headers=_auth_header(t_stu))).status_code == 200
    assert (await async_client.post(
        "/api/v1/admin/classes/",
        json={"class_name": "5", "division": "A"},
        headers=_auth_header(t_stu),
    )).status_code == 403

    # CLASSES delegate can create, list, delete class; cannot touch subjects or class-teacher
    r_create = await async_client.post(
        "/api/v1/admin/classes/",
        json={"class_name": "5", "division": "A"},
        headers=_auth_header(t_cls),
    )
    assert r_create.status_code == 201, r_create.text
    cls_id = r_create.json()["id"]

    assert (await async_client.get("/api/v1/admin/classes/", headers=_auth_header(t_cls))).status_code == 200
    assert (await async_client.get(f"/api/v1/admin/classes/{cls_id}/subjects", headers=_auth_header(t_cls))).status_code == 403
    assert (await async_client.put(
        f"/api/v1/admin/classes/{cls_id}/class-teacher",
        json={"teacher_id": t_plain.id},
        headers=_auth_header(t_cls),
    )).status_code == 403

    r_del = await async_client.delete(f"/api/v1/admin/classes/{cls_id}", headers=_auth_header(t_cls))
    assert r_del.status_code == 204

    # Revoke CLASSES -> immediate 403
    assert (await async_client.delete("/api/v1/admin/delegations/CLASSES", headers=_auth_header(admin))).status_code == 200
    assert (await async_client.get("/api/v1/admin/classes/", headers=_auth_header(t_cls))).status_code == 403

    # Admin still passes
    assert (await async_client.get("/api/v1/admin/classes/", headers=_auth_header(admin))).status_code == 200


@pytest.mark.asyncio
async def test_phase2_students_delegation(db: AsyncSession, async_client):
    from app.models.school_class import SchoolClass

    admin = await _make_user(
        db, email="admin_stu@school.edu", name="Admin", role="ADMIN", teacher_id="ADM020"
    )
    t_stu = await _make_user(
        db, email="t_stu_mod@school.edu", name="Stu Del", role="TEACHER", teacher_id="T201"
    )
    t_other = await _make_user(
        db, email="t_stu_other@school.edu", name="Other", role="TEACHER", teacher_id="T202"
    )
    klass = SchoolClass(class_name="6", division="A")
    db.add(klass)
    await db.commit()
    await db.refresh(klass)

    # Delegate STUDENTS -> t_stu, CLASSES -> t_other
    assert (await async_client.put(
        "/api/v1/admin/delegations/STUDENTS",
        json={"teacher_id": t_stu.id},
        headers=_auth_header(admin),
    )).status_code == 200
    assert (await async_client.put(
        "/api/v1/admin/delegations/CLASSES",
        json={"teacher_id": t_other.id},
        headers=_auth_header(admin),
    )).status_code == 200

    # Other module delegate gets 403 on all student admin endpoints
    assert (await async_client.get("/api/v1/admin/students/", headers=_auth_header(t_other))).status_code == 403
    assert (await async_client.get("/api/v1/admin/students/template", headers=_auth_header(t_other))).status_code == 403
    assert (await async_client.post(
        "/api/v1/admin/students/",
        json={"roll_no": "1", "name": "Stu One", "class_id": klass.id},
        headers=_auth_header(t_other),
    )).status_code == 403

    # STUDENTS delegate can list, download template, create, update, delete
    assert (await async_client.get("/api/v1/admin/students/", headers=_auth_header(t_stu))).status_code == 200
    assert (await async_client.get("/api/v1/admin/students/template", headers=_auth_header(t_stu))).status_code == 200

    r_create = await async_client.post(
        "/api/v1/admin/students/",
        json={"roll_no": "1", "name": "Stu One", "class_id": klass.id},
        headers=_auth_header(t_stu),
    )
    assert r_create.status_code == 201, r_create.text
    sid = r_create.json()["id"]

    r_upd = await async_client.put(
        f"/api/v1/admin/students/{sid}",
        json={"name": "Stu Updated"},
        headers=_auth_header(t_stu),
    )
    assert r_upd.status_code == 200, r_upd.text
    assert r_upd.json()["name"] == "Stu Updated"

    r_del = await async_client.delete(
        f"/api/v1/admin/students/{sid}", headers=_auth_header(t_stu)
    )
    assert r_del.status_code == 204

    # Revoke STUDENTS -> immediate 403
    assert (await async_client.delete("/api/v1/admin/delegations/STUDENTS", headers=_auth_header(admin))).status_code == 200
    assert (await async_client.get("/api/v1/admin/students/", headers=_auth_header(t_stu))).status_code == 403

    # Admin still passes
    assert (await async_client.get("/api/v1/admin/students/", headers=_auth_header(admin))).status_code == 200


@pytest.mark.asyncio
async def test_phase2_subjects_delegation_and_lookup(db: AsyncSession, async_client):
    from app.models.school_class import SchoolClass

    admin = await _make_user(
        db, email="admin_sub@school.edu", name="Admin", role="ADMIN", teacher_id="ADM030"
    )
    t_subj = await _make_user(
        db, email="t_subj@school.edu", name="Subj Del", role="TEACHER", teacher_id="T301"
    )
    t_tt = await _make_user(
        db, email="t_tt_lkp@school.edu", name="TT Del", role="TEACHER", teacher_id="T302"
    )
    t_stu = await _make_user(
        db, email="t_stu_lkp@school.edu", name="Stu Del", role="TEACHER", teacher_id="T303"
    )
    klass = SchoolClass(class_name="7", division="A")
    db.add(klass)
    await db.commit()
    await db.refresh(klass)

    for mod, u in [("SUBJECTS", t_subj), ("TIMETABLE", t_tt), ("STUDENTS", t_stu)]:
        assert (await async_client.put(
            f"/api/v1/admin/delegations/{mod}",
            json={"teacher_id": u.id},
            headers=_auth_header(admin),
        )).status_code == 200

    # Lookup GET /admin/subjects/ allowed for SUBJECTS & TIMETABLE, blocked for STUDENTS
    assert (await async_client.get("/api/v1/admin/subjects/", headers=_auth_header(t_tt))).status_code == 200
    assert (await async_client.get("/api/v1/admin/subjects/", headers=_auth_header(t_stu))).status_code == 403
    # TIMETABLE delegate cannot create subject or map class-subjects
    assert (await async_client.post(
        "/api/v1/admin/subjects/",
        json={"subject_name": "Math", "code": "MATH1"},
        headers=_auth_header(t_tt),
    )).status_code == 403

    # SUBJECTS delegate can create, map to class, read class-subjects, and delete
    r_sub = await async_client.post(
        "/api/v1/admin/subjects/",
        json={"subject_name": "Math", "code": "MATH1"},
        headers=_auth_header(t_subj),
    )
    assert r_sub.status_code == 201, r_sub.text
    sid = r_sub.json()["id"]
    assert (await async_client.put(
        f"/api/v1/admin/classes/{klass.id}/subjects",
        json={"subject_ids": [sid]},
        headers=_auth_header(t_subj),
    )).status_code == 200
    assert (await async_client.get(
        f"/api/v1/admin/classes/{klass.id}/subjects", headers=_auth_header(t_subj)
    )).status_code == 200
    assert (await async_client.get(
        f"/api/v1/admin/class-subjects/class/{klass.id}", headers=_auth_header(t_subj)
    )).status_code == 200
    assert (await async_client.put(
        f"/api/v1/admin/classes/{klass.id}/subjects",
        json={"subject_ids": []},
        headers=_auth_header(t_subj),
    )).status_code == 200
    assert (await async_client.delete(
        f"/api/v1/admin/subjects/{sid}", headers=_auth_header(t_subj)
    )).status_code == 204


@pytest.mark.asyncio
async def test_phase2_class_teachers_delegation(db: AsyncSession, async_client):
    from app.models.school_class import SchoolClass

    admin = await _make_user(
        db, email="admin_ct@school.edu", name="Admin", role="ADMIN", teacher_id="ADM040"
    )
    t_ct = await _make_user(
        db, email="t_ct@school.edu", name="CT Del", role="TEACHER", teacher_id="T401"
    )
    t_cls = await _make_user(
        db, email="t_cls_noct@school.edu", name="Cls Del", role="TEACHER", teacher_id="T402"
    )
    klass = SchoolClass(class_name="8", division="A")
    db.add(klass)
    await db.commit()
    await db.refresh(klass)

    assert (await async_client.put(
        "/api/v1/admin/delegations/CLASS_TEACHERS",
        json={"teacher_id": t_ct.id},
        headers=_auth_header(admin),
    )).status_code == 200
    assert (await async_client.put(
        "/api/v1/admin/delegations/CLASSES",
        json={"teacher_id": t_cls.id},
        headers=_auth_header(admin),
    )).status_code == 200

    # CLASSES delegate cannot assign class teacher; CLASS_TEACHERS delegate can
    assert (await async_client.put(
        f"/api/v1/admin/classes/{klass.id}/class-teacher",
        json={"teacher_id": t_cls.id},
        headers=_auth_header(t_cls),
    )).status_code == 403
    r_ok = await async_client.put(
        f"/api/v1/admin/classes/{klass.id}/class-teacher",
        json={"teacher_id": t_cls.id},
        headers=_auth_header(t_ct),
    )
    assert r_ok.status_code == 200, r_ok.text
    assert r_ok.json()["class_teacher_id"] == t_cls.id


@pytest.mark.asyncio
async def test_phase2_timetable_delegation(db: AsyncSession, async_client):
    admin = await _make_user(
        db, email="admin_tt@school.edu", name="Admin", role="ADMIN", teacher_id="ADM050"
    )
    t_tt = await _make_user(
        db, email="t_tt_mod@school.edu", name="TT Del", role="TEACHER", teacher_id="T501"
    )
    t_plain = await _make_user(
        db, email="t_tt_plain@school.edu", name="Plain", role="TEACHER", teacher_id="T502"
    )

    assert (await async_client.put(
        "/api/v1/admin/delegations/TIMETABLE",
        json={"teacher_id": t_tt.id},
        headers=_auth_header(admin),
    )).status_code == 200

    assert (await async_client.get("/api/v1/admin/timetable/", headers=_auth_header(t_plain))).status_code == 403
    assert (await async_client.get("/api/v1/admin/weekly-requirements/", headers=_auth_header(t_plain))).status_code == 403

    assert (await async_client.get("/api/v1/admin/timetable/", headers=_auth_header(t_tt))).status_code == 200
    assert (await async_client.get("/api/v1/admin/weekly-requirements/", headers=_auth_header(t_tt))).status_code == 200
    assert (await async_client.post(
        "/api/v1/admin/timetable/settings",
        json={"school_days": ["Monday", "Tuesday"], "saturday_periods": 4},
        headers=_auth_header(t_tt),
    )).status_code == 200


@pytest.mark.asyncio
async def test_phase2_substitute_delegation(db: AsyncSession, async_client):
    admin = await _make_user(
        db, email="admin_subm@school.edu", name="Admin", role="ADMIN", teacher_id="ADM060"
    )
    t_sub = await _make_user(
        db, email="t_sub_mod@school.edu", name="Sub Del", role="TEACHER", teacher_id="T601"
    )
    t_plain = await _make_user(
        db, email="t_sub_plain@school.edu", name="Plain", role="TEACHER", teacher_id="T602"
    )

    assert (await async_client.put(
        "/api/v1/admin/delegations/SUBSTITUTE",
        json={"teacher_id": t_sub.id},
        headers=_auth_header(admin),
    )).status_code == 200

    assert (await async_client.get("/api/v1/admin/substitute/", headers=_auth_header(t_plain))).status_code == 403
    assert (await async_client.get("/api/v1/admin/substitute/", headers=_auth_header(t_sub))).status_code == 200


@pytest.mark.asyncio
async def test_phase2_rulebooks_delegation(db: AsyncSession, async_client):
    admin = await _make_user(
        db, email="admin_rb@school.edu", name="Admin", role="ADMIN", teacher_id="ADM070"
    )
    t_rb = await _make_user(
        db, email="t_rb@school.edu", name="Rulebook Del", role="TEACHER", teacher_id="T701"
    )
    t_rr = await _make_user(
        db, email="t_rr_lkp@school.edu", name="RR Del", role="TEACHER", teacher_id="T702"
    )
    t_plain = await _make_user(
        db, email="t_rb_plain@school.edu", name="Plain", role="TEACHER", teacher_id="T703"
    )

    for mod, u in [("RULEBOOKS", t_rb), ("RESULTS_REVIEW", t_rr)]:
        assert (await async_client.put(
            f"/api/v1/admin/delegations/{mod}",
            json={"teacher_id": u.id},
            headers=_auth_header(admin),
        )).status_code == 200

    # Plain teacher gets 403 on rulebooks & exam-types lookup
    assert (await async_client.get("/api/v1/admin/result-schemes/", headers=_auth_header(t_plain))).status_code == 403
    assert (await async_client.get("/api/v1/admin/exam-types/", headers=_auth_header(t_plain))).status_code == 403

    # RESULTS_REVIEW delegate can read GET /admin/exam-types/ lookup, cannot write
    assert (await async_client.get("/api/v1/admin/exam-types/", headers=_auth_header(t_rr))).status_code == 200
    assert (await async_client.post(
        "/api/v1/admin/exam-types/",
        json={"name": "Unit X", "weightage": 1.0},
        headers=_auth_header(t_rr),
    )).status_code == 403

    # RULEBOOKS delegate can manage grading scales, exam types, subject-exam-components, and schemes (created_by = t_rb.id)
    assert (await async_client.get("/api/v1/admin/grading-scales/", headers=_auth_header(t_rb))).status_code == 200
    assert (await async_client.get("/api/v1/admin/subject-exam-components/", headers=_auth_header(t_rb))).status_code == 200
    r_ex = await async_client.post(
        "/api/v1/admin/exam-types/",
        json={"name": "Term 1", "weightage": 1.0},
        headers=_auth_header(t_rb),
    )
    assert r_ex.status_code == 201, r_ex.text

    r_sch = await async_client.post(
        "/api/v1/admin/result-schemes/",
        json={"class_name": "5", "academic_year": "2026-27"},
        headers=_auth_header(t_rb),
    )
    assert r_sch.status_code == 201, r_sch.text
    from app.models.result_scheme import ResultScheme
    scheme_row = await db.get(ResultScheme, r_sch.json()["id"])
    assert scheme_row.created_by == t_rb.id


@pytest.mark.asyncio
async def test_phase2_results_review_and_self_override_block(db: AsyncSession, async_client):
    from sqlalchemy import insert
    from app.models.exam_type import ExamType
    from app.models.result import Result
    from app.models.school_class import SchoolClass, class_subjects
    from app.models.student import Student
    from app.models.subject import Subject
    from app.models.subject_exam_component import SubjectExamComponent

    admin = await _make_user(
        db, email="admin_rr@school.edu", name="Admin", role="ADMIN", teacher_id="ADM080"
    )
    t_rr = await _make_user(
        db, email="t_rr@school.edu", name="Reviewer Del", role="TEACHER", teacher_id="T801"
    )
    t_other = await _make_user(
        db, email="t_other_sub@school.edu", name="Other Teacher", role="TEACHER", teacher_id="T802"
    )

    klass = SchoolClass(class_name="5", division="A")
    subj = Subject(subject_name="Marathi", code="MAR801")
    exam = ExamType(name="Sem 1", weightage=1.0, category="SEMESTER")
    db.add_all([klass, subj, exam])
    await db.flush()
    await db.execute(insert(class_subjects).values([{"class_id": klass.id, "subject_id": subj.id}]))
    s_own = Student(roll_no="1", name="Own Stu", class_id=klass.id)
    s_other = Student(roll_no="2", name="Other Stu", class_id=klass.id)
    db.add_all([s_own, s_other])
    await db.flush()
    db.add(
        SubjectExamComponent(
            class_name="5",
            subject_id=subj.id,
            exam_type_id=exam.id,
            component_code="TOTAL",
            display_label="Total",
            max_marks=50,
            display_order=1,
        )
    )
    r_own = Result(
        student_id=s_own.id,
        subject_id=subj.id,
        exam_type_id=exam.id,
        class_id=klass.id,
        marks_obtained=25,
        total_marks=50,
        status="submitted",
        submitted_by_id=t_rr.id,
    )
    r_other = Result(
        student_id=s_other.id,
        subject_id=subj.id,
        exam_type_id=exam.id,
        class_id=klass.id,
        marks_obtained=30,
        total_marks=50,
        status="submitted",
        submitted_by_id=t_other.id,
    )
    db.add_all([r_own, r_other])
    await db.commit()
    await db.refresh(r_own)
    await db.refresh(r_other)

    assert (await async_client.put(
        "/api/v1/admin/delegations/RESULTS_REVIEW",
        json={"teacher_id": t_rr.id},
        headers=_auth_header(admin),
    )).status_code == 200

    # Non-delegate gets 403 on results & reports
    assert (await async_client.get("/api/v1/admin/results/", headers=_auth_header(t_other))).status_code == 403
    assert (await async_client.get("/api/v1/admin/reports/results?format=pdf", headers=_auth_header(t_other))).status_code == 403

    # Delegate can read results & reports
    assert (await async_client.get("/api/v1/admin/results/", headers=_auth_header(t_rr))).status_code == 200
    assert (await async_client.get("/api/v1/admin/reports/results?format=pdf", headers=_auth_header(t_rr))).status_code == 200

    # Self-override block (403) on PUT, PATCH /cell, POST / for row submitted_by_id == t_rr.id
    assert (await async_client.put(
        f"/api/v1/admin/results/{r_own.id}",
        json={"components": [{"component_code": "TOTAL", "marks_obtained": 45}]},
        headers=_auth_header(t_rr),
    )).status_code == 403
    assert (await async_client.patch(
        "/api/v1/admin/results/cell",
        json={
            "student_id": s_own.id,
            "subject_id": subj.id,
            "exam_type_id": exam.id,
            "component_code": "TOTAL",
            "marks_obtained": 45,
        },
        headers=_auth_header(t_rr),
    )).status_code == 403
    assert (await async_client.post(
        "/api/v1/admin/results/",
        json={
            "results": [
                {
                    "student_id": s_own.id,
                    "subject_id": subj.id,
                    "exam_type_id": exam.id,
                    "components": [{"component_code": "TOTAL", "marks_obtained": 45}],
                }
            ]
        },
        headers=_auth_header(t_rr),
    )).status_code == 403

    # Delegate CAN override another teacher's submitted result
    assert (await async_client.put(
        f"/api/v1/admin/results/{r_other.id}",
        json={"components": [{"component_code": "TOTAL", "marks_obtained": 40}]},
        headers=_auth_header(t_rr),
    )).status_code == 200

    # ADMIN is exempt even on own submitted result
    r_adm = Result(
        student_id=s_own.id,
        subject_id=subj.id,
        exam_type_id=exam.id,
        class_id=klass.id,
        marks_obtained=20,
        total_marks=50,
        status="submitted",
        submitted_by_id=admin.id,
    )
    db.add(r_adm)
    await db.commit()
    await db.refresh(r_adm)
    assert (await async_client.put(
        f"/api/v1/admin/results/{r_adm.id}",
        json={"components": [{"component_code": "TOTAL", "marks_obtained": 42}]},
        headers=_auth_header(admin),
    )).status_code == 200


@pytest.mark.asyncio
async def test_phase2_teachers_delegation_and_escalations(db: AsyncSession, async_client):
    from app.models.school_class import SchoolClass
    from app.models.subject import Subject

    admin = await _make_user(
        db, email="admin_tch@school.edu", name="Admin", role="ADMIN", teacher_id="ADM090"
    )
    t_del = await _make_user(
        db, email="t_tch_del@school.edu", name="Tch Del", role="TEACHER", teacher_id="T901"
    )
    t_target = await _make_user(
        db, email="t_tch_tgt@school.edu", name="Target", role="TEACHER", teacher_id="T902"
    )
    t_pend_approve = await _make_user(
        db, email="t_pend1@school.edu", name="Pend1", role="TEACHER", status="PENDING"
    )
    t_pend_reject = await _make_user(
        db, email="t_pend2@school.edu", name="Pend2", role="TEACHER", status="PENDING"
    )
    t_stu = await _make_user(
        db, email="t_tch_stu@school.edu", name="Stu Del", role="TEACHER", teacher_id="T903"
    )
    klass = SchoolClass(class_name="4", division="A")
    subj = Subject(subject_name="English", code="ENG901")
    db.add_all([klass, subj])
    await db.commit()
    await db.refresh(klass)
    await db.refresh(subj)

    assert (await async_client.put(
        "/api/v1/admin/delegations/TEACHERS",
        json={"teacher_id": t_del.id},
        headers=_auth_header(admin),
    )).status_code == 200
    assert (await async_client.put(
        "/api/v1/admin/delegations/STUDENTS",
        json={"teacher_id": t_stu.id},
        headers=_auth_header(admin),
    )).status_code == 200

    # Lookup GET /admin/teachers/ blocked for STUDENTS, allowed for TEACHERS
    assert (await async_client.get("/api/v1/admin/teachers/", headers=_auth_header(t_stu))).status_code == 403
    r_list = await async_client.get("/api/v1/admin/teachers/", headers=_auth_header(t_del))
    assert r_list.status_code == 200
    assert all("password_hash" not in item for item in r_list.json())

    # Normal delegate workflows: pending, approve, reject, create, update, deactivate/activate, class-subjects, delete
    assert (await async_client.get("/api/v1/admin/teachers/pending", headers=_auth_header(t_del))).status_code == 200
    r_app = await async_client.put(f"/api/v1/admin/teachers/{t_pend_approve.id}/approve", headers=_auth_header(t_del))
    assert r_app.status_code == 200 and "password_hash" not in r_app.json()
    assert (await async_client.put(f"/api/v1/admin/teachers/{t_pend_reject.id}/reject", headers=_auth_header(t_del))).status_code == 200
    # Cannot approve already ACTIVE teacher
    assert (await async_client.put(f"/api/v1/admin/teachers/{t_target.id}/approve", headers=_auth_header(t_del))).status_code == 404

    r_new = await async_client.post(
        "/api/v1/admin/teachers/",
        json={
            "teacher_id": "T999",
            "name": "Created Teacher",
            "email": "created999@school.edu",
            "password": "Password123",
            "role": "TEACHER",
            "status": "ACTIVE",
        },
        headers=_auth_header(t_del),
    )
    assert r_new.status_code == 201 and "password_hash" not in r_new.json()
    new_id = r_new.json()["id"]

    assert (await async_client.put(
        f"/api/v1/admin/teachers/{new_id}",
        json={"name": "Renamed", "role": "TEACHER"},
        headers=_auth_header(t_del),
    )).status_code == 200
    assert (await async_client.post(
        f"/api/v1/admin/teachers/{new_id}/class-subjects",
        json={"assignments": [{"class_id": klass.id, "subject_id": subj.id}]},
        headers=_auth_header(t_del),
    )).status_code == 200
    assert (await async_client.put(f"/api/v1/admin/teachers/{new_id}/deactivate", headers=_auth_header(t_del))).status_code == 200
    assert (await async_client.put(f"/api/v1/admin/teachers/{new_id}/activate", headers=_auth_header(t_del))).status_code == 200
    assert (await async_client.delete(f"/api/v1/admin/teachers/{new_id}", headers=_auth_header(t_del))).status_code == 204

    # Escalation 1: 403 on any write targeting ADMIN
    for method, url, kw in [
        ("put", f"/api/v1/admin/teachers/{admin.id}", {"json": {"name": "Hacked"}}),
        ("put", f"/api/v1/admin/teachers/{admin.id}/deactivate", {}),
        ("put", f"/api/v1/admin/teachers/{admin.id}/activate", {}),
        ("put", f"/api/v1/admin/teachers/{admin.id}/approve", {}),
        ("put", f"/api/v1/admin/teachers/{admin.id}/reject", {}),
        ("delete", f"/api/v1/admin/teachers/{admin.id}", {}),
        ("post", f"/api/v1/admin/teachers/{admin.id}/class-subjects", {"json": {"assignments": []}}),
    ]:
        assert (await getattr(async_client, method)(url, headers=_auth_header(t_del), **kw)).status_code == 403

    # Escalation 2: 403 on creating ADMIN or changing role
    assert (await async_client.post(
        "/api/v1/admin/teachers/",
        json={"teacher_id": "ADM99", "name": "Rogue", "email": "rogue@school.edu", "password": "Password123", "role": "ADMIN"},
        headers=_auth_header(t_del),
    )).status_code == 403
    assert (await async_client.put(
        f"/api/v1/admin/teachers/{t_target.id}",
        json={"role": "ADMIN"},
        headers=_auth_header(t_del),
    )).status_code == 403

    # Escalation 3: 403 on delegate targeting own row
    for method, url, kw in [
        ("put", f"/api/v1/admin/teachers/{t_del.id}", {"json": {"max_lectures_per_day": 8}}),
        ("put", f"/api/v1/admin/teachers/{t_del.id}/deactivate", {}),
        ("delete", f"/api/v1/admin/teachers/{t_del.id}", {}),
        ("post", f"/api/v1/admin/teachers/{t_del.id}/class-subjects", {"json": {"assignments": []}}),
    ]:
        assert (await getattr(async_client, method)(url, headers=_auth_header(t_del), **kw)).status_code == 403


@pytest.mark.asyncio
async def test_phase2_promotion_delegation_and_confirm(db: AsyncSession, async_client):
    from app.models.school_class import SchoolClass
    from app.models.student import Student

    admin = await _make_user(
        db, email="admin_pro@school.edu", name="Admin", role="ADMIN", teacher_id="ADM095"
    )
    t_pro = await _make_user(
        db, email="t_pro@school.edu", name="Pro Del", role="TEACHER", teacher_id="T951"
    )
    t_plain = await _make_user(
        db, email="t_pro_plain@school.edu", name="Plain", role="TEACHER", teacher_id="T952"
    )
    c1 = SchoolClass(class_name="1", division="A")
    c2 = SchoolClass(class_name="2", division="A")
    db.add_all([c1, c2])
    await db.flush()
    stu = Student(roll_no="1", name="Promo Kid", class_id=c1.id)
    db.add(stu)
    await db.commit()

    assert (await async_client.put(
        "/api/v1/admin/delegations/PROMOTION",
        json={"teacher_id": t_pro.id},
        headers=_auth_header(admin),
    )).status_code == 200

    # Plain teacher gets 403 on all 3 promotion endpoints
    assert (await async_client.get("/api/v1/admin/promotion/summary", headers=_auth_header(t_plain))).status_code == 403
    assert (await async_client.get("/api/v1/admin/promotion/preview", headers=_auth_header(t_plain))).status_code == 403
    assert (await async_client.post("/api/v1/admin/promotion/execute", json={"confirm": "PROMOTE"}, headers=_auth_header(t_plain))).status_code == 403

    # Delegate reads summary & preview; execute requires confirm == "PROMOTE"
    assert (await async_client.get("/api/v1/admin/promotion/summary", headers=_auth_header(t_pro))).status_code == 200
    assert (await async_client.get("/api/v1/admin/promotion/preview", headers=_auth_header(t_pro))).status_code == 200
    assert (await async_client.post("/api/v1/admin/promotion/execute", headers=_auth_header(t_pro))).status_code == 400
    assert (await async_client.post("/api/v1/admin/promotion/execute", json={"confirm": "NO"}, headers=_auth_header(t_pro))).status_code == 400

    r_exec = await async_client.post(
        "/api/v1/admin/promotion/execute",
        json={"confirm": "PROMOTE"},
        headers=_auth_header(t_pro),
    )
    assert r_exec.status_code == 200, r_exec.text
    assert r_exec.json()["promoted_count"] == 1

    # ADMIN executes with NO body (backward compatible)
    r_adm = await async_client.post("/api/v1/admin/promotion/execute", headers=_auth_header(admin))
    assert r_adm.status_code == 200, r_adm.text


@pytest.mark.asyncio
async def test_phase4_all_modules_matrix_cascade_and_teacher_routes(db: AsyncSession, async_client):
    admin = await _make_user(
        db, email="admin_p4@school.edu", name="Admin P4", role="ADMIN", teacher_id="ADM400"
    )
    plain_teacher = await _make_user(
        db, email="plain_p4@school.edu", name="Plain P4", role="TEACHER", teacher_id="T4001"
    )
    del_teacher = await _make_user(
        db, email="del_p4@school.edu", name="Del P4", role="TEACHER", teacher_id="T4002"
    )

    # /auth/me returns [] for plain teacher
    me_plain = await async_client.get("/api/v1/auth/me", headers=_auth_header(plain_teacher))
    assert me_plain.status_code == 200
    assert me_plain.json()["delegated_modules"] == []

    # Representative endpoint per module: ADMIN passes all 10, plain teacher gets 403 on all 10
    module_endpoints = [
        ("get", "/api/v1/admin/classes/"),
        ("get", "/api/v1/admin/students/"),
        ("get", "/api/v1/admin/subjects/"),
        ("put", "/api/v1/admin/classes/9999/class-teacher"),
        ("get", "/api/v1/admin/timetable/"),
        ("get", "/api/v1/admin/substitute/"),
        ("get", "/api/v1/admin/result-schemes/"),
        ("get", "/api/v1/admin/results/"),
        ("get", "/api/v1/admin/teachers/"),
        ("get", "/api/v1/admin/promotion/summary"),
    ]
    for method, url in module_endpoints:
        kw = {"json": {"teacher_id": None}} if method == "put" else {}
        r_plain = await getattr(async_client, method)(url, headers=_auth_header(plain_teacher), **kw)
        assert r_plain.status_code == 403, f"Expected 403 for plain teacher on {url}, got {r_plain.status_code}"
        r_adm = await getattr(async_client, method)(url, headers=_auth_header(admin), **kw)
        assert r_adm.status_code != 403, f"ADMIN blocked on {url}: {r_adm.status_code}"

    # Delegate STUDENTS to del_teacher: teacher-side routes still work
    assert (await async_client.put(
        "/api/v1/admin/delegations/STUDENTS",
        json={"teacher_id": del_teacher.id},
        headers=_auth_header(admin),
    )).status_code == 200

    for teacher_url in [
        "/api/v1/auth/me",
        "/api/v1/teacher/classes/",
        "/api/v1/teacher/exam-types/",
        "/api/v1/teacher/timetable/master",
        "/api/v1/teacher/timetable/substitutions",
    ]:
        r_t = await async_client.get(teacher_url, headers=_auth_header(del_teacher))
        assert r_t.status_code == 200, f"Teacher route {teacher_url} failed for delegate: {r_t.status_code}"

    # Deleting teacher cascades and removes their task_delegations rows (enable SQLite FK pragma)
    from sqlalchemy import text
    await db.execute(text("PRAGMA foreign_keys=ON"))
    await db.delete(del_teacher)
    await db.commit()
    remaining = (
        await db.execute(
            select(TaskDelegation).where(TaskDelegation.teacher_id == del_teacher.id)
        )
    ).scalars().all()
    assert remaining == []
