"""Isolated regression tests for AUDIT-004 (Meetings invalid ISO date) and AUDIT-006 (Approval request withdraw conflict)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base, get_db
from app.core.security import hash_pbkdf2_password
from app.main import create_app
from app.models.core import Employee, EmployeeAccessRequest, Organization, TenantRecord, UserAccount


@pytest.fixture(scope="module")
def audit_004_006_client():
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
            Organization(id="O1", tenant_id="T1", name="Org 1", tagline="T1", domain="t1.in", status="ACTIVE"),
            Employee(id="ADM-1", name="Admin", work_email="adm@t1.in", department="Admin", designation="Admin", role="ADMIN", organization_id="O1", is_active=1),
            Employee(id="HR-1", name="HR", work_email="hr@t1.in", department="HR", designation="HR", role="HR", organization_id="O1", is_active=1),
            Employee(id="HR-2", name="HR Two", work_email="hr2@t1.in", department="HR", designation="HR", role="HR", organization_id="O1", is_active=1),
            UserAccount(id="u-adm", employee_id="ADM-1", email="adm@t1.in", password_hash=pw, role="ADMIN", is_locked=0),
            UserAccount(id="u-hr1", employee_id="HR-1", email="hr@t1.in", password_hash=pw, role="HR", is_locked=0),
            UserAccount(id="u-hr2", employee_id="HR-2", email="hr2@t1.in", password_hash=pw, role="HR", is_locked=0),
            EmployeeAccessRequest(
                id="REQ-PENDING",
                action_id="ACT-1",
                requested_by="HR-1",
                requested_by_role="HR",
                request_type="CANCELLATION",
                reason="Test pending withdrawal",
                approval_status="PENDING",
            ),
            EmployeeAccessRequest(
                id="REQ-APPROVED",
                action_id="ACT-2",
                requested_by="HR-1",
                requested_by_role="HR",
                request_type="CANCELLATION",
                reason="Test approved conflict",
                approval_status="APPROVED",
                reviewed_by="ADM-1",
                reviewed_by_role="ADMIN",
                review_reason="Approved in test",
                reviewed_at="2026-12-31 08:00:00",
            ),
        ])
        s.commit()

    app = create_app()

    def override_get_db():
        with TestingSession() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client
    app.dependency_overrides.clear()


def _hdr(client: TestClient, email: str) -> dict[str, str]:
    res = client.post("/api/v1/auth/login", json={"identifier": email, "password": "Pass@123"})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['accessToken']}"}


def test_audit004_meetings_invalid_iso_date_returns_422(audit_004_006_client: TestClient):
    adm = _hdr(audit_004_006_client, "adm@t1.in")
    res = audit_004_006_client.post(
        "/api/v1/meetings",
        headers=adm,
        json={
            "title": "Sync Meeting",
            "date": "not-a-valid-date",
            "startTime": "10:00",
            "endTime": "11:00",
            "location": "Room A",
        },
    )
    assert res.status_code == 422, res.text
    assert res.json()["message"] == "Meeting date must be a valid ISO date."
    assert "Traceback" not in res.text


def test_audit004_meetings_valid_future_date_succeeds(audit_004_006_client: TestClient):
    adm = _hdr(audit_004_006_client, "adm@t1.in")
    ist = timezone(timedelta(hours=5, minutes=30))
    future_date = (datetime.now(ist).date() + timedelta(days=2)).isoformat()
    res = audit_004_006_client.post(
        "/api/v1/meetings",
        headers=adm,
        json={
            "title": "Future Sync",
            "date": future_date,
            "startTime": "10:00",
            "endTime": "11:00",
            "location": "Room B",
        },
    )
    assert res.status_code == 201, res.text


def test_audit006_withdraw_approval_request_conflicts_and_valid_withdraw(audit_004_006_client: TestClient):
    hr1 = _hdr(audit_004_006_client, "hr@t1.in")
    hr2 = _hdr(audit_004_006_client, "hr2@t1.in")

    # Non-existent request -> sanitized 409
    r_missing = audit_004_006_client.patch("/api/hrms/approval-requests/REQ-DOES-NOT-EXIST/withdraw", headers=hr1)
    assert r_missing.status_code == 409, r_missing.text
    assert r_missing.json()["message"] == "Pending request could not be withdrawn."

    # Already APPROVED request -> sanitized 409
    r_approved = audit_004_006_client.patch("/api/hrms/approval-requests/REQ-APPROVED/withdraw", headers=hr1)
    assert r_approved.status_code == 409, r_approved.text
    assert r_approved.json()["message"] == "Pending request could not be withdrawn."

    # Wrong user (not requested_by) -> sanitized 409
    r_wrong_user = audit_004_006_client.patch("/api/hrms/approval-requests/REQ-PENDING/withdraw", headers=hr2)
    assert r_wrong_user.status_code == 409, r_wrong_user.text
    assert r_wrong_user.json()["message"] == "Pending request could not be withdrawn."

    # Owner withdraws PENDING request -> 200
    r_ok = audit_004_006_client.patch("/api/hrms/approval-requests/REQ-PENDING/withdraw", headers=hr1)
    assert r_ok.status_code == 200, r_ok.text
    assert r_ok.json()["message"] == "Request withdrawn successfully."

    # Second withdraw on already WITHDRAWN request -> sanitized 409
    r_dup = audit_004_006_client.patch("/api/hrms/approval-requests/REQ-PENDING/withdraw", headers=hr1)
    assert r_dup.status_code == 409, r_dup.text
    assert r_dup.json()["message"] == "Pending request could not be withdrawn."
