"""Integration & RBAC tests for Department-Wise Payroll Summary & Manager Approval Requests.

Verifies zero schema changes, strict tenant isolation, zero individual employee salary leakage
to Managers, HR Submit -> Manager Pending -> Approve/Reject -> Admin Final Approve,
and Monthly Payroll History aggregation.
"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base, get_db
from app.core.security import hash_pbkdf2_password
from app.main import create_app
from app.models.core import Department, Employee, Organization, TenantRecord, UserAccount


@pytest.fixture()
def dept_client():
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
            TenantRecord(id="TEN-D1", name="Dept Tenant 1", domain="d1.in", status="Active"),
            TenantRecord(id="TEN-D2", name="Dept Tenant 2", domain="d2.in", status="Active"),
            Organization(id="ORG-D1", tenant_id="TEN-D1", name="Org D1", tagline="D1", domain="d1.in", status="ACTIVE"),
            Organization(id="ORG-D2", tenant_id="TEN-D2", name="Org D2", tagline="D2", domain="d2.in", status="ACTIVE"),
            Department(id="DEPT-ENG", tenant_id="TEN-D1", name="Engineering", code="ENG", manager_id="MGR-D1", status="Active"),
            Department(id="DEPT-HR", tenant_id="TEN-D1", name="HR", code="HR", status="Active"),
        ])
        emps = [
            Employee(id="ADM-D1", name="Admin D1", work_email="adm@d1.in", department="Admin", designation="Admin", role="ADMIN", organization_id="ORG-D1", is_active=1),
            Employee(id="HR-D1", name="HR D1", work_email="hr@d1.in", department="HR", designation="HR Manager", role="HR", organization_id="ORG-D1", is_active=1),
            Employee(id="MGR-D1", name="Manager D1", work_email="mgr@d1.in", department="Engineering", designation="Manager", role="MANAGER", organization_id="ORG-D1", is_active=1),
            Employee(id="IT-D1", name="IT D1", work_email="it@d1.in", department="IT", designation="IT Admin", role="IT_ADMIN", organization_id="ORG-D1", is_active=1),
            Employee(id="EMP-D1", name="Secret Alice", work_email="alice@d1.in", department="Engineering", designation="Engineer", role="EMPLOYEE", organization_id="ORG-D1", is_active=1),
            Employee(id="EMP-D2", name="Secret Bob", work_email="bob@d1.in", department="Engineering", designation="Engineer", role="EMPLOYEE", organization_id="ORG-D1", is_active=1),
            Employee(id="EMP-D3", name="Secret Carol", work_email="carol@d1.in", department="HR", designation="HR Exec", role="EMPLOYEE", organization_id="ORG-D1", is_active=1),
            Employee(id="MGR-D2", name="Manager T2", work_email="mgr@d2.in", department="Engineering", designation="Manager", role="MANAGER", organization_id="ORG-D2", is_active=1),
        ]
        s.add_all(emps)
        for e in emps:
            s.add(UserAccount(id=f"usr-{e.id}", employee_id=e.id, email=e.work_email, password_hash=pw, role=e.role, is_locked=0))
        s.commit()

    app = create_app()

    def override_get_db():
        with TestingSession() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()


def _login(client: TestClient, email: str) -> dict[str, str]:
    res = client.post("/api/v1/auth/login", json={"identifier": email, "password": "Pass@123"})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['accessToken']}"}


def test_manager_department_payroll_isolation_and_workflow(dept_client: TestClient):
    c = dept_client
    adm = _login(c, "adm@d1.in")
    hr = _login(c, "hr@d1.in")
    mgr = _login(c, "mgr@d1.in")
    it = _login(c, "it@d1.in")
    emp = _login(c, "alice@d1.in")
    mgr_t2 = _login(c, "mgr@d2.in")

    # 1. HR sets salary structures for Engineering (2 emps) and HR (1 emp)
    for eid, ctc in [("EMP-D1", 1200000), ("EMP-D2", 900000), ("EMP-D3", 600000)]:
        r = c.post("/api/v1/payroll/salary-structures", headers=hr, json={"employeeId": eid, "annualCtc": ctc, "effectiveFrom": "2026-01-01"})
        assert r.status_code == 201, r.text

    # 2. HR calculates December 2026 (NOT yet submitted)
    calc = c.post(
        "/api/v1/payroll/runs/calculate",
        headers=hr,
        json={"payPeriod": "December 2026", "policyOverrides": {"requireAttendanceForConfirmation": False}},
    )
    assert calc.status_code == 201, calc.text
    run_id = calc.json()["id"]

    # Manager must NOT see unsubmitted Calculated run as a pending request
    pre = c.get("/api/v1/payroll/department-summary", headers=mgr)
    assert pre.status_code == 200, pre.text
    assert pre.json()["pendingRequests"] == []
    assert pre.json()["summary"]["pendingApprovals"] == 0

    # Zero individual employee leakage in Manager response!
    raw_json = json.dumps(pre.json())
    assert "Secret Alice" not in raw_json
    assert "Secret Bob" not in raw_json
    assert "Secret Carol" not in raw_json
    assert "EMP-D1" not in raw_json

    # Department aggregation accuracy
    depts = {d["department"]: d for d in pre.json()["departmentRows"]}
    assert set(depts.keys()) == {"Engineering", "HR"}
    assert round(depts["Engineering"]["grossPayroll"] + depts["HR"]["grossPayroll"], 2) == round(calc.json()["data"]["totalGross"], 2)

    # RBAC checks
    assert c.get("/api/v1/payroll/department-summary", headers=emp).status_code == 403
    assert c.get("/api/v1/payroll/department-summary", headers=it).status_code == 403
    assert c.get(f"/api/v1/payroll/runs/{run_id}", headers=mgr).status_code == 403
    assert c.get("/api/v1/payroll/employees/EMP-D1/salary-structure", headers=mgr).status_code == 403

    # 3. HR submits payroll for approval -> MUST appear in Manager Pending Requests
    sub = c.patch(f"/api/v1/payroll/runs/{run_id}/status", headers=hr, json={"status": "Pending Approval"})
    assert sub.status_code == 200, sub.text

    mgr_view = c.get("/api/v1/payroll/department-summary", headers=mgr).json()
    assert len(mgr_view["pendingRequests"]) == 1
    assert mgr_view["pendingRequests"][0]["runId"] == run_id
    assert mgr_view["pendingRequests"][0]["payPeriod"] == "December 2026"

    # Cross-tenant Manager sees nothing and cannot review
    assert c.get("/api/v1/payroll/department-summary", headers=mgr_t2).json()["pendingRequests"] == []
    assert c.post(f"/api/v1/payroll/runs/{run_id}/manager-review", headers=mgr_t2, json={"action": "approve"}).status_code == 404

    # Non-Manager cannot call manager-review
    assert c.post(f"/api/v1/payroll/runs/{run_id}/manager-review", headers=hr, json={"action": "approve"}).status_code == 403
    assert c.post(f"/api/v1/payroll/runs/{run_id}/manager-review", headers=emp, json={"action": "approve"}).status_code == 403

    # 4. Manager Reject requires comment (>= 3 chars)
    assert c.post(f"/api/v1/payroll/runs/{run_id}/manager-review", headers=mgr, json={"action": "reject", "comment": "x"}).status_code == 400
    rej = c.post(f"/api/v1/payroll/runs/{run_id}/manager-review", headers=mgr, json={"action": "reject", "comment": "Check Engineering LOP"})
    assert rej.status_code == 200, rej.text
    assert rej.json()["data"]["status"] == "Rejected"

    # HR recalculates & resubmits -> Manager Approves -> Moves to Admin final approval stage
    calc2 = c.post(
        "/api/v1/payroll/runs/calculate",
        headers=hr,
        json={"payPeriod": "December 2026", "allowRecalculate": True, "policyOverrides": {"requireAttendanceForConfirmation": False}},
    )
    assert calc2.status_code == 201
    assert c.patch(f"/api/v1/payroll/runs/{run_id}/status", headers=hr, json={"status": "Pending Approval"}).status_code == 200

    app_res = c.post(f"/api/v1/payroll/runs/{run_id}/manager-review", headers=mgr, json={"action": "approve", "comment": "Department totals verified"})
    assert app_res.status_code == 200, app_res.text
    assert app_res.json()["data"]["managerApprovalStatus"] == "Approved"
    assert app_res.json()["data"]["nextStage"] == "Admin Final Approval"

    # Admin GET /payroll/runs MUST expose this exact run with Admin Final Approval stage
    adm_runs = c.get("/api/v1/payroll/runs", headers=adm).json()["data"]
    adm_target = next(r for r in adm_runs if r["id"] == run_id)
    assert adm_target["status"] == "Pending Approval"
    assert adm_target["managerApprovalStatus"] == "Approved"
    assert adm_target["nextStage"] == "Admin Final Approval"
    assert adm_target["managerReview"]["comment"] == "Department totals verified"

    # Duplicate manager approval blocked (409)
    assert c.post(f"/api/v1/payroll/runs/{run_id}/manager-review", headers=mgr, json={"action": "approve"}).status_code == 409

    # Pending requests empty now; history shows Manager Approved
    after_mgr = c.get("/api/v1/payroll/department-summary", headers=mgr).json()
    assert after_mgr["pendingRequests"] == []
    assert after_mgr["history"][0]["status"] == "Manager Approved"
    assert after_mgr["summary"]["fyTotalGross"] == after_mgr["summary"]["totalMonthlyGross"]
    assert after_mgr["summary"]["companyRevenue"] is None

    # Admin completes final approval -> Manager history shows Approved, NOT Paid!
    assert c.patch(f"/api/v1/payroll/runs/{run_id}/status", headers=adm, json={"status": "Approved", "comment": "Final Admin approval"}).status_code == 200
    after_adm = c.get("/api/v1/payroll/department-summary", headers=mgr).json()
    assert after_adm["history"][0]["status"] == "Approved"
    assert after_adm["history"][0]["paymentStatus"] == "Pending Payment"
    assert after_adm["history"][0]["paidAmount"] == 0.0
    assert after_adm["history"][0]["remainingAmount"] == after_adm["history"][0]["totalNet"]
    assert after_adm["summary"]["approvedRuns"] == 1

    # Department-wise Salary Structure summaries (read-only, no employee leakage)
    ss_summary = {s["department"]: s for s in after_adm["departmentSalaryStructures"]}
    assert ss_summary["Engineering"]["activeStructureCount"] == 2
    assert ss_summary["HR"]["activeStructureCount"] == 1
    assert ss_summary["Engineering"]["totalMonthlyBasic"] > 0

    # Department drill-down returns ONLY employees in that department & enforces RBAC
    eng_det = c.get(f"/api/v1/payroll/department-summary/details?runId={run_id}&department=Engineering", headers=mgr)
    assert eng_det.status_code == 200, eng_det.text
    eng_data = eng_det.json()["data"]
    assert len(eng_data["employees"]) == 2
    assert {e["employeeId"] for e in eng_data["employees"]} == {"EMP-D1", "EMP-D2"}
    assert round(sum(e["netSalary"] for e in eng_data["employees"]), 2) == round(eng_data["totals"]["netPayroll"], 2)
    assert c.get(f"/api/v1/payroll/department-summary/details?runId={run_id}&department=Engineering", headers=emp).status_code == 403
    assert c.get(f"/api/v1/payroll/department-summary/details?runId={run_id}&department=Engineering", headers=it).status_code == 403
    assert c.get(f"/api/v1/payroll/department-summary/details?runId={run_id}&department=Engineering", headers=mgr_t2).status_code == 404

    # Lock -> Mark Paid -> paidAmount matches netPayroll and paymentStatus == 'Paid'
    assert c.patch(f"/api/v1/payroll/runs/{run_id}/status", headers=adm, json={"status": "Locked"}).status_code == 200
    assert c.patch(
        f"/api/v1/payroll/runs/{run_id}/status",
        headers=adm,
        json={"status": "Paid", "paymentReference": "UTR-TEST-20261231"},
    ).status_code == 200
    after_paid = c.get("/api/v1/payroll/department-summary", headers=mgr).json()
    assert after_paid["history"][0]["paymentStatus"] == "Paid"
    assert after_paid["history"][0]["paidAmount"] == after_paid["history"][0]["totalNet"]
    assert after_paid["history"][0]["remainingAmount"] == 0.0


def test_manager_team_salary_structures_strict_scope_and_rbac(dept_client: TestClient):
    c = dept_client
    adm = _login(c, "adm@d1.in")
    hr = _login(c, "hr@d1.in")
    mgr = _login(c, "mgr@d1.in")
    it = _login(c, "it@d1.in")
    emp = _login(c, "alice@d1.in")
    mgr_t2 = _login(c, "mgr@d2.in")

    # HR sets salary structures for Engineering (EMP-D1, EMP-D2) and HR (EMP-D3)
    for eid, ctc in [("EMP-D1", 1200000), ("EMP-D2", 900000), ("EMP-D3", 600000)]:
        r = c.post(
            "/api/v1/payroll/salary-structures",
            headers=hr,
            json={"employeeId": eid, "annualCtc": ctc, "effectiveFrom": "2026-01-01"},
        )
        assert r.status_code == 201, r.text

    # MGR-D1 (manages DEPT-ENG) sees ONLY EMP-D1 and EMP-D2 — never EMP-D3 (HR)
    res = c.get("/api/v1/payroll/manager/team-salary-structures", headers=mgr)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["hierarchyMissing"] is False
    ids = {row["employeeId"] for row in body["data"]}
    assert ids == {"EMP-D1", "EMP-D2"}
    assert "EMP-D3" not in ids
    assert "Secret Carol" not in json.dumps(body)
    for row in body["data"]:
        assert {"employeeName", "employeeId", "department", "designation", "monthlyBasic", "monthlyGross", "deductions", "monthlyNet", "status"} <= set(row.keys())

    # MGR-D2 (Tenant 2, no managed dept/direct reports) gets empty list + hierarchyMissing=True — NEVER falls back to all employees
    res_t2 = c.get("/api/v1/payroll/manager/team-salary-structures", headers=mgr_t2)
    assert res_t2.status_code == 200, res_t2.text
    assert res_t2.json()["data"] == []
    assert res_t2.json()["hierarchyMissing"] is True

    # Non-MANAGER roles strictly blocked (403)
    assert c.get("/api/v1/payroll/manager/team-salary-structures", headers=hr).status_code == 403
    assert c.get("/api/v1/payroll/manager/team-salary-structures", headers=adm).status_code == 403
    assert c.get("/api/v1/payroll/manager/team-salary-structures", headers=emp).status_code == 403
    assert c.get("/api/v1/payroll/manager/team-salary-structures", headers=it).status_code == 403


def test_manager_team_salary_structures_diagnostic_when_no_active_structures(dept_client: TestClient):
    c = dept_client
    mgr = _login(c, "mgr@d1.in")

    # MGR-D1 manages DEPT-ENG with 2 active employees (EMP-D1, EMP-D2), neither has a salary structure yet
    res = c.get("/api/v1/payroll/manager/team-salary-structures", headers=mgr)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["count"] == 0
    assert body["teamEmployeeCount"] == 2
    assert body["hierarchyMissing"] is False
    assert "2 reporting employees" in body["message"]
    assert "Engineering" in body["message"]
    assert "active salary structure" in body["message"]


def test_payroll_run_includes_only_confirmed_active_salary_structures(dept_client: TestClient):
    c = dept_client
    hr = _login(c, "hr@d1.in")

    # Create 3 confirmed (Active) structures
    s1 = c.post("/api/v1/payroll/salary-structures", headers=hr, json={"employeeId": "EMP-D1", "annualCtc": 1200000, "effectiveFrom": "2026-01-01", "status": "Active"})
    s2 = c.post("/api/v1/payroll/salary-structures", headers=hr, json={"employeeId": "EMP-D2", "annualCtc": 900000, "effectiveFrom": "2026-01-01", "status": "Active"})
    # Future-effective structure (should NOT be included in December 2026)
    s3 = c.post("/api/v1/payroll/salary-structures", headers=hr, json={"employeeId": "EMP-D3", "annualCtc": 600000, "effectiveFrom": "2027-01-01", "status": "Active"})
    assert s1.status_code == 201 and s2.status_code == 201 and s3.status_code == 201

    # Unconfirmed Draft structure for MGR-D1 (should NOT be included in Payroll Run)
    s_draft = c.post("/api/v1/payroll/salary-structures", headers=hr, json={"employeeId": "MGR-D1", "annualCtc": 1500000, "effectiveFrom": "2026-01-01", "status": "Draft"})
    assert s_draft.status_code == 201

    # Calculate December 2026 -> ONLY EMP-D1 and EMP-D2 (2 confirmed, effective in Dec 2026)
    calc = c.post(
        "/api/v1/payroll/runs/calculate",
        headers=hr,
        json={"payPeriod": "December 2026", "policyOverrides": {"requireAttendanceForConfirmation": False}},
    )
    assert calc.status_code == 201, calc.text
    items = calc.json()["data"]["items"]
    assert calc.json()["data"]["employeeCount"] == 2
    assert {it["employeeId"] for it in items} == {"EMP-D1", "EMP-D2"}

    # Duplicate payroll run for December 2026 must be blocked (409)
    dup = c.post(
        "/api/v1/payroll/runs/calculate",
        headers=hr,
        json={"payPeriod": "December 2026", "allowRecalculate": False},
    )
    assert dup.status_code == 409

    # Confirm MGR-D1 structure (Draft -> Active) and recalculate -> now EXACTLY 3
    conf = c.patch(f"/api/v1/payroll/salary-structures/{s_draft.json()['id']}/status", headers=hr, json={"status": "Active"})
    assert conf.status_code == 200
    calc2 = c.post(
        "/api/v1/payroll/runs/calculate",
        headers=hr,
        json={"payPeriod": "December 2026", "allowRecalculate": True, "policyOverrides": {"requireAttendanceForConfirmation": False}},
    )
    assert calc2.status_code == 201
    assert calc2.json()["data"]["employeeCount"] == 3
    assert {it["employeeId"] for it in calc2.json()["data"]["items"]} == {"EMP-D1", "EMP-D2", "MGR-D1"}

    # Calculate January 2027 -> includes EMP-D3 as well (4 confirmed & effective in Jan 2027)
    calc_2027 = c.post(
        "/api/v1/payroll/runs/calculate",
        headers=hr,
        json={"payPeriod": "January 2027", "policyOverrides": {"requireAttendanceForConfirmation": False}},
    )
    assert calc_2027.status_code == 201
    assert calc_2027.json()["data"]["employeeCount"] == 4
    assert {it["employeeId"] for it in calc_2027.json()["data"]["items"]} == {"EMP-D1", "EMP-D2", "EMP-D3", "MGR-D1"}


def test_salary_structure_overlap_blocked_and_non_overlapping_revision_allowed(dept_client: TestClient):
    c = dept_client
    hr = _login(c, "hr@d1.in")

    # 1. Create open-ended Active structure effective 2026-11-01
    base = c.post(
        "/api/v1/payroll/salary-structures",
        headers=hr,
        json={"employeeId": "EMP-D1", "annualCtc": 1200000, "effectiveFrom": "2026-11-01", "status": "Active"},
    )
    assert base.status_code == 201, base.text
    base_id = base.json()["id"]

    # 2. Overlapping Active structure MUST be blocked (409)
    overlap = c.post(
        "/api/v1/payroll/salary-structures",
        headers=hr,
        json={"employeeId": "EMP-D1", "annualCtc": 1400000, "effectiveFrom": "2026-12-01", "status": "Active"},
    )
    assert overlap.status_code == 409
    assert "Overlapping active salary structure" in overlap.text

    # 3. Close previous structure effective_to = 2026-12-31, then create future revision 2027-01-01 -> allowed!
    close = c.patch(
        f"/api/v1/payroll/salary-structures/{base_id}/status",
        headers=hr,
        json={"status": "Active", "effectiveTo": "2026-12-31"},
    )
    assert close.status_code == 200, close.text
    rev = c.post(
        "/api/v1/payroll/salary-structures",
        headers=hr,
        json={"employeeId": "EMP-D1", "annualCtc": 1400000, "effectiveFrom": "2027-01-01", "status": "Active"},
    )
    assert rev.status_code == 201, rev.text

    # 4. December 2026 uses base structure (12L); January 2027 uses revised structure (14L)
    dec = c.post(
        "/api/v1/payroll/runs/calculate",
        headers=hr,
        json={"payPeriod": "December 2026", "policyOverrides": {"requireAttendanceForConfirmation": False}},
    )
    jan = c.post(
        "/api/v1/payroll/runs/calculate",
        headers=hr,
        json={"payPeriod": "January 2027", "policyOverrides": {"requireAttendanceForConfirmation": False}},
    )
    assert dec.status_code == 201 and jan.status_code == 201
    assert dec.json()["data"]["items"][0]["salaryStructureId"] == base_id
    assert jan.json()["data"]["items"][0]["salaryStructureId"] == rev.json()["id"]


def test_hr_deposit_idempotency_payment_confirmation_and_dept_summaries(dept_client: TestClient):
    c = dept_client
    adm = _login(c, "adm@d1.in")
    hr = _login(c, "hr@d1.in")
    mgr = _login(c, "mgr@d1.in")

    # Setup 2 Engineering + 1 HR confirmed structures
    for eid, ctc in [("EMP-D1", 1200000), ("EMP-D2", 900000), ("EMP-D3", 600000)]:
        assert c.post("/api/v1/payroll/salary-structures", headers=hr, json={"employeeId": eid, "annualCtc": ctc, "effectiveFrom": "2026-01-01"}).status_code == 201

    calc = c.post(
        "/api/v1/payroll/runs/calculate",
        headers=hr,
        json={"payPeriod": "December 2026", "policyOverrides": {"requireAttendanceForConfirmation": False}},
    )
    assert calc.status_code == 201
    run_id = calc.json()["id"]

    # Deposit MUST be blocked before Admin Final Approval
    assert c.post(f"/api/v1/payroll/runs/{run_id}/deposit", headers=hr).status_code == 409

    # HR Submit -> Manager Approve -> Admin Approve
    assert c.patch(f"/api/v1/payroll/runs/{run_id}/status", headers=hr, json={"status": "Pending Approval"}).status_code == 200
    assert c.post(f"/api/v1/payroll/runs/{run_id}/manager-review", headers=mgr, json={"action": "approve", "comment": "OK"}).status_code == 200
    assert c.patch(f"/api/v1/payroll/runs/{run_id}/status", headers=adm, json={"status": "Approved", "comment": "Final ok"}).status_code == 200

    # Verify departmentSummaries in GET /payroll/runs match run totals exactly
    runs = c.get("/api/v1/payroll/runs", headers=hr).json()["data"]
    run_row = next(r for r in runs if r["id"] == run_id)
    assert run_row["status"] == "Approved"
    assert run_row["paymentStatus"] == "Eligible for Deposit"
    assert round(sum(d["grossSalary"] for d in run_row["departmentSummaries"]), 2) == round(run_row["totalGross"], 2)
    assert round(sum(d["netSalary"] for d in run_row["departmentSummaries"]), 2) == round(run_row["totalNet"], 2)

    # Confirm payment MUST be blocked before Deposit initiation
    assert c.post(f"/api/v1/payroll/runs/{run_id}/confirm-payment", headers=hr, json={"paymentReference": "UTR123456"}).status_code == 409

    # HR initiates Deposit -> Processing (NOT Paid!)
    dep = c.post(f"/api/v1/payroll/runs/{run_id}/deposit", headers=hr)
    assert dep.status_code == 200, dep.text
    assert dep.json()["data"]["status"] == "Processing"
    assert dep.json()["data"]["paymentStatus"] == "Processing"

    # Duplicate Deposit MUST be blocked (409)
    assert c.post(f"/api/v1/payroll/runs/{run_id}/deposit", headers=hr).status_code == 409

    # Confirm Payment with verified transaction reference -> Paid
    paid = c.post(f"/api/v1/payroll/runs/{run_id}/confirm-payment", headers=hr, json={"paymentReference": "UTR-99887766", "paymentMethod": "NEFT"})
    assert paid.status_code == 200, paid.text
    assert paid.json()["data"]["status"] == "Paid"
    assert paid.json()["data"]["paymentStatus"] == "Paid"
    assert paid.json()["data"]["paidAt"] is not None

    # Duplicate Deposit/Confirm Payment after Paid MUST be blocked (409)
    assert c.post(f"/api/v1/payroll/runs/{run_id}/deposit", headers=hr).status_code == 409
    assert c.post(f"/api/v1/payroll/runs/{run_id}/confirm-payment", headers=hr, json={"paymentReference": "UTR-DUPE"}).status_code == 409
