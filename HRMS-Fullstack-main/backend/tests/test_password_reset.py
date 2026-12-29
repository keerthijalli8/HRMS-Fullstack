"""Forgot-password flow: code -> reset token -> new password; tokens can't be replayed."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))
os.environ.setdefault("JWT_SECRET", "test-secret")

from app.core.database import Base, get_db, init_db  # noqa: E402
from app.core.security import hash_pbkdf2_password  # noqa: E402
from app.main import create_app  # noqa: E402
from app.models.core import Employee, Organization, TenantRecord, UserAccount  # noqa: E402


def _client():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    init_db(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with TestingSession() as db:
        db.add(TenantRecord(id="TEN-R", name="R"))
        db.add(Organization(id="ORG-R", tenant_id="TEN-R", name="R", tagline=""))
        db.add(Employee(id="EMP-R1", name="Reset User", work_email="reset@r.in", department="Eng",
                        designation="Dev", role="EMPLOYEE", organization_id="ORG-R", is_active=1))
        db.add(UserAccount(id="usr-r1", employee_id="EMP-R1", email="reset@r.in",
                           password_hash=hash_pbkdf2_password("Old@12345"), role="EMPLOYEE"))
        db.commit()

    def override():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = create_app()
    app.dependency_overrides[get_db] = override
    return TestClient(app)


def test_forgot_password_round_trip(monkeypatch):
    # Mock SMTP deterministically so the test never sends real email or depends on .env SMTP settings.
    monkeypatch.setattr(
        "app.routers.password_reset.send_smtp_email",
        lambda **_kwargs: {"emailSent": False, "emailError": "SMTP mocked in unit test"},
    )
    c = _client()
    r = c.post("/api/auth/forgot-password/request-code", json={"email": "reset@r.in"}).json()
    assert r["success"] and r["otpSessionId"] and r["demoOtp"]
    assert c.post("/api/auth/forgot-password/verify-code",
                  json={"otpSessionId": r["otpSessionId"], "otpCode": "000000" if r["demoOtp"] != "000000" else "111111"}).status_code == 400
    token = c.post("/api/auth/forgot-password/verify-code",
                   json={"otpSessionId": r["otpSessionId"], "otpCode": r["demoOtp"]}).json()["resetToken"]
    assert c.post("/api/auth/forgot-password/reset-password",
                  json={"resetToken": token, "newPassword": "weak", "confirmPassword": "weak"}).status_code == 400
    ok = c.post("/api/auth/forgot-password/reset-password",
                json={"resetToken": token, "newPassword": "New@12345", "confirmPassword": "New@12345"})
    assert ok.status_code == 200
    # Same token can't be used twice (password fingerprint changed)
    assert c.post("/api/auth/forgot-password/reset-password",
                  json={"resetToken": token, "newPassword": "Other@12345", "confirmPassword": "Other@12345"}).status_code == 400
    assert c.post("/api/v1/auth/login", json={"identifier": "reset@r.in", "password": "New@12345"}).status_code == 200
    assert c.post("/api/v1/auth/login", json={"identifier": "reset@r.in", "password": "Old@12345"}).status_code != 200


def test_unknown_email_gives_same_reply():
    c = _client()
    r = c.post("/api/auth/forgot-password/request-code", json={"email": "nobody@r.in"})
    assert r.status_code == 200 and r.json()["otpSessionId"] and "demoOtp" not in r.json()
