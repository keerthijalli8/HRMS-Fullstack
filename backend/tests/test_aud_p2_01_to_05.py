"""Isolated regression tests for P2 Batch 4 fixes: AUD-P2-01 through AUD-P2-05."""

from __future__ import annotations

import base64
import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base, get_db
from app.core.security import hash_pbkdf2_password
from app.main import create_app
from app.models.core import (
    Employee,
    NotificationItem,
    Organization,
    TenantRecord,
    UserAccount,
)
from app.routers.v1.recruitment import _validate_uploaded_doc


@pytest.fixture(scope="module")
def p2_env():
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
            TenantRecord(id="T2", name="Tenant 2", domain="t2.in", status="Active"),
            Organization(id="O1", tenant_id="T1", name="Org 1", tagline="T1", domain="t1.in", status="ACTIVE"),
            Organization(id="O2", tenant_id="T2", name="Org 2", tagline="T2", domain="t2.in", status="ACTIVE"),
            Employee(id="HR-1", name="HR 1", work_email="hr1@t1.in", department="HR", designation="HR", role="HR", organization_id="O1", is_active=1),
            Employee(id="EMP-1", name="Emp 1", work_email="emp1@t1.in", department="Eng", designation="Dev", role="EMPLOYEE", organization_id="O1", is_active=1),
            Employee(id="EMP-2", name="Emp 2", work_email="emp2@t2.in", department="Eng", designation="Dev", role="EMPLOYEE", organization_id="O2", is_active=1),
            Employee(id="EMP-LOCK", name="Emp Lock", work_email="lock@t1.in", department="Eng", designation="Dev", role="EMPLOYEE", organization_id="O1", is_active=1),
            Employee(id="EMP-T2-SUSP", name="Emp T2S", work_email="t2s@t2.in", department="Eng", designation="Dev", role="EMPLOYEE", organization_id="O2", is_active=1),
            UserAccount(id="u-hr1", employee_id="HR-1", email="hr1@t1.in", password_hash=pw, role="HR", is_locked=0),
            UserAccount(id="u-emp1", employee_id="EMP-1", email="emp1@t1.in", password_hash=pw, role="EMPLOYEE", is_locked=0),
            UserAccount(id="u-emp2", employee_id="EMP-2", email="emp2@t2.in", password_hash=pw, role="EMPLOYEE", is_locked=0),
            UserAccount(id="u-lock", employee_id="EMP-LOCK", email="lock@t1.in", password_hash=pw, role="EMPLOYEE", is_locked=0),
            UserAccount(id="u-t2s", employee_id="EMP-T2-SUSP", email="t2s@t2.in", password_hash=pw, role="EMPLOYEE", is_locked=0),
        ])
        s.commit()

    app = create_app()

    def override_get_db():
        with TestingSession() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client, TestingSession
    app.dependency_overrides.clear()


def _login_tokens(client: TestClient, email: str) -> dict:
    res = client.post("/api/v1/auth/login", json={"identifier": email, "password": "Pass@123"})
    assert res.status_code == 200, res.text
    return res.json()


def _hdr(client: TestClient, email: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {_login_tokens(client, email)['accessToken']}"}


_PDF_BYTES = b"%PDF-1.4\n1 0 obj<<>>endobj\n%%EOF"
_PDF_B64 = base64.b64encode(_PDF_BYTES).decode("ascii")
_PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16
_PNG_B64 = base64.b64encode(_PNG_BYTES).decode("ascii")


# ---------------------------------------------------------------------------
# AUD-P2-01: Broadcast notification tenant spoof blocked
# ---------------------------------------------------------------------------

def test_aud_p2_01_broadcast_notification_overwrites_spoofed_tenant_id(p2_env):
    client, TestingSession = p2_env
    hr1 = _hdr(client, "hr1@t1.in")
    emp2 = _hdr(client, "emp2@t2.in")

    res = client.post(
        "/api/v1/notifications",
        headers=hr1,
        json={
            "employeeId": "ALL",
            "category": "system",
            "title": "Spoof Test",
            "message": "Should stay in T1 only",
            "meta": {"tenantId": "T2"},
        },
    )
    assert res.status_code == 201, res.text
    notif_id = res.json()["id"]

    with TestingSession() as s:
        row = s.get(NotificationItem, notif_id)
        assert json.loads(row.meta_json)["tenantId"] == "T1"

    # Tenant 2 employee must not see the spoofed broadcast
    t2_list = client.get("/api/v1/notifications", headers=emp2).json()["data"]
    assert all(n["id"] != notif_id for n in t2_list)


# ---------------------------------------------------------------------------
# AUD-P2-02: Document vault MIME/XSS, size, base64, filename & nosniff
# ---------------------------------------------------------------------------

def test_aud_p2_02_document_vault_validation_and_safe_headers(p2_env):
    client, _ = p2_env
    emp1 = _hdr(client, "emp1@t1.in")

    # Unsafe HTML/SVG rejected
    svg_b64 = base64.b64encode(b"<svg onload=alert(1)></svg>").decode("ascii")
    assert client.post(
        "/api/v1/documents", headers=emp1,
        json={"name": "xss.svg", "category": "ID", "meta": {"originalFileName": "xss.svg", "fileDataUrl": f"data:image/svg+xml;base64,{svg_b64}"}},
    ).status_code == 400

    # Invalid base64 rejected
    assert client.post(
        "/api/v1/documents", headers=emp1,
        json={"name": "bad.pdf", "category": "ID", "meta": {"originalFileName": "bad.pdf", "fileDataUrl": "data:application/pdf;base64,!!!notb64!!!"}},
    ).status_code == 400

    # MIME spoofing / magic mismatch rejected
    assert client.post(
        "/api/v1/documents", headers=emp1,
        json={"name": "fake.pdf", "category": "ID", "meta": {"originalFileName": "fake.pdf", "fileDataUrl": f"data:application/pdf;base64,{_PNG_B64}"}},
    ).status_code == 400

    # Valid PNG served as attachment with nosniff + sanitized filename
    r_png = client.post(
        "/api/v1/documents", headers=emp1,
        json={"name": "id.png", "category": "ID", "meta": {"originalFileName": "../../id.png", "fileDataUrl": f"data:image/png;base64,{_PNG_B64}"}},
    )
    assert r_png.status_code == 201, r_png.text
    f_png = client.get(f"/api/v1/documents/{r_png.json()['id']}/file", headers=emp1)
    assert f_png.status_code == 200
    assert f_png.headers["x-content-type-options"] == "nosniff"
    assert f_png.headers["content-disposition"].startswith("attachment;")
    assert ".." not in f_png.headers["content-disposition"]

    # Valid PDF allowed inline with nosniff
    r_pdf = client.post(
        "/api/v1/documents", headers=emp1,
        json={"name": "offer.pdf", "category": "Offer", "meta": {"originalFileName": "offer.pdf", "fileDataUrl": f"data:application/pdf;base64,{_PDF_B64}"}},
    )
    assert r_pdf.status_code == 201, r_pdf.text
    f_pdf = client.get(f"/api/v1/documents/{r_pdf.json()['id']}/file", headers=emp1)
    assert f_pdf.status_code == 200
    assert f_pdf.headers["x-content-type-options"] == "nosniff"
    assert f_pdf.headers["content-disposition"].startswith("inline;")


# ---------------------------------------------------------------------------
# AUD-P2-03: Reimbursement attachment validation
# ---------------------------------------------------------------------------

def test_aud_p2_03_reimbursement_attachment_validation(p2_env):
    client, _ = p2_env
    emp1 = _hdr(client, "emp1@t1.in")

    # Malformed base64
    assert client.post(
        "/api/v1/payroll/reimbursements", headers=emp1,
        json={"category": "Travel", "title": "Cab", "expenseDate": "2026-12-01", "amount": 200, "attachments": [{"fileName": "r.pdf", "mimeType": "application/pdf", "dataBase64": "***bad***"}]},
    ).status_code == 400

    # Disallowed extension
    assert client.post(
        "/api/v1/payroll/reimbursements", headers=emp1,
        json={"category": "Travel", "title": "Cab", "expenseDate": "2026-12-01", "amount": 200, "attachments": [{"fileName": "evil.html", "mimeType": "text/html", "dataBase64": _PDF_B64}]},
    ).status_code == 400

    # MIME mismatch
    assert client.post(
        "/api/v1/payroll/reimbursements", headers=emp1,
        json={"category": "Travel", "title": "Cab", "expenseDate": "2026-12-01", "amount": 200, "attachments": [{"fileName": "r.pdf", "mimeType": "image/png", "dataBase64": _PDF_B64}]},
    ).status_code == 400

    # Exceeds count limit (6 > 5)
    assert client.post(
        "/api/v1/payroll/reimbursements", headers=emp1,
        json={"category": "Travel", "title": "Cab", "expenseDate": "2026-12-01", "amount": 200, "attachments": [{"fileName": f"r{i}.pdf", "mimeType": "application/pdf", "dataBase64": _PDF_B64} for i in range(6)]},
    ).status_code == 400

    # Valid attachment accepted
    ok = client.post(
        "/api/v1/payroll/reimbursements", headers=emp1,
        json={"category": "Travel", "title": "Cab", "expenseDate": "2026-12-01", "amount": 200, "attachments": [{"fileName": "../../receipt.pdf", "mimeType": "application/pdf", "dataBase64": _PDF_B64}]},
    )
    assert ok.status_code == 201, ok.text


# ---------------------------------------------------------------------------
# AUD-P2-04: Career upload rejects extensionless, unsupported, MIME spoof
# ---------------------------------------------------------------------------

def test_aud_p2_04_career_upload_rejects_extensionless_and_mime_mismatch():
    from app.core.security import AppError

    with pytest.raises(AppError) as e_no_ext:
        _validate_uploaded_doc(label="Resume", file_name="resume", mime_type="application/pdf", raw_base64=_PDF_B64, fallback_name="resume")
    assert e_no_ext.value.status_code == 400

    with pytest.raises(AppError) as e_bad_ext:
        _validate_uploaded_doc(label="Resume", file_name="resume.exe", mime_type="application/octet-stream", raw_base64=_PDF_B64, fallback_name="resume.pdf")
    assert e_bad_ext.value.status_code == 400

    with pytest.raises(AppError) as e_mime:
        _validate_uploaded_doc(label="Resume", file_name="resume.pdf", mime_type="text/html", raw_base64=_PDF_B64, fallback_name="resume.pdf")
    assert e_mime.value.status_code == 400

    safe_name, mime, b64 = _validate_uploaded_doc(
        label="Resume", file_name="../../my_cv.pdf", mime_type="application/pdf", raw_base64=_PDF_B64, fallback_name="resume.pdf"
    )
    assert ".." not in safe_name and safe_name.endswith(".pdf")
    assert mime == "application/pdf"
    assert b64 == _PDF_B64


# ---------------------------------------------------------------------------
# AUD-P2-05: /auth/refresh enforces is_locked & tenant status checks
# ---------------------------------------------------------------------------

def test_aud_p2_05_refresh_enforces_account_lock_and_tenant_status(p2_env):
    client, TestingSession = p2_env

    # Valid refresh succeeds and rotates refresh token
    tok_ok = _login_tokens(client, "emp1@t1.in")
    r_ok = client.post("/api/v1/auth/refresh", json={"refreshToken": tok_ok["refreshToken"]})
    assert r_ok.status_code == 200, r_ok.text
    # Old rotated refresh token must be rejected
    assert client.post("/api/v1/auth/refresh", json={"refreshToken": tok_ok["refreshToken"]}).status_code == 401

    # Locked account refresh denied
    tok_lock = _login_tokens(client, "lock@t1.in")
    with TestingSession() as s:
        acc = s.get(UserAccount, "u-lock")
        acc.is_locked = 1
        s.commit()
    assert client.post("/api/v1/auth/refresh", json={"refreshToken": tok_lock["refreshToken"]}).status_code == 403

    # Suspended tenant refresh denied
    tok_t2 = _login_tokens(client, "t2s@t2.in")
    with TestingSession() as s:
        t2 = s.get(TenantRecord, "T2")
        t2.status = "Suspended"
        s.commit()
    assert client.post("/api/v1/auth/refresh", json={"refreshToken": tok_t2["refreshToken"]}).status_code == 403
