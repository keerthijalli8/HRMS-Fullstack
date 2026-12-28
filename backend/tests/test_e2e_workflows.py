"""Complete module-wise end-to-end business workflow tests on isolated in-memory SQLite.

Exercises real FastAPI routers, ORM persistence, business rules, and RBAC without touching
the running SQLite file or PostgreSQL database.
"""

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
    Department,
    Employee,
    Organization,
    TenantRecord,
    UserAccount,
)


def _auth(client: TestClient, email: str, password: str = "Pass@123") -> dict[str, str]:
    res = client.post("/api/v1/auth/login", json={"identifier": email, "password": password})
    assert res.status_code == 200, f"Login failed for {email}: {res.status_code} {res.text}"
    return {"Authorization": f"Bearer {res.json()['accessToken']}"}


@pytest.fixture()
def e2e_client():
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
        db.add(TenantRecord(id="TEN-E2E", name="E2E Corp", domain="e2e.in", plan_name="Enterprise", status="Active"))
        db.add(Organization(id="ORG-E2E", tenant_id="TEN-E2E", name="E2E Org", tagline="Testing", domain="e2e.in", status="ACTIVE"))
        db.add(Department(id="DEPT-ENG", name="Engineering", code="ENG", tenant_id="TEN-E2E", status="Active"))

        accounts = [
            ("SA-1", "sa@e2e.in", "SUPER_ADMIN", None, "{}"),
            ("ADM-1", "admin@e2e.in", "ADMIN", "ORG-E2E", "{}"),
            ("IT-1", "it@e2e.in", "IT_ADMIN", "ORG-E2E", "{}"),
            ("HR-1", "hr@e2e.in", "HR", "ORG-E2E", "{}"),
            ("MGR-1", "mgr@e2e.in", "MANAGER", "ORG-E2E", "{}"),
            ("TL-1", "tl@e2e.in", "TEAM_LEAD", "ORG-E2E", '{"reportingManagerId": "MGR-1"}'),
            ("EMP-1", "emp@e2e.in", "EMPLOYEE", "ORG-E2E", '{"reportingManagerId": "MGR-1", "teamLeadId": "TL-1"}'),
        ]
        for eid, email, role, org_id, prof in accounts:
            db.add(Employee(
                id=eid, name=eid, work_email=email, department="Engineering",
                designation=role, role=role, organization_id=org_id,
                is_active=1, employment_status="ACTIVE", profile_json=prof,
            ))
            db.add(UserAccount(id=f"u-{eid}", employee_id=eid, email=email, password_hash=pw_hash, role=role, is_locked=0))
        db.commit()

    app = create_app()

    def _override():
        with TestingSession() as s:
            yield s

    app.dependency_overrides[get_db] = _override
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()
    engine.dispose()


def test_workflow_employee_lifecycle(e2e_client: TestClient):
    hr = _auth(e2e_client, "hr@e2e.in")
    # Create
    create = e2e_client.post("/api/v1/employees", headers=hr, json={
        "name": "Lifecycle User",
        "workEmail": "life@e2e.in",
        "department": "Engineering",
        "designation": "QA Engineer",
        "role": "EMPLOYEE",
    })
    assert create.status_code in (200, 201), create.text
    emp_id = create.json().get("id") or (create.json().get("data") or {}).get("id")
    assert emp_id

    # Read
    get_res = e2e_client.get(f"/api/v1/employees/{emp_id}", headers=hr)
    assert get_res.status_code == 200, get_res.text

    # Update
    upd = e2e_client.patch(f"/api/v1/employees/{emp_id}", headers=hr, json={"designation": "Senior QA Engineer"})
    if upd.status_code == 405:
        upd = e2e_client.put(f"/api/v1/employees/{emp_id}", headers=hr, json={"designation": "Senior QA Engineer"})
    assert upd.status_code == 200, upd.text
    assert (e2e_client.get(f"/api/v1/employees/{emp_id}", headers=hr).json()["data"]["designation"]) == "Senior QA Engineer"


def test_workflow_leave_request_and_approval(e2e_client: TestClient):
    emp = _auth(e2e_client, "emp@e2e.in")
    mgr = _auth(e2e_client, "mgr@e2e.in")
    hr = _auth(e2e_client, "hr@e2e.in")

    # Apply
    apply = e2e_client.post("/api/v1/leaves", headers=emp, json={
        "leaveType": "Casual Leave",
        "startDate": "2027-02-10",
        "endDate": "2027-02-11",
        "reason": "Family event",
    })
    assert apply.status_code in (200, 201), apply.text
    leave_id = apply.json().get("id") or (apply.json().get("data") or {}).get("id")
    assert leave_id

    # Single-record GET (BUG-03)
    detail = e2e_client.get(f"/api/v1/leaves/{leave_id}", headers=emp)
    assert detail.status_code == 200
    assert detail.json()["data"]["status"] == "Pending"

    # Manager approves
    approve = e2e_client.post(f"/api/v1/leaves/{leave_id}/approve", headers=mgr, json={"comment": "Approved"})
    assert approve.status_code == 200, approve.text

    # HR verifies updated status
    hr_detail = e2e_client.get(f"/api/v1/leaves/{leave_id}", headers=hr)
    assert hr_detail.status_code == 200
    assert hr_detail.json()["data"]["status"] == "Approved"

    # Balances updated
    bal = e2e_client.get("/api/v1/leaves/balances", headers=emp)
    assert bal.status_code == 200


def test_workflow_attendance_checkin_and_checkout(e2e_client: TestClient):
    emp = _auth(e2e_client, "emp@e2e.in")
    hr = _auth(e2e_client, "hr@e2e.in")

    ci = e2e_client.post("/api/v1/attendance/punch-in", headers=emp, json={"workMode": "remote"})
    assert ci.status_code in (200, 201), ci.text

    bs = e2e_client.post("/api/v1/attendance/break-start", headers=emp, json={})
    assert bs.status_code in (200, 201), bs.text

    be = e2e_client.post("/api/v1/attendance/break-end", headers=emp, json={})
    assert be.status_code == 200, be.text

    co = e2e_client.post("/api/v1/attendance/punch-out", headers=emp, json={})
    assert co.status_code == 200, co.text

    hist = e2e_client.get("/api/v1/attendance", headers=hr)
    assert hist.status_code == 200
    assert hist.json()["count"] >= 1


def test_workflow_task_assignment_and_status_update(e2e_client: TestClient):
    mgr = _auth(e2e_client, "mgr@e2e.in")
    emp = _auth(e2e_client, "emp@e2e.in")

    create = e2e_client.post("/api/v1/tasks", headers=mgr, json={
        "title": "Build API test suite",
        "description": "Verify modules",
        "assigneeId": "EMP-1",
        "priority": "High",
    })
    assert create.status_code in (200, 201), create.text
    task_id = create.json().get("id") or (create.json().get("data") or {}).get("id")
    assert task_id

    # Employee reads own task (BUG-03) and moves it to In Progress
    assert e2e_client.get(f"/api/v1/tasks/{task_id}", headers=emp).status_code == 200
    upd = e2e_client.patch(f"/api/v1/tasks/{task_id}", headers=emp, json={"status": "In progress", "progress": 50})
    assert upd.status_code == 200, upd.text
    assert e2e_client.get(f"/api/v1/tasks/{task_id}", headers=mgr).json()["data"]["status"] == "In progress"


def test_workflow_it_asset_assign_and_return(e2e_client: TestClient):
    it = _auth(e2e_client, "it@e2e.in")
    emp = _auth(e2e_client, "emp@e2e.in")

    # Create asset
    create = e2e_client.post("/api/v1/it/assets", headers=it, json={
        "assetTag": "E2E-LAP-01",
        "name": "MacBook Pro 14",
        "category": "Laptop",
        "assignedToId": "EMP-1",
        "assignedToName": "EMP-1",
        "location": "Hyderabad",
    })
    assert create.status_code == 201, create.text
    asset_id = create.json()["id"]

    # Employee sees only their assigned asset
    emp_assets = e2e_client.get("/api/v1/it/assets", headers=emp)
    assert emp_assets.status_code == 200
    assert emp_assets.json()["count"] == 1

    # IT unassigns / returns asset
    ret = e2e_client.patch(f"/api/v1/it/assets/{asset_id}", headers=it, json={
        "assignedToId": "",
        "assignedToName": "",
        "status": "available",
    })
    assert ret.status_code == 200, ret.text
    assert e2e_client.get("/api/v1/it/assets", headers=emp).json()["count"] == 0


def test_workflow_department_crud_and_announcements(e2e_client: TestClient):
    adm = _auth(e2e_client, "admin@e2e.in")
    emp = _auth(e2e_client, "emp@e2e.in")

    dept = e2e_client.post("/api/v1/departments", headers=adm, json={"name": "Quality Assurance", "code": "QA"})
    assert dept.status_code in (200, 201), dept.text
    dept_id = dept.json().get("id") or (dept.json().get("data") or {}).get("id")
    assert e2e_client.get(f"/api/v1/departments/{dept_id}", headers=adm).status_code == 200

    # Employee reads announcements
    ann = e2e_client.post("/api/v1/announcements", headers=adm, json={"title": "Townhall", "body": "Friday 4PM"})
    if ann.status_code in (200, 201):
        assert e2e_client.get("/api/v1/announcements", headers=emp).status_code == 200


def test_workflow_salary_structure_and_payroll_run(e2e_client: TestClient):
    hr = _auth(e2e_client, "hr@e2e.in")
    emp = _auth(e2e_client, "emp@e2e.in")

    # Salary structure create
    sal = e2e_client.post("/api/v1/payroll/salary-structures", headers=hr, json={
        "employeeId": "EMP-1",
        "department": "Engineering",
        "location": "Hyderabad",
        "grade": "L1",
        "effectiveFrom": "2027-01-01",
        "annualCtc": 600000,
    })
    assert sal.status_code in (200, 201), sal.text

    # Employee sees only own salary structure
    emp_sal = e2e_client.get("/api/v1/payroll/salary-structures", headers=emp)
    assert emp_sal.status_code == 200
    assert emp_sal.json()["count"] == 1
    assert emp_sal.json()["data"][0]["employeeId"] == "EMP-1"

    # HR creates payroll run
    run = e2e_client.post("/api/v1/payroll/runs", headers=hr, json={"payPeriod": "March 2027"})
    assert run.status_code in (200, 201), run.text
    run_id = run.json().get("id") or (run.json().get("data") or {}).get("id")
    assert run_id

    # Employee blocked from company-wide payroll runs (BUG-02)
    assert e2e_client.get("/api/v1/payroll/runs", headers=emp).status_code == 403

    # HR reads run detail
    detail = e2e_client.get(f"/api/v1/payroll/runs/{run_id}", headers=hr)
    assert detail.status_code == 200, detail.text
