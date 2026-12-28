"""Regression tests for BUG-01 (IT Software RBAC), BUG-02 (Payroll runs RBAC),
BUG-03 (GET single Leave/Task by ID), and BUG-04 (Platform modules/plans RBAC)."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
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
    Employee,
    ItSoftware,
    LeaveRequest,
    Organization,
    PayrollRun,
    PlatformModule,
    SubscriptionPlan,
    TaskItem,
    TenantRecord,
    UserAccount,
)


def _auth(client: TestClient, email: str, password: str = "Pass@123") -> dict[str, str]:
    res = client.post("/api/v1/auth/login", json={"identifier": email, "password": password})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['accessToken']}"}


@pytest.fixture()
def rbac_env():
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
        db.add(TenantRecord(id="TEN-1", name="Tenant One", domain="t1.in", plan_name="Enterprise", status="Active"))
        db.add(Organization(id="ORG-1", tenant_id="TEN-1", name="Org One", tagline="Test Org", domain="t1.in", status="ACTIVE"))
        accounts = [
            ("SA-1", "sa@t1.in", "SUPER_ADMIN", None),
            ("ADM-1", "admin@t1.in", "ADMIN", "ORG-1"),
            ("IT-1", "it@t1.in", "IT_ADMIN", "ORG-1"),
            ("HR-1", "hr@t1.in", "HR", "ORG-1"),
            ("MGR-1", "mgr@t1.in", "MANAGER", "ORG-1"),
            ("TL-1", "tl@t1.in", "TEAM_LEAD", "ORG-1"),
            ("EMP-1", "emp1@t1.in", "EMPLOYEE", "ORG-1"),
            ("EMP-2", "emp2@t1.in", "EMPLOYEE", "ORG-1"),
        ]
        for eid, email, role, org_id in accounts:
            db.add(Employee(id=eid, name=eid, work_email=email, department="Eng", designation=role, role=role, organization_id=org_id, is_active=1))
            db.add(UserAccount(id=f"u-{eid}", employee_id=eid, email=email, password_hash=pw_hash, role=role, is_locked=0))

        db.add(ItSoftware(id="SW-1", tenant_id="TEN-1", name="M365", vendor="Microsoft", total_seats=50, used_seats=10, status="active"))
        db.add(PayrollRun(id="PR-1", tenant_id="TEN-1", pay_period="January 2027", status="Calculated", employee_count=2, total_gross=100000.0, total_deductions=5000.0, total_net=95000.0))
        db.add(LeaveRequest(id="LV-1", employee_id="EMP-1", leave_type="Casual Leave", start_date="2027-01-10", end_date="2027-01-11", days=2.0, reason="Personal", status="Pending"))
        db.add(TaskItem(id="TSK-1", title="Own task", assignee_id="EMP-1", assigned_by="MGR-1", status="To do", priority="Medium"))
        db.add(PlatformModule(id="MOD-1", name="Payroll", category="Finance", status=1))
        db.add(SubscriptionPlan(id="PLN-1", name="Starter", tier="Starter", price=99.0, annual_price=999.0, status="Active"))
        db.commit()

    app = create_app()

    def _override_get_db():
        with TestingSession() as session:
            yield session

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()
    engine.dispose()


def test_bug01_it_software_rbac(rbac_env: TestClient):
    for allowed in ("admin@t1.in", "it@t1.in", "hr@t1.in"):
        res = rbac_env.get("/api/v1/it/software", headers=_auth(rbac_env, allowed))
        assert res.status_code == 200, f"{allowed} got {res.status_code}"
        assert res.json()["count"] == 1

    for denied in ("emp1@t1.in", "tl@t1.in", "mgr@t1.in"):
        res = rbac_env.get("/api/v1/it/software", headers=_auth(rbac_env, denied))
        assert res.status_code == 403, f"{denied} should be 403, got {res.status_code}"


def test_bug02_payroll_runs_rbac(rbac_env: TestClient):
    for allowed in ("admin@t1.in", "hr@t1.in"):
        res = rbac_env.get("/api/v1/payroll/runs", headers=_auth(rbac_env, allowed))
        assert res.status_code == 200, f"{allowed} got {res.status_code}"

    # Platform Super Admin without a tenant org is blocked by tenant context guard.
    sa_res = rbac_env.get("/api/v1/payroll/runs", headers=_auth(rbac_env, "sa@t1.in"))
    assert sa_res.status_code == 403, f"sa@t1.in should be 403, got {sa_res.status_code}"

    for denied in ("it@t1.in", "emp1@t1.in", "tl@t1.in", "mgr@t1.in"):
        res = rbac_env.get("/api/v1/payroll/runs", headers=_auth(rbac_env, denied))
        assert res.status_code == 403, f"{denied} should be 403, got {res.status_code}"


def test_bug03_single_leave_and_task_get(rbac_env: TestClient):
    emp1 = _auth(rbac_env, "emp1@t1.in")
    emp2 = _auth(rbac_env, "emp2@t1.in")
    admin = _auth(rbac_env, "admin@t1.in")

    assert rbac_env.get("/api/v1/leaves/LV-1", headers=emp1).status_code == 200
    assert rbac_env.get("/api/v1/leaves/LV-1", headers=admin).status_code == 200
    assert rbac_env.get("/api/v1/leaves/LV-1", headers=emp2).status_code == 403
    assert rbac_env.get("/api/v1/leaves/NO-SUCH-ID", headers=admin).status_code == 404

    assert rbac_env.get("/api/v1/tasks/TSK-1", headers=emp1).status_code == 200
    assert rbac_env.get("/api/v1/tasks/TSK-1", headers=admin).status_code == 200
    assert rbac_env.get("/api/v1/tasks/TSK-1", headers=emp2).status_code == 403
    assert rbac_env.get("/api/v1/tasks/NO-SUCH-ID", headers=admin).status_code == 404


def test_bug04_platform_modules_and_plans_rbac(rbac_env: TestClient):
    sa = _auth(rbac_env, "sa@t1.in")
    admin = _auth(rbac_env, "admin@t1.in")
    hr = _auth(rbac_env, "hr@t1.in")
    emp = _auth(rbac_env, "emp1@t1.in")

    assert rbac_env.get("/api/v1/platform/modules", headers=sa).status_code == 200
    for hdr in (admin, hr, emp):
        assert rbac_env.get("/api/v1/platform/modules", headers=hdr).status_code == 403

    assert rbac_env.get("/api/v1/platform/plans", headers=sa).status_code == 200
    assert rbac_env.get("/api/v1/platform/plans", headers=admin).status_code == 200
    for hdr in (hr, emp):
        assert rbac_env.get("/api/v1/platform/plans", headers=hdr).status_code == 403
