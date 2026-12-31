"""Isolated regression tests for Batch 1 P1 security fixes: AUD-P1-01 through AUD-P1-05."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base, get_db
from app.core.live_sync import live_sync_broker
from app.core.security import hash_pbkdf2_password
from app.main import create_app
from app.models.core import (
    Announcement,
    Department,
    Employee,
    EmployeeDocument,
    Holiday,
    NotificationItem,
    Organization,
    PayrollRun,
    TenantRecord,
    UserAccount,
)


@pytest.fixture(scope="module")
def p1_env():
    schema_map = {t.schema: None for t in Base.metadata.tables.values() if t.schema}
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        execution_options={"schema_translate_map": schema_map},
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)

    pw = hash_pbkdf2_password("Pass@123")
    with TestingSession() as s:
        s.add_all([
            TenantRecord(id="T1", name="Tenant 1", domain="t1.in", status="Active"),
            TenantRecord(id="T2", name="Tenant 2", domain="t2.in", status="Active"),
            Organization(id="O1", tenant_id="T1", name="Org 1", tagline="T1", domain="t1.in", status="ACTIVE"),
            Organization(id="O2", tenant_id="T2", name="Org 2", tagline="T2", domain="t2.in", status="ACTIVE"),
            # Platform SUPER_ADMIN with organization_id=None
            Employee(id="SA-1", name="Super Admin", work_email="sa@platform.in", department="Platform", designation="SA", role="SUPER_ADMIN", organization_id=None, is_active=1),
            Employee(id="ADM-1", name="Admin 1", work_email="adm1@t1.in", department="Admin", designation="Admin", role="ADMIN", organization_id="O1", is_active=1),
            Employee(id="HR-1", name="HR 1", work_email="hr1@t1.in", department="HR", designation="HR", role="HR", organization_id="O1", is_active=1),
            Employee(id="MGR-1", name="Mgr 1", work_email="mgr1@t1.in", department="Engineering", designation="Mgr", role="MANAGER", organization_id="O1", is_active=1),
            Employee(id="EMP-1", name="Emp 1", work_email="emp1@t1.in", department="Engineering", designation="Dev", role="EMPLOYEE", organization_id="O1", is_active=1),
            Employee(id="EMP-1B", name="Emp 1B", work_email="emp1b@t1.in", department="Engineering", designation="Dev", role="EMPLOYEE", organization_id="O1", is_active=1),
            Employee(id="ADM-2", name="Admin 2", work_email="adm2@t2.in", department="Admin", designation="Admin", role="ADMIN", organization_id="O2", is_active=1),
            Employee(id="HR-2", name="HR 2", work_email="hr2@t2.in", department="HR", designation="HR", role="HR", organization_id="O2", is_active=1),
            Employee(id="EMP-2", name="Emp 2", work_email="emp2@t2.in", department="Engineering", designation="Dev", role="EMPLOYEE", organization_id="O2", is_active=1),
            UserAccount(id="u-sa1", employee_id="SA-1", email="sa@platform.in", password_hash=pw, role="SUPER_ADMIN", is_locked=0),
            UserAccount(id="u-adm1", employee_id="ADM-1", email="adm1@t1.in", password_hash=pw, role="ADMIN", is_locked=0),
            UserAccount(id="u-hr1", employee_id="HR-1", email="hr1@t1.in", password_hash=pw, role="HR", is_locked=0),
            UserAccount(id="u-mgr1", employee_id="MGR-1", email="mgr1@t1.in", password_hash=pw, role="MANAGER", is_locked=0),
            UserAccount(id="u-emp1", employee_id="EMP-1", email="emp1@t1.in", password_hash=pw, role="EMPLOYEE", is_locked=0),
            UserAccount(id="u-emp1b", employee_id="EMP-1B", email="emp1b@t1.in", password_hash=pw, role="EMPLOYEE", is_locked=0),
            UserAccount(id="u-adm2", employee_id="ADM-2", email="adm2@t2.in", password_hash=pw, role="ADMIN", is_locked=0),
            UserAccount(id="u-hr2", employee_id="HR-2", email="hr2@t2.in", password_hash=pw, role="HR", is_locked=0),
            UserAccount(id="u-emp2", employee_id="EMP-2", email="emp2@t2.in", password_hash=pw, role="EMPLOYEE", is_locked=0),
            Department(id="DEPT-T1", name="Eng T1", code="ENGT1", tenant_id="T1", organization_id="O1"),
            Department(id="DEPT-T2", name="Eng T2", code="ENGT2", tenant_id="T2", organization_id="O2"),
            Announcement(id="ANN-T1", tenant_id="T1", title="T1 News", message="Only T1"),
            Announcement(id="ANN-T2", tenant_id="T2", title="T2 News", message="Only T2"),
            Holiday(id="HOL-T1", tenant_id="T1", title="T1 Holiday", holiday_date="2027-01-01"),
            Holiday(id="HOL-T2", tenant_id="T2", title="T2 Holiday", holiday_date="2027-01-02"),
            PayrollRun(id="PR-T1", tenant_id="T1", organization_id="O1", pay_period="2026-12", status="Locked", employee_count=1),
        ])
        s.commit()

    app = create_app()

    def override_get_db():
        with TestingSession() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client, TestingSession
    app.dependency_overrides.clear()


def _hdr(client: TestClient, email: str) -> dict[str, str]:
    res = client.post("/api/v1/auth/login", json={"identifier": email, "password": "Pass@123"})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['accessToken']}"}


# ---------------------------------------------------------------------------
# AUD-P1-01: Tenant ADMIN cannot suspend/terminate platform SUPER_ADMIN
# ---------------------------------------------------------------------------

def test_aud_p1_01_tenant_admin_cannot_suspend_or_terminate_super_admin(p1_env):
    client, _ = p1_env
    adm1 = _hdr(client, "adm1@t1.in")
    today = datetime.now(timezone.utc).date()
    end = today + timedelta(days=5)

    r_susp = client.post(
        "/api/admin/employees/SA-1/suspend",
        headers=adm1,
        json={
            "start_date": today.isoformat(),
            "end_date": end.isoformat(),
            "is_paid": False,
            "reason": "Unauthorized suspension attempt against super admin",
        },
    )
    assert r_susp.status_code == 403, r_susp.text

    r_term = client.post(
        "/api/admin/employees/SA-1/terminate",
        headers=adm1,
        json={
            "last_working_date": (today + timedelta(days=1)).isoformat(),
            "termination_type": "MISCONDUCT",
            "reason": "Unauthorized termination attempt against super admin",
        },
    )
    assert r_term.status_code == 403, r_term.text

    # Legitimate action on same-tenant employee still works
    r_ok = client.post(
        "/api/admin/employees/EMP-1B/suspend",
        headers=adm1,
        json={
            "start_date": today.isoformat(),
            "end_date": end.isoformat(),
            "is_paid": False,
            "reason": "Legitimate suspension for policy violation",
        },
    )
    assert r_ok.status_code == 201, r_ok.text


# ---------------------------------------------------------------------------
# AUD-P1-02: MANAGER blocked from privileged payroll mutations & exports
# ---------------------------------------------------------------------------

def test_aud_p1_02_manager_and_employee_blocked_from_privileged_payroll_endpoints(p1_env):
    client, _ = p1_env
    mgr = _hdr(client, "mgr1@t1.in")
    emp = _hdr(client, "emp1@t1.in")
    hr = _hdr(client, "hr1@t1.in")

    for hdr in (mgr, emp):
        r_sal = client.post(
            "/api/v1/payroll/salary-structures",
            headers=hdr,
            json={"employeeId": "EMP-1", "annualCtc": 600000, "effectiveFrom": "2026-12-01"},
        )
        assert r_sal.status_code == 403, r_sal.text

        r_status = client.patch(
            "/api/v1/payroll/runs/PR-T1/status",
            headers=hdr,
            json={"status": "Paid"},
        )
        assert r_status.status_code == 403, r_status.text

        r_bank = client.get("/api/v1/payroll/runs/PR-T1/bank-advice.csv", headers=hdr)
        assert r_bank.status_code == 403, r_bank.text

        r_reg = client.get("/api/v1/payroll/runs/PR-T1/register.csv", headers=hdr)
        assert r_reg.status_code == 403, r_reg.text

        r_jrn = client.get("/api/v1/payroll/runs/PR-T1/journal.csv", headers=hdr)
        assert r_jrn.status_code == 403, r_jrn.text

        r_bon = client.get("/api/v1/payroll/bonuses", headers=hdr)
        assert r_bon.status_code == 403, r_bon.text

    # HR can still access payroll register export and bonuses list
    assert client.get("/api/v1/payroll/runs/PR-T1/register.csv", headers=hr).status_code == 200
    assert client.get("/api/v1/payroll/bonuses", headers=hr).status_code == 200


# ---------------------------------------------------------------------------
# AUD-P1-03: Live Sync requires auth and isolates revisions/events by tenant
# ---------------------------------------------------------------------------

def test_aud_p1_03_live_sync_requires_auth_and_is_tenant_isolated(p1_env):
    client, _ = p1_env
    assert client.get("/api/v1/sync/revision").status_code == 401
    assert client.get("/api/v1/sync/events").status_code == 401

    adm1 = _hdr(client, "adm1@t1.in")
    adm2 = _hdr(client, "adm2@t2.in")

    before_t1 = client.get("/api/v1/sync/revision", headers=adm1).json()["revision"]
    before_t2 = client.get("/api/v1/sync/revision", headers=adm2).json()["revision"]

    payload = live_sync_broker.bump(["payroll"], path="/api/v1/payroll/runs/SECRET-ID", method="POST", tenant_id="T1")
    assert "path" not in payload
    assert "method" not in payload

    after_t1 = client.get("/api/v1/sync/revision", headers=adm1).json()["revision"]
    after_t2 = client.get("/api/v1/sync/revision", headers=adm2).json()["revision"]
    assert after_t1 == before_t1 + 1
    assert after_t2 == before_t2

    async def _check_queues():
        loop = asyncio.get_running_loop()
        q1 = live_sync_broker.subscribe(loop, tenant_id="T1")
        q2 = live_sync_broker.subscribe(loop, tenant_id="T2")
        try:
            live_sync_broker.bump(["leaves"], path="/api/v1/leaves/LV-SECRET", method="PATCH", tenant_id="T1")
            await asyncio.sleep(0.05)
            assert not q1.empty()
            assert q2.empty()
            msg = q1.get_nowait()
            assert "LV-SECRET" not in msg
            assert '"path"' not in msg
        finally:
            live_sync_broker.unsubscribe(loop, q1, tenant_id="T1")
            live_sync_broker.unsubscribe(loop, q2, tenant_id="T2")

    asyncio.run(_check_queues())


# ---------------------------------------------------------------------------
# AUD-P1-04: compat_hrms tenant isolation & role assignment validation
# ---------------------------------------------------------------------------

def test_aud_p1_04_compat_hrms_tenant_isolation_and_role_validation(p1_env):
    client, _ = p1_env
    hr1 = _hdr(client, "hr1@t1.in")

    # Overview counts only T1 rows
    ov = client.get("/api/hrms/overview", headers=hr1)
    assert ov.status_code == 200, ov.text
    assert ov.json()["counts"]["departments"] == 1
    assert ov.json()["counts"]["announcements"] == 1
    assert ov.json()["counts"]["holidays"] == 1

    # Departments scoped
    depts = client.get("/api/hrms/departments", headers=hr1).json()["data"]
    assert {d["id"] for d in depts} == {"DEPT-T1"}
    assert client.patch("/api/hrms/departments/DEPT-T2", headers=hr1, json={"name": "Hacked"}).status_code == 404
    assert client.delete("/api/hrms/departments/DEPT-T2", headers=hr1).status_code == 404

    # Announcements & Holidays scoped
    anns = client.get("/api/hrms/announcements", headers=hr1).json()["data"]
    assert {a["id"] for a in anns} == {"ANN-T1"}
    hols = client.get("/api/hrms/holidays", headers=hr1).json()["data"]
    assert {h["id"] for h in hols} == {"HOL-T1"}

    # Created announcement & holiday belong to T1 only
    assert client.post("/api/hrms/announcements", headers=hr1, json={"title": "New T1", "message": "Hello"}).status_code == 201
    assert client.post("/api/hrms/holidays", headers=hr1, json={"title": "New Hol", "holidayDate": "2027-05-01"}).status_code == 201
    hr2 = _hdr(client, "hr2@t2.in")
    assert all(a["title"] != "New T1" for a in client.get("/api/hrms/announcements", headers=hr2).json()["data"])
    assert all(h["title"] != "New Hol" for h in client.get("/api/hrms/holidays", headers=hr2).json()["data"])

    # Role assignment validation on POST /api/hrms/employees
    bad_role = client.post(
        "/api/hrms/employees",
        headers=hr1,
        json={"name": "Bad", "workEmail": "bad@t1.in", "department": "HR", "designation": "HR", "role": "TENANT_ADMIN"},
    )
    assert bad_role.status_code == 403, bad_role.text
    invalid_role = client.post(
        "/api/hrms/employees",
        headers=hr1,
        json={"name": "Inv", "workEmail": "inv@t1.in", "department": "HR", "designation": "HR", "role": "GODMODE"},
    )
    assert invalid_role.status_code == 400, invalid_role.text
    ok_emp = client.post(
        "/api/hrms/employees",
        headers=hr1,
        json={"name": "Good", "workEmail": "good@t1.in", "department": "HR", "designation": "Exec", "role": "EMPLOYEE"},
    )
    assert ok_emp.status_code == 201, ok_emp.text


# ---------------------------------------------------------------------------
# AUD-P1-05: Offer release cross-tenant employee modification blocked
# ---------------------------------------------------------------------------

def test_aud_p1_05_offer_release_blocks_cross_tenant_employee_and_allows_same_tenant(p1_env):
    client, TestingSession = p1_env
    hr1 = _hdr(client, "hr1@t1.in")

    # Attempt by explicit cross-tenant employeeId
    r_id = client.post(
        "/api/v1/recruitment/offers/release",
        headers=hr1,
        json={
            "employeeId": "EMP-2",
            "candidateName": "Tampered",
            "email": "emp2@t2.in",
            "position": "CEO",
            "department": "Executive",
            "sendEmail": False,
        },
    )
    assert r_id.status_code == 404, r_id.text

    # Attempt by cross-tenant email only (no employeeId)
    r_email = client.post(
        "/api/v1/recruitment/offers/release",
        headers=hr1,
        json={
            "candidateName": "Tampered Email",
            "email": "emp2@t2.in",
            "position": "CFO",
            "department": "Finance",
            "sendEmail": False,
        },
    )
    assert r_email.status_code == 404, r_email.text

    with TestingSession() as s:
        emp2 = s.get(Employee, "EMP-2")
        assert emp2.name == "Emp 2"
        assert emp2.designation == "Dev"
        docs = s.scalars(select(EmployeeDocument).where(EmployeeDocument.employee_id == "EMP-2")).all()
        notifs = s.scalars(select(NotificationItem).where(NotificationItem.employee_id == "EMP-2")).all()
        assert docs == []
        assert notifs == []

    # Same-tenant valid offer release works
    r_ok = client.post(
        "/api/v1/recruitment/offers/release",
        headers=hr1,
        json={
            "employeeId": "EMP-1",
            "candidateName": "Emp 1",
            "email": "emp1@t1.in",
            "position": "Senior Dev",
            "department": "Engineering",
            "sendEmail": False,
        },
    )
    assert r_ok.status_code == 200, r_ok.text
