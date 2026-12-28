"""Records saved in one dashboard must read correctly in every other dashboard."""

from __future__ import annotations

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
def hrms():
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
        s.add_all(
            [
                TenantRecord(id="TEN-P1", name="Payroll Tenant 1", domain="p1.in", status="Active"),
                TenantRecord(id="TEN-P2", name="Payroll Tenant 2", domain="p2.in", status="Active"),
                Organization(id="ORG-P1", tenant_id="TEN-P1", name="Payroll Org 1", tagline="P1 Tech Pvt Ltd", domain="p1.in", status="ACTIVE"),
                Organization(id="ORG-P2", tenant_id="TEN-P2", name="Payroll Org 2", tagline="P2 Tech Pvt Ltd", domain="p2.in", status="ACTIVE"),
                Department(id="DEPT-P1", tenant_id="TEN-P1", name="Engineering", code="ENG", manager_id="MGR-P1", status="Active"),
            ]
        )
        emps = [
            Employee(id="ADM-P1", name="Admin One", work_email="adm@p1.in", department="Admin", designation="Admin", role="ADMIN", organization_id="ORG-P1", is_active=1),
            Employee(id="HR-P1", name="HR One", work_email="hr@p1.in", department="HR", designation="HR Manager", role="HR", organization_id="ORG-P1", is_active=1),
            Employee(id="IT-P1", name="IT One", work_email="it@p1.in", department="IT", designation="IT Admin", role="IT_ADMIN", organization_id="ORG-P1", is_active=1),
            Employee(id="MGR-P1", name="Mgr One", work_email="mgr@p1.in", department="Engineering", designation="Manager", role="MANAGER", organization_id="ORG-P1", is_active=1),
            Employee(id="EMP-P1", name="Emp One", work_email="emp1@p1.in", department="Engineering", designation="Engineer", role="EMPLOYEE", organization_id="ORG-P1", is_active=1),
            Employee(id="TL-P1", name="Lead One", work_email="tl@p1.in", department="Engineering", designation="Team Lead", role="TEAM_LEAD", organization_id="ORG-P1", is_active=1),
            Employee(id="FIN-P1", name="Fin One", work_email="fin@p1.in", department="Finance", designation="Accountant", role="EMPLOYEE", organization_id="ORG-P1", is_active=1),
            Employee(id="EMP-P2", name="Emp Two", work_email="emp2@p1.in", department="Engineering", designation="Engineer", role="EMPLOYEE", organization_id="ORG-P1", is_active=1),
            Employee(id="HR-B1", name="HR Other", work_email="hr@p2.in", department="HR", designation="HR Manager", role="HR", organization_id="ORG-P2", is_active=1),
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
    return {"Authorization": "Bearer " + res.json()["accessToken"]}


def _roles(client: TestClient) -> dict[str, dict[str, str]]:
    names = {"adm": "adm", "hr": "hr", "it": "it", "mgr": "mgr", "tl": "tl", "emp": "emp1", "emp2": "emp2", "fin": "fin"}
    return {key: _login(client, f"{name}@p1.in") for key, name in names.items()}


def _assign_lead(client: TestClient, headers: dict[str, str]) -> None:
    res = client.patch("/api/v1/employees/EMP-P1", headers=headers, json={"profile": {"teamLeadId": "TL-P1"}})
    assert res.status_code == 200, res.text


def test_team_access_follows_reporting_lines(hrms: TestClient):
    h = _roles(hrms)
    task = {"title": "Report", "assigneeId": "FIN-P1"}
    assert hrms.post("/api/v1/tasks", headers=h["mgr"], json=task).status_code == 403
    hrms.patch("/api/v1/employees/FIN-P1", headers=h["hr"], json={"profile": {"mgr": "Mgr One"}})
    assert hrms.post("/api/v1/tasks", headers=h["mgr"], json=task).status_code == 201

    # A manager and a team lead can both work with the same person.
    _assign_lead(hrms, h["adm"])
    for lead in ("mgr", "tl"):
        assert hrms.post("/api/v1/tasks", headers=h[lead], json={"title": "T", "assigneeId": "EMP-P1"}).status_code == 201
    assert hrms.post("/api/v1/tasks", headers=h["tl"], json={"title": "T", "assigneeId": "EMP-P2"}).status_code == 403

    # Staff cannot change who they report to.
    hrms.put("/api/v1/auth/profile", headers=h["fin"], json={"profile": {"managerId": "TL-P1", "mgr": "Lead One"}})
    assert hrms.post("/api/v1/tasks", headers=h["tl"], json=task).status_code == 403


def test_team_lead_sees_team_leave_but_not_salary(hrms: TestClient):
    h = _roles(hrms)
    _assign_lead(hrms, h["adm"])
    for who, name in (("emp", "Casual Leave"), ("emp2", "Casual Leave")):
        body = {"leaveType": name, "startDate": "2027-02-01", "endDate": "2027-02-01", "reason": "Personal"}
        assert hrms.post("/api/v1/leaves", headers=h[who], json=body).status_code == 201
    seen = {row["employeeId"] for row in hrms.get("/api/v1/leaves", headers=h["tl"]).json()["data"]}
    assert seen == {"EMP-P1"}
    hrms.patch("/api/v1/employees/EMP-P1", headers=h["hr"], json={"profile": {"bank": {"accountNumber": "123456789"}, "pan": "ABCDE1234F"}})
    for who, visible in (("tl", False), ("mgr", False), ("emp2", False), ("hr", True), ("emp", True)):
        rows = hrms.get("/api/v1/employees", headers=h[who]).json()["data"]
        profile = next(row for row in rows if row["id"] == "EMP-P1")["profile"]
        assert ("bank" in profile and "pan" in profile) is visible, who


def test_profile_names_used_by_each_dashboard_all_resolve(hrms: TestClient):
    h = _roles(hrms)
    saved = {
        "mgr": "Mgr One",
        "currentAddress": {"street": "1 Main Road", "city": "Hyderabad"},
        "emergencyContact": {"name": "Asha", "relationship": "Parent", "mobile": "9000000000"},
        "bank": {"bankName": "Test Bank", "accountNumber": "111222333", "ifsc": "TEST0000001"},
        "dob": "1995-01-02",
    }
    assert hrms.patch("/api/v1/employees/EMP-P1", headers=h["hr"], json={"profile": saved}).status_code == 200
    profile = hrms.get("/api/v1/auth/me", headers=h["emp"]).json()["user"]["profile"]
    assert profile["reportingManager"] == "Mgr One"
    assert profile["emergencyContacts"][0]["relation"] == "Parent" and profile["emergencyContacts"][0]["phone"] == "9000000000"
    assert profile["bankDetails"]["accountNumber"] == profile["bankAccount"] == "111222333"
    assert profile["dateOfBirth"] == "1995-01-02"

    # Admin changes the manager under another name, and a photo saved by the employee shows everywhere.
    hrms.patch("/api/v1/employees/EMP-P1", headers=h["adm"], json={"profile": {"reportingManager": "Lead One", "photoUrl": "data:x"}})
    profile = hrms.get("/api/v1/employees/EMP-P1", headers=h["hr"]).json()["data"]["profile"]
    assert profile["mgr"] == "Lead One" and profile["avatarUrl"] == "data:x"


def test_task_words_checklist_and_comments_match(hrms: TestClient):
    h = _roles(hrms)
    body = {"title": "T", "assigneeId": "EMP-P1", "status": "To Do", "checklist": [{"title": "First"}]}
    task_id = hrms.post("/api/v1/tasks", headers=h["mgr"], json=body).json()["id"]
    task = hrms.get("/api/v1/tasks", headers=h["emp"]).json()["data"][0]
    assert task["status"] == "To do" and task["checklist"][0]["text"] == "First"
    hrms.patch(f"/api/v1/tasks/{task_id}", headers=h["emp"], json={"comments": [{"user": "Emp One", "text": "Hi"}]})
    done = hrms.patch(f"/api/v1/tasks/{task_id}", headers=h["hr"], json={"status": "Completed"}).json()["data"]
    assert (done["status"], done["progress"], done["comments"][0]["author"]) == ("Done", 100, "Emp One")
    # A deadline extension request reaches the manager.
    ask = {"meta": {"extensionRequested": {"newDate": "2027-03-01", "reason": "More data"}}}
    assert hrms.patch(f"/api/v1/tasks/{task_id}", headers=h["emp"], json=ask).status_code == 200
    seen = hrms.get("/api/v1/tasks", headers=h["mgr"]).json()["data"][0]["meta"]
    assert seen["extensionRequested"]["newDate"] == "2027-03-01"


def test_project_update_keeps_what_was_not_sent(hrms: TestClient):
    h = _roles(hrms)
    body = {"name": "P", "members": [{"id": "EMP-P1"}], "milestones": [{"name": "M"}], "meta": {"budget": 5}, "progress": 40}
    project_id = hrms.post("/api/v1/projects", headers=h["mgr"], json=body).json()["id"]
    res = hrms.patch(f"/api/v1/projects/{project_id}", headers=h["mgr"], json={"name": "P", "blockers": [{"id": "B"}], "leadId": "EMP-P2"})
    data = res.json()["data"]
    assert data["teamMembers"] == [{"id": "EMP-P1"}] and data["milestones"] and data["meta"] == {"budget": 5}
    assert data["progress"] == 40 and data["leadId"] == "EMP-P2"


def test_performance_scale_feedback_and_self_review(hrms: TestClient):
    h = _roles(hrms)
    for text in ("first", "second"):
        res = hrms.post("/api/v1/performance", headers=h["emp"], json={"cycle": "Q3 FY27", "selfReview": {"text": text}})
        assert res.status_code == 201, res.text
    assert hrms.post("/api/v1/performance", headers=h["emp"], json={"cycle": "Q3 FY27", "overallScore": 5}).status_code == 403

    scored = {"employeeId": "EMP-P1", "cycle": "Q3 FY27", "overallScore": 4.5, "status": "Reviewed", "feedback": [{"comment": "From admin"}]}
    review = hrms.post("/api/v1/performance", headers=h["adm"], json=scored).json()["data"]
    assert (review["overallScore"], review["starRating"], review["status"]) == (90, 4.5, "Completed")
    added = {"employeeId": "EMP-P1", "cycle": "Q3 FY27", "addFeedback": {"message": "From manager"}}
    assert hrms.post("/api/v1/performance", headers=h["mgr"], json=added).status_code == 201
    mine = hrms.get("/api/v1/performance", headers=h["emp"]).json()["data"][0]
    assert {f["content"] for f in mine["feedback"]} == {"From admin", "From manager"}
    assert mine["overallScore"] == 90 and mine["selfReview"] == {"text": "second"}


def test_admin_and_hr_share_one_pay_run(hrms: TestClient):
    h = _roles(hrms)
    run = hrms.post("/api/v1/payroll/runs", headers=h["adm"], json={"payPeriod": "2026-11-01", "status": "draft"})
    assert run.status_code == 201 and run.json()["data"]["payPeriod"] == "November 2026"
    assert hrms.post("/api/v1/payroll/runs", headers=h["hr"], json={"payPeriod": "November 2026"}).status_code == 409
    body = {"employeeId": "EMP-P1", "effectiveFrom": "2026-01-01", "annualCtc": 600000}
    assert hrms.post("/api/v1/payroll/salary-structures", headers=h["hr"], json=body).status_code == 201
    calc = hrms.post("/api/v1/payroll/runs/calculate", headers=h["hr"], json={"payPeriod": "November 2026"}).json()
    assert calc["id"] == run.json()["id"]
    runs = hrms.get("/api/v1/payroll/runs", headers=h["adm"]).json()["data"]
    assert [(r["payPeriod"], r["status"]) for r in runs] == [("November 2026", "Calculated")]


def test_leave_types_use_their_own_balance(hrms: TestClient):
    h = _roles(hrms)
    leaves = (("Unpaid Leave", "2027-02-01", "2027-03-20"), ("Maternity Leave", "2027-04-01", "2027-06-30"), ("Comp-off", "2027-07-01", "2027-07-01"))
    for name, start, end in leaves:
        body = {"leaveType": name, "startDate": start, "endDate": end, "reason": "Test"}
        assert hrms.post("/api/v1/leaves", headers=h["emp"], json=body).status_code == 201, name
    data = hrms.get("/api/v1/leaves/balances", headers=h["emp"]).json()["data"]
    assert data["casual"]["used"] == 0 and data["compoff"]["available"] == 1 and data["unpaid"]["available"] is None

    policies = [{"name": "Earned Leave", "annual": 20, "status": "Active", "version": 2}]
    assert hrms.put("/api/state/hrms-leave-policies", headers=h["adm"], json={"value": policies}).status_code == 200
    assert hrms.get("/api/v1/leaves/balances", headers=h["emp"]).json()["data"]["earned"]["total"] == 20
    row = hrms.post("/api/v1/leaves", headers=h["emp"], json={"leaveType": "Privilege", "startDate": "2027-08-02", "endDate": "2027-08-02", "reason": "Trip"})
    assert row.json()["data"]["leaveType"] == "Earned Leave"


def test_ticket_and_asset_words_match(hrms: TestClient):
    h = _roles(hrms)
    body = {"subject": "Badge", "description": "Not working", "priority": "Normal"}
    ticket_id = hrms.post("/api/v1/support/tickets", headers=h["emp"], json=body).json()["id"]
    for sent, shown in (("on hold", "Pending"), ("breached SLA", "In Progress"), ("resolved", "Resolved")):
        hrms.patch(f"/api/v1/support/tickets/{ticket_id}", headers=h["it"], json={"status": sent})
        ticket = hrms.get("/api/v1/support/tickets", headers=h["emp"]).json()["data"][0]
        assert (ticket["status"], ticket["priority"]) == (shown, "Medium")
    asset = hrms.post("/api/v1/it/assets", headers=h["it"], json={"assetTag": "A1", "name": "Laptop", "status": "available"}).json()["data"]
    assert asset["status"] == "in stock"


def test_announcements_reach_only_their_audience(hrms: TestClient):
    h = _roles(hrms)

    def post(who: str, **body: object) -> None:
        res = hrms.post("/api/v1/announcements", headers=h[who], json={"message": "m", **body})
        assert res.status_code == 201, res.text

    post("hr", title="Dept", audience="Specific Department", meta={"targetDepartments": ["Finance"]})
    post("adm", title="People", audience="employees", meta={"audience": {"type": "employees", "values": ["EMP-P1"]}})
    post("hr", title="Everyone", audience="All Employees")
    post("hr", title="Draft", status="Draft")

    def titles(path: str, who: str) -> set[str]:
        return {row["title"] for row in hrms.get(f"/api/v1/{path}", headers=h[who]).json()["data"]}

    for path in ("announcements", "notifications"):
        assert titles(path, "fin") == {"Dept", "Everyone"}, path
        assert titles(path, "emp") == {"People", "Everyone"}, path
    assert "Draft" in titles("announcements", "adm")


def test_scheduled_announcement_publishes_without_the_author(hrms: TestClient, monkeypatch: pytest.MonkeyPatch):
    from app.routers.v1 import announcements

    h = _roles(hrms)
    body = {"title": "Later", "message": "m", "status": "Scheduled", "publishAt": "2099-01-01T09:00"}
    res = hrms.post("/api/v1/announcements", headers=h["mgr"], json=body)
    assert res.status_code == 201, res.text
    assert res.json()["data"]["status"] == "Scheduled"
    assert hrms.get("/api/v1/announcements", headers=h["emp"]).json()["data"] == []

    class Later(announcements.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2099, 1, 2, tzinfo=tz)

    monkeypatch.setattr(announcements, "datetime", Later)
    notes = hrms.get("/api/v1/notifications", headers=h["emp"]).json()["data"]
    assert [n["title"] for n in notes].count("Later") == 1
    assert hrms.get("/api/v1/announcements", headers=h["emp"]).json()["data"][0]["title"] == "Later"


def test_hr_attendance_correction_is_saved_and_audited(hrms: TestClient):
    h = _roles(hrms)
    body = {"employeeId": "EMP-P1", "workDate": "2026-11-02", "checkIn": "09:15", "checkOut": "18:00", "reason": "Forgot to check in"}
    assert hrms.post("/api/v1/attendance/corrections", headers=h["mgr"], json=body).status_code == 403
    assert hrms.post("/api/v1/attendance/corrections", headers=h["hr"], json=body).status_code == 200
    row = hrms.get("/api/v1/attendance", headers=h["emp"]).json()["data"][0]
    assert (row["checkIn"], row["checkOut"], row["status"]) == ("09:15 AM", "06:00 PM", "Present")
    audit = hrms.get("/api/v1/audit-logs/organization", headers=h["adm"]).json()["data"]
    assert any(event["action"] == "ATTENDANCE_CORRECTED" for event in audit)
