"""What the company shares through /api/state, and which pages refresh after a change."""

from __future__ import annotations

from app.core.live_sync import LiveSyncBroker, infer_topics_from_path, live_sync_broker
from tests.test_cross_dashboard_fields import _assign_lead, _roles, hrms  # noqa: F401


def test_tokens_and_personal_records_never_reach_other_people(hrms):  # noqa: F811
    h = _roles(hrms)
    private = {"hrms_refresh_jwt": "admin-token", "hrms-employee-records": "[]", "technomold_teamlead_members": "[]"}
    res = hrms.post("/api/state/bulk", headers=h["adm"], json={"entries": private})
    assert res.json()["count"] == 0 and res.json()["ignored"] == sorted(private)
    assert hrms.put("/api/state/hrms_refresh_jwt", headers=h["adm"], json={"value": "x"}).status_code == 403
    assert not set(private) & set(hrms.get("/api/state", headers=h["emp"]).json()["data"])


def test_shared_settings_follow_roles(hrms):  # noqa: F811
    h = _roles(hrms)
    assert hrms.put("/api/state/nexora_offer_letters", headers=h["hr"], json={"value": "[1]"}).status_code == 200
    assert hrms.put("/api/state/hrms-attendance-settings", headers=h["adm"], json={"value": "{}"}).status_code == 200
    seen = lambda who: hrms.get("/api/state", headers=h[who]).json()["data"]  # noqa: E731
    assert "nexora_offer_letters" in seen("adm") and "nexora_offer_letters" not in seen("emp")
    assert "hrms-attendance-settings" in seen("emp")
    for who in ("emp", "tl", "mgr"):
        assert hrms.put("/api/state/hrms-attendance-settings", headers=h[who], json={"value": "{}"}).status_code == 403

    # Preferences are kept once per person.
    hrms.put("/api/state/hrms_employee_settings", headers=h["emp"], json={"value": "mine"})
    assert seen("emp")["hrms_employee_settings"] == "mine" and "hrms_employee_settings" not in seen("emp2")


def test_saving_the_same_settings_does_not_refresh_everyone(hrms):  # noqa: F811
    h = _roles(hrms)
    entry = {"entries": {"hrms-hr-configuration": "{}"}}
    before = live_sync_broker.snapshot()["revision"]
    hrms.post("/api/state/bulk", headers=h["adm"], json=entry)
    after = live_sync_broker.snapshot()["revision"]
    hrms.post("/api/state/bulk", headers=h["adm"], json=entry)
    assert after == before + 1 and live_sync_broker.snapshot()["revision"] == after


def test_a_change_refreshes_only_the_pages_it_affects():
    assert infer_topics_from_path("/api/v1/tasks/T1") == ["notifications", "tasks"]
    assert "payroll" in infer_topics_from_path("/api/v1/leaves/L1/approve")
    assert infer_topics_from_path("/api/v1/something-new") == ["all"]
    broker = LiveSyncBroker()
    broker.bump(["tasks"])
    payload = broker.bump(["leaves"])
    assert payload["topics"]["tasks"] < payload["topics"]["leaves"] == payload["revision"]
    assert payload["server"] == broker.snapshot()["server"]


def test_team_balances_cover_only_the_callers_team(hrms):  # noqa: F811
    h = _roles(hrms)
    _assign_lead(hrms, h["adm"])
    rows = {r["employeeId"]: r for r in hrms.get("/api/v1/leaves/balances/team", headers=h["tl"]).json()["data"]}
    assert set(rows) == {"TL-P1", "EMP-P1"} and rows["EMP-P1"]["casual"]["total"] == 12
    assert [r["employeeId"] for r in hrms.get("/api/v1/leaves/balances/team", headers=h["emp"]).json()["data"]] == ["EMP-P1"]


def test_leave_policy_in_force_is_readable_by_everyone(hrms):  # noqa: F811
    h = _roles(hrms)
    rows = {r["type"]: r["annual"] for r in hrms.get("/api/v1/leaves/policy", headers=h["emp"]).json()["data"]}
    assert rows["casual"] == 12 and rows["unpaid"] is None


def test_reactivated_person_can_sign_in_again(hrms):  # noqa: F811
    h = _roles(hrms)
    for active, expected in ((False, False), (True, True)):
        assert hrms.patch("/api/v1/employees/EMP-P2", headers=h["hr"], json={"isActive": active}).status_code == 200
        res = hrms.post("/api/v1/auth/login", json={"identifier": "emp2@p1.in", "password": "Pass@123"})
        assert (res.status_code == 200) is expected


def test_peer_feedback_lands_on_the_colleague(hrms):  # noqa: F811
    h = _roles(hrms)
    body = {"employeeId": "EMP-P2", "cycle": "Q3 FY27", "content": "Great help"}
    assert hrms.post("/api/v1/performance/peer-feedback", headers=h["emp"], json=body).status_code == 201
    assert not hrms.get("/api/v1/performance", headers=h["emp"]).json()["data"]
    assert hrms.get("/api/v1/performance", headers=h["emp2"]).json()["data"][0]["feedback"][0]["content"] == "Great help"
    assert hrms.post("/api/v1/performance/peer-feedback", headers=h["emp"], json={**body, "employeeId": "EMP-P1"}).status_code == 400


def test_company_requests_a_plan_only_for_itself(hrms):  # noqa: F811
    h = _roles(hrms)
    body = {"company": "P1", "contactPerson": "A", "email": "a@p1.in", "phone": "1", "address": "x", "employees": 5,
            "plan": "Starter", "billing": "Annual", "amount": 100, "licenseTenantId": "TEN-P2"}
    res = hrms.post("/api/v1/platform/subscription-requests", headers=h["adm"], json=body)
    assert res.status_code == 201, res.text
    assert res.json()["data"]["licenseTenantId"] == "TEN-P1"
    assert hrms.get("/api/v1/platform/subscription-requests", headers=h["adm"]).status_code == 403
