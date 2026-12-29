"""Phase 4 regression tests for:
- BUG-01: Payroll attendance validation gate (empty/missing attendance -> provisional, canConfirm=False)
- BUG-02: Duplicate attendance punch-in returns 409 Conflict (no duplicate rows created)
- BUG-03: Employee directory ?search= case-insensitive filtering with tenant & RBAC preservation
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

os.environ["DATABASE_URL"] = ""
os.environ["NODE_ENV"] = "test"

from app.core.database import Base, get_db  # noqa: E402
from app.core.security import hash_pbkdf2_password  # noqa: E402
from app.main import create_app  # noqa: E402
from app.models.core import (  # noqa: E402
    AttendanceRecord,
    Employee,
    Organization,
    PayrollRun,
    SalaryStructure,
    TenantRecord,
    UserAccount,
)


def _auth(client: TestClient, email: str, password: str = "Pass@123") -> dict[str, str]:
    res = client.post("/api/v1/auth/login", json={"identifier": email, "password": password})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['accessToken']}"}


@pytest.fixture()
def phase4_env():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        execution_options={
            "schema_translate_map": {
                "core": None,
                "workforce": None,
                "payroll": None,
                "operations": None,
                "talent": None,
                "it_assets": None,
                "platform": None,
            }
        },
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    pw_hash = hash_pbkdf2_password("Pass@123")
    with TestingSession() as db:
        db.add(TenantRecord(id="TEN-A", name="Tenant A", domain="a.in", plan_name="Enterprise", status="Active"))
        db.add(Organization(id="ORG-A", tenant_id="TEN-A", name="Org A", tagline="A", domain="a.in", status="ACTIVE"))
        db.add(TenantRecord(id="TEN-B", name="Tenant B", domain="b.in", plan_name="Enterprise", status="Active"))
        db.add(Organization(id="ORG-B", tenant_id="TEN-B", name="Org B", tagline="B", domain="b.in", status="ACTIVE"))

        rows = [
            ("HR-A", "hr@a.in", "HR A", "HR", "ORG-A", "Human Resources", "HR Lead"),
            ("EMP-A1", "synth@a.in", "P4 Synth User", "EMPLOYEE", "ORG-A", "Engineering", "QA Analyst"),
            ("EMP-A2", "other@a.in", "Vikram Rao", "EMPLOYEE", "ORG-A", "Finance", "Accountant"),
            ("EMP-B1", "synth@b.in", "P4 Synth Outsider", "EMPLOYEE", "ORG-B", "Engineering", "QA Analyst"),
        ]
        for eid, email, name, role, org_id, dept, desig in rows:
            db.add(Employee(id=eid, name=name, work_email=email, department=dept, designation=desig, role=role, organization_id=org_id, is_active=1))
            db.add(UserAccount(id=f"u-{eid}", employee_id=eid, email=email, password_hash=pw_hash, role=role, is_locked=0))

        db.add(SalaryStructure(
            id="SAL-A1", tenant_id="TEN-A", organization_id="ORG-A", employee_id="EMP-A1",
            department="Engineering", location="Hyderabad", grade="L1", effective_from="2027-01-01",
            annual_ctc=600000, monthly_ctc=50000, basic_salary=25000, gross_salary=48000, net_salary=45000, status="Active",
        ))
        db.commit()

    app = create_app()

    def _override():
        with TestingSession() as s:
            yield s

    app.dependency_overrides[get_db] = _override
    with TestClient(app) as client:
        yield client, TestingSession
    app.dependency_overrides.clear()
    engine.dispose()


def test_bug01_empty_payroll_run_blocks_confirmation(phase4_env):
    client, _ = phase4_env
    hr = _auth(client, "hr@a.in")

    created = client.post("/api/v1/payroll/runs", headers=hr, json={"payPeriod": "April 2027"})
    assert created.status_code == 201, created.text
    run_id = created.json()["id"]

    detail = client.get(f"/api/v1/payroll/runs/{run_id}", headers=hr)
    assert detail.status_code == 200, detail.text
    data = detail.json()["data"]
    assert data["validationStatus"] == "Attendance Validation Pending"
    assert data["totalsAreProvisional"] is True
    assert data["canConfirm"] is False
    assert data["provisionalGross"] == data["totalGross"]
    assert data["validatedGross"] is None


def test_bug01_calculated_run_with_missing_vs_present_attendance(phase4_env):
    client, TestingSession = phase4_env
    hr = _auth(client, "hr@a.in")

    # Calculate WITHOUT attendance -> provisional, canConfirm=False
    calc1 = client.post("/api/v1/payroll/runs/calculate", headers=hr, json={"payPeriod": "May 2027", "employeeIds": ["EMP-A1"]})
    assert calc1.status_code == 201, calc1.text
    r1 = client.get(f"/api/v1/payroll/runs/{calc1.json()['id']}", headers=hr).json()["data"]
    assert r1["validationStatus"] == "Attendance Validation Pending"
    assert r1["totalsAreProvisional"] is True
    assert r1["canConfirm"] is False

    # Add attendance record for May 2027, recalculate -> Validated, canConfirm=True
    with TestingSession() as db:
        db.add(AttendanceRecord(id="ATT-MAY-1", employee_id="EMP-A1", work_date="2027-05-03", check_in="09:30", check_out="18:30", status="Present", work_mode="office"))
        db.commit()

    calc2 = client.post("/api/v1/payroll/runs/calculate", headers=hr, json={"payPeriod": "May 2027", "employeeIds": ["EMP-A1"], "allowRecalculate": True})
    assert calc2.status_code in (200, 201), calc2.text
    r2 = client.get(f"/api/v1/payroll/runs/{calc2.json()['id']}", headers=hr).json()["data"]
    assert r2["validationStatus"] == "Validated"
    assert r2["totalsAreProvisional"] is False
    assert r2["canConfirm"] is True


def test_bug02_duplicate_punch_in_returns_409_no_duplicate_row(phase4_env):
    client, TestingSession = phase4_env
    emp = _auth(client, "synth@a.in")

    first = client.post("/api/v1/attendance/punch-in", headers=emp, json={"workDate": "2027-04-01", "workMode": "remote"})
    assert first.status_code == 201, first.text

    second = client.post("/api/v1/attendance/punch-in", headers=emp, json={"workDate": "2027-04-01", "workMode": "office"})
    assert second.status_code == 409, second.text
    assert second.json().get("code") == "ALREADY_PUNCHED_IN"

    with TestingSession() as db:
        count = db.scalar(
            select(func.count()).select_from(AttendanceRecord).where(
                AttendanceRecord.employee_id == "EMP-A1",
                AttendanceRecord.work_date == "2027-04-01",
            )
        )
        assert count == 1


def test_bug03_employee_search_filters_and_preserves_tenant_isolation(phase4_env):
    client, _ = phase4_env
    hr = _auth(client, "hr@a.in")

    # Partial match (must NOT include Tenant B's "P4 Synth Outsider")
    partial = client.get("/api/v1/employees?search=P4%20Synth", headers=hr)
    assert partial.status_code == 200
    assert partial.json()["count"] == 1
    assert partial.json()["data"][0]["id"] == "EMP-A1"

    # Case-insensitive match
    ci = client.get("/api/v1/employees?search=p4%20synth", headers=hr)
    assert ci.status_code == 200
    assert ci.json()["count"] == 1
    assert ci.json()["data"][0]["id"] == "EMP-A1"

    # Empty search returns full tenant directory (3 active Tenant A employees)
    empty = client.get("/api/v1/employees?search=", headers=hr)
    assert empty.status_code == 200
    assert empty.json()["count"] == 3

    # No-result search returns 0
    none = client.get("/api/v1/employees?search=NoSuchPersonXYZ", headers=hr)
    assert none.status_code == 200
    assert none.json()["count"] == 0
