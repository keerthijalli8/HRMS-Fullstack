"""The roster is worked out on the server, so every dashboard shows the same shift."""

from datetime import date, timedelta

from tests.test_cross_dashboard_fields import _login, hrms  # noqa: F401


def _next_monday() -> date:
    today = date.today()
    return today + timedelta(days=7 - today.weekday())


def _day(client, headers, employee, day):
    res = client.get(f"/api/v1/shifts/roster?start={day}&end={day}&employeeId={employee}", headers=headers)
    assert res.status_code == 200, res.text
    return res.json()["data"][0]["days"][day]


def test_published_roster_reaches_the_employee(hrms):
    client, login = hrms, lambda email: _login(hrms, email)
    hr, emp = login("hr@p1.in"), login("emp1@p1.in")
    monday = _next_monday()
    mon, tue, sat = ((monday + timedelta(days=n)).isoformat() for n in (0, 1, 5))
    assert _day(client, emp, "EMP-P1", mon)["code"] == "GEN"
    assert _day(client, emp, "EMP-P1", sat)["isWeekOff"] is True

    saved = client.post("/api/v1/shifts/roster", headers=hr, json={"days": [
        {"employeeId": "EMP-P1", "date": mon, "shiftCode": "BSH"}, {"employeeId": "EMP-P1", "date": tue, "shiftCode": "WO"},
    ]})
    assert saved.status_code == 200, saved.text
    assert _day(client, emp, "EMP-P1", mon)["name"] == "B Shift"
    assert _day(client, emp, "EMP-P1", tue)["isWeekOff"] is True
    assert _day(client, emp, "EMP-P1", (monday + timedelta(days=2)).isoformat())["code"] == "GEN"
    titles = [n["title"] for n in client.get("/api/v1/notifications", headers=emp).json()["data"]]
    assert titles.count("Your roster changed") == 1
    assert "WO" not in [s["code"] for s in client.get("/api/v1/shifts?includeInactive=true", headers=hr).json()["data"]]


def test_approved_swap_changes_both_rosters(hrms):
    client, login = hrms, lambda email: _login(hrms, email)
    hr, emp = login("hr@p1.in"), login("emp1@p1.in")
    mon = _next_monday().isoformat()
    client.post("/api/v1/shifts/roster", headers=hr, json={"days": [{"employeeId": "EMP-P2", "date": mon, "shiftCode": "CSH"}]})
    swap = client.post("/api/v1/shifts/swaps", headers=emp, json={
        "targetDate": mon, "requestedShift": "C Shift (22:00 – 07:00)", "swapWithId": "EMP-P2", "reason": "Family event",
    }).json()
    done = client.post(f"/api/v1/shifts/swaps/{swap['id']}/review", headers=hr, json={"status": "Approved"})
    assert done.status_code == 200, done.text
    assert _day(client, emp, "EMP-P1", mon)["code"] == "CSH"
    assert _day(client, hr, "EMP-P2", mon)["code"] == "GEN"


def test_employee_cannot_change_the_roster_and_companies_do_not_share_shift_codes(hrms):
    client, login = hrms, lambda email: _login(hrms, email)
    emp, other = login("emp1@p1.in"), login("hr@p2.in")
    mon = _next_monday().isoformat()
    res = client.post("/api/v1/shifts/roster", headers=emp, json={"days": [{"employeeId": "EMP-P1", "date": mon, "shiftCode": "BSH"}]})
    assert res.status_code == 403
    assert client.get("/api/v1/shifts", headers=emp).json()["count"] == 3
    assert client.get("/api/v1/shifts", headers=other).json()["count"] == 3


def test_task_changes_are_sent_to_the_other_person(hrms):
    client, login = hrms, lambda email: _login(hrms, email)
    mgr, emp = login("mgr@p1.in"), login("emp1@p1.in")
    task = client.post("/api/v1/tasks", headers=mgr, json={"title": "Check pumps", "assigneeId": "EMP-P1"}).json()
    client.patch(f"/api/v1/tasks/{task['id']}", headers=emp, json={
        "comments": [{"text": "Waiting for parts"}],
        "meta": {"extensionRequested": {"newDate": "2030-01-01", "reason": "Parts", "status": "Pending manager approval"}},
    })
    titles = {n["title"] for n in client.get("/api/v1/notifications", headers=mgr).json()["data"]}
    assert {"New task comment", "More time requested"} <= titles


def test_work_from_home_request_goes_to_approvers_and_back(hrms):
    client, login = hrms, lambda email: _login(hrms, email)
    hr, emp = login("hr@p1.in"), login("emp1@p1.in")
    day = _next_monday().isoformat()
    body = {"workDate": day, "issueType": "Work from home request", "reason": "Internet repair at home"}
    sent = client.post("/api/v1/attendance/regularizations", headers=emp, json=body)
    assert sent.status_code == 201, sent.text
    assert client.post("/api/v1/attendance/regularizations", headers=emp, json=body).status_code == 409
    titles = [n["title"] for n in client.get("/api/v1/notifications", headers=hr).json()["data"]]
    assert any(t.startswith("Work from home request:") for t in titles)

    done = client.patch(f"/api/v1/attendance/regularizations/{sent.json()['id']}", headers=hr, json={"status": "Approved"})
    assert done.status_code == 200, done.text
    titles = [n["title"] for n in client.get("/api/v1/notifications", headers=emp).json()["data"]]
    assert "Work from home request approved" in titles
    # Approval does not invent attendance for a day that has not happened.
    records = client.get(f"/api/v1/attendance?date={day}", headers=emp).json()["data"]
    assert not [r for r in records if r["workDate"] == day]
