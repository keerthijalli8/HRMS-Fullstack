"""Regression tests for Batch 8: P3 backend security hygiene."""

from __future__ import annotations

import json
import time

import pytest
from fastapi.middleware.cors import CORSMiddleware
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import settings
from app.core.database import Base, get_db
from app.core.security import AppError, hash_pbkdf2_password
from app.main import create_app
from app.models.core import AuditEvent, Employee, Organization, TenantRecord, UserAccount
from app.routers import password_reset
from app.routers.v1 import recruitment


@pytest.fixture(scope="module")
def p3_env():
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
            Employee(id="ADM-1", name="Admin 1", work_email="adm1@t1.in", department="Admin", designation="Admin", role="ADMIN", organization_id="O1", is_active=1),
            UserAccount(id="u-adm1", employee_id="ADM-1", email="adm1@t1.in", password_hash=pw, role="ADMIN", is_locked=0),
        ])
        s.commit()

    app = create_app()

    def override_get_db():
        with TestingSession() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client, app, TestingSession
    app.dependency_overrides.clear()


def _hdr(client: TestClient, email: str) -> dict[str, str]:
    res = client.post("/api/v1/auth/login", json={"identifier": email, "password": "Pass@123"})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['accessToken']}"}


def test_p3_security_headers_on_success_and_error(p3_env, monkeypatch):
    client, _, _ = p3_env
    ok = client.get("/api/v1/health")
    assert ok.headers["x-content-type-options"] == "nosniff"
    assert ok.headers["x-frame-options"] == "DENY"
    assert ok.headers["referrer-policy"] == "strict-origin-when-cross-origin"

    err = client.get("/api/v1/sync/revision")
    assert err.status_code == 401
    assert err.headers["x-content-type-options"] == "nosniff"
    assert err.headers["x-frame-options"] == "DENY"
    assert err.headers["referrer-policy"] == "strict-origin-when-cross-origin"

    monkeypatch.setattr(settings, "env", "production")
    prod_res = client.get("/api/v1/health")
    assert "max-age=31536000" in prod_res.headers.get("strict-transport-security", "")


def test_p3_cors_no_wildcard_methods_or_headers(p3_env):
    client, app, _ = p3_env
    cors_mw = next((m for m in app.user_middleware if m.cls is CORSMiddleware), None)
    assert cors_mw is not None
    assert "*" not in (cors_mw.kwargs.get("allow_methods") or [])
    assert "*" not in (cors_mw.kwargs.get("allow_headers") or [])
    assert "GET" in cors_mw.kwargs["allow_methods"]
    assert "Authorization" in cors_mw.kwargs["allow_headers"]

    # Disallowed origin receives no matching Access-Control-Allow-Origin
    bad = client.options(
        "/api/v1/health",
        headers={"Origin": "https://evil.example.com", "Access-Control-Request-Method": "GET"},
    )
    assert bad.headers.get("access-control-allow-origin") != "https://evil.example.com"


def test_p3_rate_limit_maps_prune_expired_and_enforce_limit():
    password_reset._attempts.clear()
    old_ts = time.time() - (password_reset.TTL_SECONDS + 10)
    password_reset._attempts["stale@example.com"] = [old_ts]
    with password_reset._attempts_lock:
        password_reset._prune_attempts_locked(time.time())
    assert "stale@example.com" not in password_reset._attempts

    for _ in range(password_reset.MAX_ATTEMPTS_PER_WINDOW):
        password_reset._rate_limit("burst@example.com")
    with pytest.raises(AppError) as exc:
        password_reset._rate_limit("burst@example.com")
    assert exc.value.status_code == 429
    password_reset._attempts.clear()

    recruitment._career_apply_hits.clear()
    old_c_ts = time.time() - (recruitment._CAREER_APPLY_WINDOW_SECONDS + 10)
    recruitment._career_apply_hits["ip:stale"] = [old_c_ts]
    with recruitment._career_rate_lock:
        recruitment._prune_career_hits_locked(time.time())
    assert "ip:stale" not in recruitment._career_apply_hits
    recruitment._career_apply_hits.clear()


def test_p3_client_audit_log_cannot_spoof_actor_or_tenant(p3_env):
    client, _, TestingSession = p3_env
    adm1 = _hdr(client, "adm1@t1.in")
    res = client.post(
        "/api/v1/audit-logs",
        headers=adm1,
        json={
            "category": "ui",
            "action": "export.clicked",
            "module": "Payroll",
            "summary": "Admin exported view",
            "details": {
                "actorId": "SA-SPOOF",
                "actorRole": "SUPER_ADMIN",
                "tenantId": "T2-SPOOF",
                "clientReported": False,
                "note": "legit telemetry",
            },
        },
    )
    assert res.status_code == 201, res.text
    evt_id = res.json()["id"]
    with TestingSession() as s:
        evt = s.get(AuditEvent, evt_id)
        assert evt.actor_id == "ADM-1"
        details = json.loads(evt.details_json)
        assert details["clientReported"] is True
        assert details["actorId"] == "ADM-1"
        assert details["actorRole"] == "ADMIN"
        assert details["tenantId"] == "T1"
        assert details["note"] == "legit telemetry"
