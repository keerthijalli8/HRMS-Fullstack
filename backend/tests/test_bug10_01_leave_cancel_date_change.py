"""Regression tests for BUG-10-01: Approved Leave Cancellation & Date-Change Workflow."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base, get_db
from app.core.security import hash_pbkdf2_password
from app.main import create_app
from app.models.core import AuditEvent, Employee, LeaveRequest, Organization, TenantRecord, UserAccount


def _login_hdr(client: TestClient, email: str) -> dict[str, str]:
    res = client.post("/api/v1/auth/login", json={"identifier": email, "password": "Pass@123"})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['accessToken']}"}


@pytest.fixture(scope="module")
def leave_env():
    schema_map = {t.schema: None for t in Base.metadata.tables.values() if t.schema}
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        execution_options={"schema_translate_map": schema_map},
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    pw = hash_pbkdf2_password("Pass@123")

    with TestingSession() as db:
        db.add_all([
            TenantRecord(id="TEN-L1", name="Leave Tenant 1", domain="l1.test", status="Active"),
            TenantRecord(id="TEN-L2", name="Leave Tenant 2", domain="l2.test", status="Active"),
            Organization(id="ORG-L1", tenant_id="TEN-L1", name="Org L1", tagline="L1", domain="l1.test", status="ACTIVE"),
            Organization(id="ORG-L2", tenant_id="TEN-L2", name="Org L2", tagline="L2", domain="l2.test", status="ACTIVE"),
            Employee(id="EMP-L1-A", organization_id="ORG-L1", name="Alice L1", work_email="alice@l1.test", role="EMPLOYEE", department="Eng", designation="Dev", is_active=1),
            Employee(id="EMP-L1-B", organization_id="ORG-L1", name="Bob L1", work_email="bob@l1.test", role="EMPLOYEE", department="Eng", designation="Dev", is_active=1),
            Employee(id="EMP-L2-A", organization_id="ORG-L2", name="Eve L2", work_email="eve@l2.test", role="EMPLOYEE", department="Eng", designation="Dev", is_active=1),
            UserAccount(id="u-l1-a", employee_id="EMP-L1-A", email="alice@l1.test", password_hash=pw, role="EMPLOYEE", is_locked=0),
            UserAccount(id="u-l1-b", employee_id="EMP-L1-B", email="bob@l1.test", password_hash=pw, role="EMPLOYEE", is_locked=0),
            UserAccount(id="u-l2-a", employee_id="EMP-L2-A", email="eve@l2.test", password_hash=pw, role="EMPLOYEE", is_locked=0),
            # Approved future leave (2 days casual, 2027)
            LeaveRequest(id="LEV-APP-1", employee_id="EMP-L1-A", leave_type="Casual Leave", start_date="2027-02-10", end_date="2027-02-11", days=2.0, reason="Trip", status="Approved"),
            # Approved future leave for date-change tests (3 days earned, 2027)
            LeaveRequest(id="LEV-APP-DC", employee_id="EMP-L1-A", leave_type="Earned Leave", start_date="2027-03-10", end_date="2027-03-12", days=3.0, reason="Vacation", status="Approved"),
            # Existing overlapping approved leave for overlap validation
            LeaveRequest(id="LEV-OVERLAP", employee_id="EMP-L1-A", leave_type="Casual Leave", start_date="2027-04-01", end_date="2027-04-02", days=2.0, reason="Block", status="Approved"),
            # Past/completed approved leave
            LeaveRequest(id="LEV-PAST", employee_id="EMP-L1-A", leave_type="Casual Leave", start_date="2025-01-10", end_date="2025-01-10", days=1.0, reason="Old", status="Approved"),
            # Pending leave
            LeaveRequest(id="LEV-PEND", employee_id="EMP-L1-A", leave_type="Sick Leave", start_date="2027-05-05", end_date="2027-05-05", days=1.0, reason="Checkup", status="Pending"),
            # Tenant 2 leave
            LeaveRequest(id="LEV-T2", employee_id="EMP-L2-A", leave_type="Casual Leave", start_date="2027-06-01", end_date="2027-06-01", days=1.0, reason="T2", status="Approved"),
        ])
        db.commit()

    app = create_app()

    def _override_get_db():
        with TestingSession() as s:
            yield s

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app, raise_server_exceptions=False) as client:
        yield {
            "client": client,
            "Session": TestingSession,
            "alice": _login_hdr(client, "alice@l1.test"),
            "bob": _login_hdr(client, "bob@l1.test"),
            "eve": _login_hdr(client, "eve@l2.test"),
        }
    app.dependency_overrides.clear()
    engine.dispose()


def test_cancel_own_approved_leave_idempotent_and_audited(leave_env):
    c, alice, Session = leave_env["client"], leave_env["alice"], leave_env["Session"]
    res1 = c.post("/api/v1/leaves/LEV-APP-1/cancel-request", headers=alice, json={"reason": "Plans changed"})
    assert res1.status_code == 200, res1.text
    assert res1.json()["status"] == "Cancelled"
    bal_after_first = res1.json()["balances"]["casual"]["available"]

    # Duplicate cancellation must be idempotent and NOT restore balance twice
    res2 = c.post("/api/v1/leaves/LEV-APP-1/cancel-request", headers=alice, json={"reason": "Retry"})
    assert res2.status_code == 200, res2.text
    assert res2.json()["status"] == "Cancelled"
    assert res2.json()["balances"]["casual"]["available"] == bal_after_first

    with Session() as db:
        aud = db.scalars(
            select(AuditEvent).where(
                AuditEvent.entity_id == "LEV-APP-1",
                AuditEvent.action == "leave.cancelled_by_employee",
            )
        ).first()
        assert aud is not None


def test_cancel_other_employee_and_cross_tenant_rejected(leave_env):
    c, bob, eve = leave_env["client"], leave_env["bob"], leave_env["eve"]
    # Same tenant, different employee -> 403 or 404 (inaccessible)
    r_bob = c.post("/api/v1/leaves/LEV-APP-DC/cancel-request", headers=bob, json={"reason": "No"})
    assert r_bob.status_code in (403, 404), r_bob.text
    # Cross tenant -> 404
    r_eve = c.post("/api/v1/leaves/LEV-APP-DC/cancel-request", headers=eve, json={"reason": "Cross"})
    assert r_eve.status_code == 404, r_eve.text


def test_cancel_completed_past_leave_blocked(leave_env):
    c, alice = leave_env["client"], leave_env["alice"]
    res = c.post("/api/v1/leaves/LEV-PAST/cancel-request", headers=alice, json={"reason": "Late"})
    assert res.status_code == 400, res.text
    assert res.json()["code"] == "LEAVE_ALREADY_COMPLETED"


def test_cancel_pending_leave_transitions_to_withdrawn(leave_env):
    c, alice = leave_env["client"], leave_env["alice"]
    res = c.post("/api/v1/leaves/LEV-PEND/cancel-request", headers=alice, json={"reason": "Feeling better"})
    assert res.status_code == 200, res.text
    assert res.json()["status"] == "Withdrawn"


def test_date_change_request_valid_preserves_original_and_creates_pending(leave_env):
    c, alice, Session = leave_env["client"], leave_env["alice"], leave_env["Session"]
    res = c.post(
        "/api/v1/leaves/LEV-APP-DC/date-change-request",
        headers=alice,
        json={"startDate": "2027-03-15", "endDate": "2027-03-17", "days": 3, "reason": "Shift flight"},
    )
    assert res.status_code == 201, res.text
    body = res.json()
    assert body["originalLeaveId"] == "LEV-APP-DC"
    assert body["data"]["status"] == "Pending"

    with Session() as db:
        orig = db.get(LeaveRequest, "LEV-APP-DC")
        assert orig is not None and orig.status == "Approved"
        assert orig.start_date == "2027-03-10"
        aud = db.scalars(
            select(AuditEvent).where(
                AuditEvent.entity_id == "LEV-APP-DC",
                AuditEvent.action == "leave.date_change_requested",
            )
        ).first()
        assert aud is not None


def test_date_change_validations_and_isolation(leave_env):
    c, alice, bob, eve = leave_env["client"], leave_env["alice"], leave_env["bob"], leave_env["eve"]

    # Invalid range
    bad_range = c.post(
        "/api/v1/leaves/LEV-APP-DC/date-change-request",
        headers=alice,
        json={"startDate": "2027-03-25", "endDate": "2027-03-20", "reason": "Bad"},
    )
    assert bad_range.status_code == 400, bad_range.text

    # No change
    no_change = c.post(
        "/api/v1/leaves/LEV-APP-DC/date-change-request",
        headers=alice,
        json={"startDate": "2027-03-10", "endDate": "2027-03-12", "days": 3, "reason": "Same"},
    )
    assert no_change.status_code == 400, no_change.text
    assert no_change.json()["code"] == "NO_DATE_CHANGE"

    # Overlap
    overlap = c.post(
        "/api/v1/leaves/LEV-APP-DC/date-change-request",
        headers=alice,
        json={"startDate": "2027-04-01", "endDate": "2027-04-02", "days": 2, "reason": "Overlap"},
    )
    assert overlap.status_code == 409, overlap.text
    assert overlap.json()["code"] == "LEAVE_OVERLAP"

    # Insufficient balance (30 days exceeds 15 annual earned leave quota)
    too_long = c.post(
        "/api/v1/leaves/LEV-APP-DC/date-change-request",
        headers=alice,
        json={"startDate": "2027-07-01", "endDate": "2027-07-30", "days": 30, "reason": "Long"},
    )
    assert too_long.status_code == 400, too_long.text
    assert too_long.json()["code"] == "INSUFFICIENT_LEAVE_BALANCE"

    # Half-day valid date change
    half = c.post(
        "/api/v1/leaves/LEV-APP-DC/date-change-request",
        headers=alice,
        json={"startDate": "2027-03-22", "endDate": "2027-03-22", "days": 0.5, "reason": "Half day"},
    )
    assert half.status_code == 201, half.text

    # Cross-employee and cross-tenant blocked
    assert c.post(
        "/api/v1/leaves/LEV-APP-DC/date-change-request",
        headers=bob,
        json={"startDate": "2027-08-01", "endDate": "2027-08-01", "reason": "Bob"},
    ).status_code in (403, 404)
    assert c.post(
        "/api/v1/leaves/LEV-APP-DC/date-change-request",
        headers=eve,
        json={"startDate": "2027-08-01", "endDate": "2027-08-01", "reason": "Eve"},
    ).status_code == 404
