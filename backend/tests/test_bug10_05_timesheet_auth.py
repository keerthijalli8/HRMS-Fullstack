"""Regression tests for BUG-10-05: Timesheet authentication, ownership, and tenant isolation."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base, get_db
from app.core.security import hash_pbkdf2_password
from app.main import create_app
from app.models.core import Employee, Organization, TenantRecord, UserAccount


def _login_hdr(client: TestClient, email: str) -> dict[str, str]:
    res = client.post("/api/v1/auth/login", json={"identifier": email, "password": "Pass@123"})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['accessToken']}"}


@pytest.fixture(scope="module")
def ts_env():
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
            TenantRecord(id="TEN-TS1", name="TS Tenant 1", domain="ts1.test", status="Active"),
            TenantRecord(id="TEN-TS2", name="TS Tenant 2", domain="ts2.test", status="Active"),
            Organization(id="ORG-TS1", tenant_id="TEN-TS1", name="Org TS1", tagline="TS1", domain="ts1.test", status="ACTIVE"),
            Organization(id="ORG-TS2", tenant_id="TEN-TS2", name="Org TS2", tagline="TS2", domain="ts2.test", status="ACTIVE"),
            Employee(id="EMP-TS1-A", organization_id="ORG-TS1", name="Alice TS", work_email="alice@ts1.test", role="EMPLOYEE", department="Eng", designation="Dev", is_active=1),
            Employee(id="EMP-TS1-B", organization_id="ORG-TS1", name="Bob TS", work_email="bob@ts1.test", role="EMPLOYEE", department="Eng", designation="Dev", is_active=1),
            Employee(id="MGR-TS2", organization_id="ORG-TS2", name="Mgr T2", work_email="mgr@ts2.test", role="MANAGER", department="Eng", designation="Mgr", is_active=1),
            UserAccount(id="u-ts1-a", employee_id="EMP-TS1-A", email="alice@ts1.test", password_hash=pw, role="EMPLOYEE", is_locked=0),
            UserAccount(id="u-ts1-b", employee_id="EMP-TS1-B", email="bob@ts1.test", password_hash=pw, role="EMPLOYEE", is_locked=0),
            UserAccount(id="u-ts2-m", employee_id="MGR-TS2", email="mgr@ts2.test", password_hash=pw, role="MANAGER", is_locked=0),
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
            "alice": _login_hdr(client, "alice@ts1.test"),
            "bob": _login_hdr(client, "bob@ts1.test"),
            "mgr_t2": _login_hdr(client, "mgr@ts2.test"),
        }
    app.dependency_overrides.clear()
    engine.dispose()


def test_unauthenticated_timesheet_returns_401(ts_env):
    c = ts_env["client"]
    assert c.get("/api/v1/timesheets").status_code == 401
    assert c.post("/api/v1/timesheets", json={"weekStart": "2026-12-28", "weekEnd": "2027-01-03", "totalHours": 8, "entries": [], "reason": ""}).status_code == 401


def test_employee_submit_and_ownership_and_tenant_isolation(ts_env):
    c, alice, bob, mgr_t2 = ts_env["client"], ts_env["alice"], ts_env["bob"], ts_env["mgr_t2"]
    sub = c.post(
        "/api/v1/timesheets",
        headers=alice,
        json={
            "weekStart": "2026-12-28",
            "weekEnd": "2027-01-03",
            "totalHours": 40,
            "entries": [{"day": "Mon", "date": "2026-12-28", "hours": 8}],
            "reason": "Sprint work",
        },
    )
    assert sub.status_code == 201, sub.text
    ts_id = sub.json()["id"]

    # Alice sees own timesheet
    own = c.get("/api/v1/timesheets", headers=alice)
    assert own.status_code == 200
    assert ts_id in [r["id"] for r in own.json()["data"]]

    # Bob (same tenant, different employee) does NOT see Alice's timesheet
    b_res = c.get("/api/v1/timesheets", headers=bob)
    assert b_res.status_code == 200
    assert ts_id not in [r["id"] for r in b_res.json()["data"]]

    # Cross-tenant manager cannot see or review Alice's timesheet
    t2_list = c.get("/api/v1/timesheets", headers=mgr_t2)
    assert t2_list.status_code == 200
    assert ts_id not in [r["id"] for r in t2_list.json()["data"]]
    t2_review = c.patch(f"/api/v1/timesheets/{ts_id}/review", headers=mgr_t2, json={"status": "Approved", "comment": "Cross"})
    assert t2_review.status_code == 404
