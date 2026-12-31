"""Isolated regression tests for P2 Batch 5 fixes: AUD-P2-06 through AUD-P2-10."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import _resolve_runtime_env
from app.core.database import Base, get_db
from app.core.security import hash_pbkdf2_password
from app.main import create_app
from app.models.core import (
    AttendanceRecord,
    BonusBatch,
    Department,
    Employee,
    Organization,
    PayrollRun,
    PayrollRunItem,
    Reimbursement,
    Shift,
    ShiftSwapRequest,
    TenantRecord,
    UserAccount,
)
from app.routers.v1.payroll_exports import journal_lines


@pytest.fixture(scope="module")
def p2b5_env():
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
            Employee(id="ADM-1", name="Admin 1", work_email="adm1@t1.in", department="Admin", designation="Admin", role="ADMIN", organization_id="O1", is_active=1),
            Employee(id="HR-1", name="HR 1", work_email="hr1@t1.in", department="HR", designation="HR", role="HR", organization_id="O1", is_active=1),
            Employee(id="IT-1", name="IT 1", work_email="it1@t1.in", department="IT", designation="IT", role="IT_ADMIN", organization_id="O1", is_active=1),
            Employee(id="MGR-1", name="Mgr 1", work_email="mgr1@t1.in", department="Eng", designation="Mgr", role="MANAGER", organization_id="O1", is_active=1),
            Employee(id="EMP-1", name="Emp 1", work_email="emp1@t1.in", department="Eng", designation="Dev", role="EMPLOYEE", organization_id="O1", is_active=1),
            Employee(id="EMP-2", name="Emp 2", work_email="emp2@t2.in", department="Eng", designation="Dev", role="EMPLOYEE", organization_id="O2", is_active=1),
            UserAccount(id="u-adm1", employee_id="ADM-1", email="adm1@t1.in", password_hash=pw, role="ADMIN", is_locked=0),
            UserAccount(id="u-hr1", employee_id="HR-1", email="hr1@t1.in", password_hash=pw, role="HR", is_locked=0),
            UserAccount(id="u-it1", employee_id="IT-1", email="it1@t1.in", password_hash=pw, role="IT_ADMIN", is_locked=0),
            UserAccount(id="u-mgr1", employee_id="MGR-1", email="mgr1@t1.in", password_hash=pw, role="MANAGER", is_locked=0),
            UserAccount(id="u-emp1", employee_id="EMP-1", email="emp1@t1.in", password_hash=pw, role="EMPLOYEE", is_locked=0),
            Department(id="DEPT-1", name="Engineering", code="ENG", tenant_id="T1", organization_id="O1"),
            Shift(id="SHF-1", name="Day Shift", code="DAY", start_time="09:00", end_time="18:00", tenant_id="T1", is_active=1),
            AttendanceRecord(id="ATT-1", employee_id="EMP-1", work_date="2026-12-30", check_in="09:00:00", status="Present"),
            PayrollRun(id="PR-LOCK", tenant_id="T1", organization_id="O1", pay_period="2026-11", status="Locked", employee_count=1),
            PayrollRun(id="PR-PROC", tenant_id="T1", organization_id="O1", pay_period="2026-12", status="Processing", employee_count=1),
            PayrollRun(id="PR-T2", tenant_id="T2", organization_id="O2", pay_period="2026-12", status="Locked", employee_count=1),
            PayrollRun(id="PR-NULL", tenant_id=None, organization_id=None, pay_period="2026-10", status="Locked", employee_count=1),
            PayrollRunItem(id="PRI-PROC", payroll_run_id="PR-PROC", tenant_id="T1", employee_id="EMP-1", employee_name="Emp 1", department="Eng", gross_salary=Decimal("50000.00"), net_salary=Decimal("45000.00")),
            Reimbursement(id="RMB-INC", tenant_id="T1", employee_id="EMP-1", employee_name="Emp 1", department="Eng", category="Travel", title="Flight", expense_date="2026-12-01", pay_period="2026-12", amount=2000, status="Approved", include_in_payroll=True, created_at="2026-12-01T00:00:00Z", updated_at="2026-12-01T00:00:00Z"),
            Reimbursement(id="RMB-OTHER", tenant_id="T1", employee_id="EMP-1", employee_name="Emp 1", department="Eng", category="Travel", title="Future", expense_date="2026-12-01", pay_period="2027-01", amount=1000, status="Approved", include_in_payroll=True, created_at="2026-12-01T00:00:00Z", updated_at="2026-12-01T00:00:00Z"),
            BonusBatch(id="BON-INC", tenant_id="T1", name="Dec Bonus", bonus_type="Performance", pay_cycle="2026-12", payment_timing="payroll", total_amount=5000, total_tds=0, total_net=5000, status="Approved", created_by="HR-1", created_at="2026-12-01T00:00:00Z", updated_at="2026-12-01T00:00:00Z"),
            BonusBatch(id="BON-OTHER", tenant_id="T1", name="Jan Bonus", bonus_type="Performance", pay_cycle="2027-01", payment_timing="payroll", total_amount=5000, total_tds=0, total_net=5000, status="Approved", created_by="HR-1", created_at="2026-12-01T00:00:00Z", updated_at="2026-12-01T00:00:00Z"),
            ShiftSwapRequest(id="SWP-XT", employee_id="EMP-1", swap_with_id="EMP-2", target_date="2026-12-31", applied_on="2026-12-30", requested_shift="Day Shift", reason="Cross tenant swap test", status="Pending", tenant_id="T1"),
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
# AUD-P2-06: Config env precedence & no hardcoded Employee@123 default password
# ---------------------------------------------------------------------------

def test_aud_p2_06_env_precedence_and_no_hardcoded_default_password():
    assert _resolve_runtime_env("production", "development") == "production"
    assert _resolve_runtime_env("development", "production") == "production"
    assert _resolve_runtime_env("prod", "development") == "production"
    assert _resolve_runtime_env("staging", "development") == "staging"
    assert _resolve_runtime_env(None, None) == "development"

    emp_src = (Path(__file__).resolve().parents[1] / "app" / "routers" / "v1" / "employees.py").read_text(encoding="utf-8")
    assert "Employee@123" not in emp_src
    assert "secrets.token_urlsafe(12)" in emp_src


# ---------------------------------------------------------------------------
# AUD-P2-07: Accounting journal deducts LOP instead of booking to rounding
# ---------------------------------------------------------------------------

def test_aud_p2_07_accounting_journal_handles_lop_without_rounding_suspense():
    item_no_lop = SimpleNamespace(
        gross_salary=Decimal("50000.00"),
        lop_deduction=Decimal("0.00"),
        net_salary=Decimal("43000.00"),
        employee_pf=Decimal("1800.00"),
        employer_pf=Decimal("1800.00"),
        professional_tax=Decimal("200.00"),
        tds=Decimal("5000.00"),
        other_deductions=Decimal("0.00"),
        gratuity=Decimal("0.00"),
        insurance=Decimal("0.00"),
        reimbursement_amount=Decimal("0.00"),
        employer_contributions=Decimal("1800.00"),
    )
    lines_zero = journal_lines([item_no_lop], "2026-12")
    assert all(r[0] != "Payroll Rounding Differences" for r in lines_zero)
    assert round(sum(r[2] for r in lines_zero), 2) == round(sum(r[3] for r in lines_zero), 2)

    item_with_lop = SimpleNamespace(
        **{**item_no_lop.__dict__, "lop_deduction": Decimal("5000.00"), "net_salary": Decimal("38000.00")}
    )
    lines_lop = journal_lines([item_with_lop], "2026-12")
    assert all(r[0] != "Payroll Rounding Differences" for r in lines_lop)
    wages = next(r for r in lines_lop if r[0] == "Salaries and Employee Wages")
    assert wages[2] == 45000.0
    assert round(sum(r[2] for r in lines_lop), 2) == round(sum(r[3] for r in lines_lop), 2)


# ---------------------------------------------------------------------------
# AUD-P2-08: Payroll lifecycle (paymentReference, reimb/bonus Paid, payslip run tenant)
# ---------------------------------------------------------------------------

def test_aud_p2_08_payroll_lifecycle_and_payslip_tenant_validation(p2b5_env):
    client, TestingSession = p2b5_env
    hr1 = _hdr(client, "hr1@t1.in")

    # Paid without paymentReference -> 400
    assert client.patch("/api/v1/payroll/runs/PR-LOCK/status", headers=hr1, json={"status": "Paid"}).status_code == 400

    # confirm-payment marks included reimbursement & bonus batch Paid, leaves unrelated untouched
    r_pay = client.post(
        "/api/v1/payroll/runs/PR-PROC/confirm-payment",
        headers=hr1,
        json={"paymentReference": "UTR-DEC-9999", "paymentMethod": "NEFT"},
    )
    assert r_pay.status_code == 200, r_pay.text
    with TestingSession() as s:
        assert s.get(Reimbursement, "RMB-INC").status == "Paid"
        assert s.get(Reimbursement, "RMB-OTHER").status == "Approved"
        assert s.get(BonusBatch, "BON-INC").status == "Paid"
        assert s.get(BonusBatch, "BON-OTHER").status == "Approved"

    # Cross-tenant & NULL-tenant payrollRunId rejected on create_payslip
    assert client.post(
        "/api/v1/payroll/payslips", headers=hr1,
        json={"payrollRunId": "PR-T2", "employeeId": "EMP-1", "payPeriod": "2026-12", "grossSalary": 1000, "totalDeductions": 0, "netSalary": 1000},
    ).status_code == 404
    assert client.post(
        "/api/v1/payroll/payslips", headers=hr1,
        json={"payrollRunId": "PR-NULL", "employeeId": "EMP-1", "payPeriod": "2026-10", "grossSalary": 1000, "totalDeductions": 0, "netSalary": 1000},
    ).status_code == 404


# ---------------------------------------------------------------------------
# AUD-P2-09: Attendance, integration approval, and shift swap scope validation
# ---------------------------------------------------------------------------

def test_aud_p2_09_attendance_integration_and_shift_swap_validation(p2b5_env):
    client, _ = p2b5_env
    emp1 = _hdr(client, "emp1@t1.in")
    it1 = _hdr(client, "it1@t1.in")
    adm1 = _hdr(client, "adm1@t1.in")
    mgr1 = _hdr(client, "mgr1@t1.in")

    # Invalid punch-out date and negative breakMinutes rejected
    assert client.post("/api/v1/attendance/punch-out", headers=emp1, json={"workDate": "bad-date"}).status_code == 400
    assert client.post("/api/v1/attendance/punch-out", headers=emp1, json={"workDate": "2026-12-30", "breakMinutes": -5}).status_code == 400
    assert client.post("/api/v1/attendance/punch-out", headers=emp1, json={"workDate": "2026-12-30", "breakMinutes": 10}).status_code == 200

    # IT_ADMIN cannot self-approve integrations; ADMIN can
    assert client.put("/api/v1/integrations", headers=it1, json={"name": "Slack", "approvalStatus": "Approved"}).status_code == 403
    assert client.put("/api/v1/integrations", headers=adm1, json={"name": "Slack", "approvalStatus": "Approved"}).status_code == 200

    # Admin/Manager cannot approve shift swap whose swap_with_id is outside tenant/team scope
    assert client.post("/api/v1/shifts/swaps/SWP-XT/review", headers=adm1, json={"status": "Approved"}).status_code == 403


# ---------------------------------------------------------------------------
# AUD-P2-10: No raw exc.orig leakage + clean 409 & usable session after rollback
# ---------------------------------------------------------------------------

def test_aud_p2_10_sanitized_integrity_errors_and_usable_session(p2b5_env):
    client, _ = p2b5_env
    adm1 = _hdr(client, "adm1@t1.in")

    r_dept = client.post("/api/v1/departments", headers=adm1, json={"name": "Engineering", "code": "ENG"})
    assert r_dept.status_code == 409, r_dept.text
    assert "UNIQUE constraint" not in r_dept.text
    assert "core.departments" not in r_dept.text

    r_shift = client.post("/api/v1/shifts", headers=adm1, json={"name": "Day Shift", "code": "DAY", "startTime": "09:00", "endTime": "18:00"})
    assert r_shift.status_code == 409, r_shift.text
    assert "UNIQUE constraint" not in r_shift.text

    # Session remains usable immediately after conflict rollbacks
    assert client.get("/api/v1/departments", headers=adm1).status_code == 200
