"""Isolated regression tests for Batch 2 P1 security fixes: AUD-P1-06 through AUD-P1-10."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base, get_db
from app.core.security import CurrentUser, hash_pbkdf2_password
from app.main import create_app
from app.models.core import (
    Employee,
    Organization,
    PayrollRun,
    PayslipRecord,
    SaInvoice,
    TenantRecord,
    UserAccount,
)
from app.routers.v1.licensing import _resolve_admin_org_context


@pytest.fixture(scope="module")
def p1b2_env():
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
            Organization(id="O1", tenant_id="T1", name="Org One", tagline="T1", domain="t1.in", status="ACTIVE"),
            Organization(id="O2", tenant_id="T2", name="Org Two", tagline="T2", domain="t2.in", status="ACTIVE"),
            Employee(id="SA-1", name="Super Admin", work_email="sa@platform.in", department="Platform", designation="SA", role="SUPER_ADMIN", organization_id=None, is_active=1),
            Employee(id="ADM-1", name="Admin 1", work_email="adm1@t1.in", department="Admin", designation="Admin", role="ADMIN", organization_id="O1", is_active=1),
            Employee(id="TA-1", name="Tenant Admin 1", work_email="ta1@t1.in", department="Admin", designation="Tenant Admin", role="TENANT_ADMIN", organization_id="O1", is_active=1),
            Employee(id="HR-1", name="HR 1", work_email="hr1@t1.in", department="HR", designation="HR", role="HR", organization_id="O1", is_active=1),
            Employee(id="EMP-1", name="Emp 1", work_email="emp1@t1.in", department="Engineering", designation="Dev", role="EMPLOYEE", organization_id="O1", is_active=1),
            Employee(id="EMP-PW", name="Emp PW", work_email="emppw@t1.in", department="Engineering", designation="Dev", role="EMPLOYEE", organization_id="O1", is_active=1),
            Employee(id="ADM-2", name="Admin 2", work_email="adm2@t2.in", department="Admin", designation="Admin", role="ADMIN", organization_id="O2", is_active=1),
            Employee(id="ADM-ORPHAN", name="Orphan Admin", work_email="orphan@none.in", department="Admin", designation="Admin", role="ADMIN", organization_id=None, is_active=1),
            UserAccount(id="u-sa1", employee_id="SA-1", email="sa@platform.in", password_hash=pw, role="SUPER_ADMIN", is_locked=0),
            UserAccount(id="u-adm1", employee_id="ADM-1", email="adm1@t1.in", password_hash=pw, role="ADMIN", is_locked=0),
            UserAccount(id="u-ta1", employee_id="TA-1", email="ta1@t1.in", password_hash=pw, role="TENANT_ADMIN", is_locked=0),
            UserAccount(id="u-hr1", employee_id="HR-1", email="hr1@t1.in", password_hash=pw, role="HR", is_locked=0),
            UserAccount(id="u-emp1", employee_id="EMP-1", email="emp1@t1.in", password_hash=pw, role="EMPLOYEE", is_locked=0),
            UserAccount(id="u-emppw", employee_id="EMP-PW", email="emppw@t1.in", password_hash=pw, role="EMPLOYEE", is_locked=0),
            UserAccount(id="u-adm2", employee_id="ADM-2", email="adm2@t2.in", password_hash=pw, role="ADMIN", is_locked=0),
            SaInvoice(id="INV-NULL", organization_id=None, company="Legacy", plan="Starter", amount=100.0, tax=18.0, invoice_date="2026-12-01", due_date="2026-12-15", status="Pending", payment_method=""),
            SaInvoice(id="INV-O2", organization_id="O2", company="Org Two", plan="Pro", amount=200.0, tax=36.0, invoice_date="2026-12-01", due_date="2026-12-15", status="Pending", payment_method=""),
            PayrollRun(id="PR-NULL", tenant_id=None, organization_id=None, pay_period="2026-11", status="Locked", employee_count=1),
            PayrollRun(id="PR-T1-OK", tenant_id="T1", organization_id="O1", pay_period="2026-12", status="Locked", employee_count=1),
            PayslipRecord(id="SLIP-NULL", tenant_id=None, employee_id="EMP-1", employee_name="Emp 1", pay_period="2026-11", gross_salary=50000, total_deductions=5000, net_salary=45000),
        ])
        s.commit()

    app = create_app()

    def override_get_db():
        with TestingSession() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client, app, TestingSession
    app.dependency_overrides.clear()


def _hdr(client: TestClient, email: str, password: str = "Pass@123") -> dict[str, str]:
    res = client.post("/api/v1/auth/login", json={"identifier": email, "password": password})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['accessToken']}"}


# ---------------------------------------------------------------------------
# AUD-P1-06: Licensing IDOR & global Org #1 fallback removed
# ---------------------------------------------------------------------------

def test_aud_p1_06_invoice_idor_and_org_fallback_removed(p1b2_env):
    client, _, TestingSession = p1b2_env
    sa = _hdr(client, "sa@platform.in")
    adm1 = _hdr(client, "adm1@t1.in")

    # NULL organization_id invoice fails closed with 403
    assert client.get("/api/v1/admin/invoices/INV-NULL", headers=adm1).status_code == 403
    # Cross-tenant invoice fails closed with 403
    assert client.get("/api/v1/admin/invoices/INV-O2", headers=adm1).status_code == 403

    # create_invoice populates organization_id from matching company name
    created = client.post(
        "/api/v1/billing/invoices",
        headers=sa,
        json={"company": "Org One", "plan": "Starter", "amount": 500, "tax": 90, "date": "2026-12-01", "dueDate": "2026-12-15"},
    )
    assert created.status_code == 201, created.text
    inv_id = created.json()["id"]
    with TestingSession() as s:
        assert s.get(SaInvoice, inv_id).organization_id == "O1"

    # Own org invoice succeeds
    assert client.get(f"/api/v1/admin/invoices/{inv_id}", headers=adm1).status_code == 200

    # Orphan admin does NOT fall back to Organization #1
    with TestingSession() as s:
        orphan = CurrentUser(
            id="u-orphan", employee_id="ADM-ORPHAN", email="orphan@none.in",
            role="ADMIN", account_status="ACTIVE", can_login=True,
            can_check_in=True, can_check_out=True, suspension=None,
        )
        org, tenant, _ = _resolve_admin_org_context(s, orphan)
        assert org is None
        assert tenant is None


# ---------------------------------------------------------------------------
# AUD-P1-07: Payroll NULL tenant bypass eliminated
# ---------------------------------------------------------------------------

def test_aud_p1_07_payroll_null_tenant_records_fail_closed(p1b2_env):
    client, _, _ = p1b2_env
    hr1 = _hdr(client, "hr1@t1.in")

    assert client.get("/api/v1/payroll/runs/PR-NULL", headers=hr1).status_code == 404
    assert client.patch("/api/v1/payroll/runs/PR-NULL/status", headers=hr1, json={"status": "Paid"}).status_code == 404
    assert client.get("/api/v1/payroll/runs/PR-NULL/register.csv", headers=hr1).status_code == 404
    assert client.get("/api/v1/payroll/runs/PR-NULL/bank-advice.csv", headers=hr1).status_code == 404
    assert client.get("/api/v1/payroll/payslips/SLIP-NULL/pdf", headers=hr1).status_code == 404

    # Legitimate same-tenant run still accessible
    assert client.get("/api/v1/payroll/runs/PR-T1-OK", headers=hr1).status_code == 200


# ---------------------------------------------------------------------------
# AUD-P1-08: Shifts metadata isolated per tenant
# ---------------------------------------------------------------------------

def test_aud_p1_08_shift_metadata_isolated_by_tenant(p1b2_env):
    client, _, TestingSession = p1b2_env
    adm1 = _hdr(client, "adm1@t1.in")
    adm2 = _hdr(client, "adm2@t2.in")

    r1 = client.post(
        "/api/v1/shifts",
        headers=adm1,
        json={"name": "T1 Special", "code": "T1SP", "startTime": "09:00", "endTime": "18:00", "description": "Tenant 1 only"},
    )
    assert r1.status_code == 201, r1.text
    s1_id = r1.json()["id"]

    r2 = client.post(
        "/api/v1/shifts",
        headers=adm2,
        json={"name": "T2 Special", "code": "T2SP", "startTime": "10:00", "endTime": "19:00", "description": "Tenant 2 only"},
    )
    assert r2.status_code == 201, r2.text
    s2_id = r2.json()["id"]

    with TestingSession() as s:
        o1_meta = json.loads(s.get(Organization, "O1").config_json or "{}").get("shiftMeta", {})
        o2_meta = json.loads(s.get(Organization, "O2").config_json or "{}").get("shiftMeta", {})
        assert s1_id in o1_meta and s2_id not in o1_meta
        assert s2_id in o2_meta and s1_id not in o2_meta


# ---------------------------------------------------------------------------
# AUD-P1-09: Duplicate /change-password removed, complexity + revocation active
# ---------------------------------------------------------------------------

def test_aud_p1_09_single_change_password_route_enforces_complexity_and_revokes_sessions(p1b2_env):
    from app.routers.v1.auth import router as auth_router

    client, _, _ = p1b2_env
    matches = [
        r for r in auth_router.routes
        if getattr(r, "path", None) in {"/auth/change-password", "/change-password"}
        and "POST" in (getattr(r, "methods", None) or set())
    ]
    assert len(matches) == 1, f"Expected 1 POST /auth/change-password route, found {len(matches)}"

    emp_hdr = _hdr(client, "emppw@t1.in")
    weak = client.post(
        "/api/v1/auth/change-password",
        headers=emp_hdr,
        json={"currentPassword": "Pass@123", "newPassword": "alllowercase"},
    )
    assert weak.status_code == 400, weak.text
    assert weak.json().get("code") == "WEAK_PASSWORD"

    ok = client.post(
        "/api/v1/auth/change-password",
        headers=emp_hdr,
        json={"currentPassword": "Pass@123", "newPassword": "Strong@123"},
    )
    assert ok.status_code == 200, ok.text

    # Old JWT must be invalidated by token_version bump
    assert client.get("/api/v1/auth/me", headers=emp_hdr).status_code == 401
    # New password works
    new_hdr = _hdr(client, "emppw@t1.in", password="Strong@123")
    assert client.get("/api/v1/auth/me", headers=new_hdr).status_code == 200


# ---------------------------------------------------------------------------
# AUD-P1-10: Credential reset guards ADMIN/TENANT_ADMIN and revokes sessions
# ---------------------------------------------------------------------------

def test_aud_p1_10_credential_reset_blocks_admins_and_revokes_employee_sessions(p1b2_env):
    client, _, _ = p1b2_env
    hr1 = _hdr(client, "hr1@t1.in")

    # HR cannot reset ADMIN or TENANT_ADMIN credentials
    r_adm = client.post("/api/v1/employees/ADM-1/send-credentials", headers=hr1, json={"password": "NewPass@123"})
    assert r_adm.status_code == 403, r_adm.text
    assert r_adm.json().get("code") == "ADMIN_ROLE_REQUIRED"

    r_ta = client.post("/api/v1/employees/TA-1/send-credentials", headers=hr1, json={"password": "NewPass@123"})
    assert r_ta.status_code == 403, r_ta.text
    assert r_ta.json().get("code") == "ADMIN_ROLE_REQUIRED"

    # HR can reset regular EMPLOYEE credentials, invalidating existing JWT
    old_emp_hdr = _hdr(client, "emp1@t1.in")
    r_ok = client.post("/api/v1/employees/EMP-1/send-credentials", headers=hr1, json={"password": "ResetPass@123"})
    assert r_ok.status_code == 200, r_ok.text
    assert client.get("/api/v1/auth/me", headers=old_emp_hdr).status_code == 401
    new_emp_hdr = _hdr(client, "emp1@t1.in", password="ResetPass@123")
    assert client.get("/api/v1/auth/me", headers=new_emp_hdr).status_code == 200
