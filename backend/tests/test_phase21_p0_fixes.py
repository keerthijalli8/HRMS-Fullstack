"""Phase 21 P0 Security & Data Integrity Regression Tests (BUG-002, BUG-012, BUG-022, SEC-04)."""
from __future__ import annotations

import uuid

from fastapi.testclient import TestClient

from app.core.database import SessionLocal
from app.main import app
from app.models.core import Department, Employee, Organization

client = TestClient(app)


def _login(identifier: str, password: str) -> dict:
    r = client.post("/api/v1/auth/login", json={"identifier": identifier, "password": password})
    assert r.status_code == 200, f"Login failed for {identifier}: {r.status_code} {r.text}"
    return r.json()


def test_bug_002_single_device_logout_keeps_other_session_active():
    s1 = _login("employee@company.in", "Employee@123")
    s2 = _login("employee@company.in", "Employee@123")
    h1 = {"Authorization": f"Bearer {s1['accessToken']}"}
    h2 = {"Authorization": f"Bearer {s2['accessToken']}"}

    r_lo = client.post("/api/v1/auth/logout", headers=h1, json={"allDevices": False, "refreshToken": s1.get("refreshToken")})
    assert r_lo.status_code == 200

    # Session 2 MUST stay active when allDevices=False
    r_s2 = client.get("/api/v1/auth/me", headers=h2)
    assert r_s2.status_code == 200

    # Now logout with allDevices=True -> Session 2 MUST be invalidated
    r_all = client.post("/api/v1/auth/logout", headers=h2, json={"allDevices": True})
    assert r_all.status_code == 200
    r_after = client.get("/api/v1/auth/me", headers=h2)
    assert r_after.status_code == 401


def test_bug_012_completed_offboarding_deactivates_employee_and_blocks_login():
    hr_tok = _login("hr@company.in", "HR@123")["accessToken"]
    hr_h = {"Authorization": f"Bearer {hr_tok}"}
    uniq = uuid.uuid4().hex[:6]
    email = f"p21.exit.{uniq}@company.in"
    pw = f"Tmp!{uniq}Aa9"

    r_emp = client.post("/api/v1/employees", headers=hr_h, json={
        "name": f"P21 Exit {uniq}",
        "workEmail": email,
        "department": "Engineering",
        "designation": "Developer",
        "role": "EMPLOYEE",
        "password": pw,
    })
    assert r_emp.status_code == 201, r_emp.text
    eid = r_emp.json()["data"]["id"]

    # Confirm employee can log in before exit
    emp_tok = _login(email, pw)["accessToken"]
    emp_h = {"Authorization": f"Bearer {emp_tok}"}
    assert client.get("/api/v1/auth/me", headers=emp_h).status_code == 200

    # Create & complete offboarding
    r_off = client.post("/api/v1/offboarding", headers=hr_h, json={
        "employeeId": eid,
        "resignationDate": "2026-12-01",
        "lastWorkingDay": "2026-12-20",
        "reason": "Resignation test",
    })
    assert r_off.status_code == 201, r_off.text
    off_id = r_off.json()["id"]

    r_done = client.patch(f"/api/v1/offboarding/{off_id}", headers=hr_h, json={"clearanceStatus": "Completed"})
    assert r_done.status_code == 200, r_done.text

    # Existing token must be revoked AND new login must be refused
    assert client.get("/api/v1/auth/me", headers=emp_h).status_code in (401, 403)
    r_relogin = client.post("/api/v1/auth/login", json={"identifier": email, "password": pw})
    assert r_relogin.status_code in (401, 403)

    db = SessionLocal()
    try:
        emp = db.get(Employee, eid)
        assert emp is not None and emp.is_active == 0
    finally:
        db.close()


def test_bug_022_manager_cannot_score_own_performance_review():
    mgr = _login("manager@company.in", "Manager@123")
    mgr_h = {"Authorization": f"Bearer {mgr['accessToken']}"}
    me = client.get("/api/v1/auth/me", headers=mgr_h).json()
    mgr_eid = (me.get("user") or me).get("employeeId")

    r_create = client.post("/api/v1/performance", headers=mgr_h, json={
        "employeeId": mgr_eid,
        "cycle": f"P21-{uuid.uuid4().hex[:5]}",
        "reviewType": "Self Review",
        "comments": "Manager self review",
    })
    assert r_create.status_code == 201, r_create.text
    rev_id = r_create.json()["data"]["id"]

    r_score = client.patch(f"/api/v1/performance/{rev_id}", headers=mgr_h, json={
        "overallScore": 100,
        "rating": "Outstanding",
    })
    assert r_score.status_code == 403, f"Expected 403, got {r_score.status_code}: {r_score.text}"


def test_sec_04_department_uniqueness_is_tenant_scoped():
    import pytest
    from sqlalchemy import create_engine
    from sqlalchemy.exc import IntegrityError
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from app.core.database import Base
    from app.models.core import TenantRecord

    schema_map = {t.schema: None for t in Base.metadata.tables.values() if t.schema}
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        execution_options={"schema_translate_map": schema_map},
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)

    t1 = f"TEN-P21A-{uuid.uuid4().hex[:5]}"
    t2 = f"TEN-P21B-{uuid.uuid4().hex[:5]}"
    dept_name = f"P21Eng-{uuid.uuid4().hex[:4]}"
    dept_code = f"P21{uuid.uuid4().hex[:3].upper()}"
    db = TestingSession()
    try:
        db.add_all([
            TenantRecord(id=t1, name=t1, domain=f"{t1.lower()}.in", status="Active"),
            TenantRecord(id=t2, name=t2, domain=f"{t2.lower()}.in", status="Active"),
        ])
        db.flush()
        o1 = Organization(id=f"ORG_{uuid.uuid4().hex[:6]}", name=t1, tagline="P21 Test A", tenant_id=t1)
        o2 = Organization(id=f"ORG_{uuid.uuid4().hex[:6]}", name=t2, tagline="P21 Test B", tenant_id=t2)
        db.add_all([o1, o2])
        db.flush()
        d1 = Department(id=f"DEP_{uuid.uuid4().hex[:6]}", name=dept_name, code=dept_code, tenant_id=t1, organization_id=o1.id)
        d2 = Department(id=f"DEP_{uuid.uuid4().hex[:6]}", name=dept_name, code=dept_code, tenant_id=t2, organization_id=o2.id)
        db.add_all([d1, d2])
        db.commit()
        assert db.get(Department, d1.id) is not None
        assert db.get(Department, d2.id) is not None

        # Duplicate code inside the same tenant must raise IntegrityError
        dup = Department(id=f"DEP_{uuid.uuid4().hex[:6]}", name=f"{dept_name}-dup", code=dept_code, tenant_id=t1, organization_id=o1.id)
        db.add(dup)
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()
    finally:
        db.close()
