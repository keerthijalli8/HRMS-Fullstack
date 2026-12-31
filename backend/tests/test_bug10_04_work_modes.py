"""Regression tests for BUG-10-04: Canonical WFH / Remote / Office work-mode validation & persistence."""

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
from app.models.core import DashboardState, Employee, Organization, TenantRecord, UserAccount


def _login_hdr(client: TestClient, email: str) -> dict[str, str]:
    res = client.post("/api/v1/auth/login", json={"identifier": email, "password": "Pass@123"})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['accessToken']}"}


@pytest.fixture(scope="module")
def mode_env():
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
            TenantRecord(id="TEN-WM", name="WorkMode T1", domain="wm.test", status="Active"),
            Organization(id="ORG-WM", tenant_id="TEN-WM", name="Org WM", tagline="WM", domain="wm.test", status="ACTIVE"),
            Employee(id="EMP-WM", organization_id="ORG-WM", name="Emp WM", work_email="emp@wm.test", role="EMPLOYEE", department="Eng", designation="Dev", is_active=1),
            UserAccount(id="u-wm", employee_id="EMP-WM", email="emp@wm.test", password_hash=pw, role="EMPLOYEE", is_locked=0),
            DashboardState(
                store_key="TEN-WM::hrms_work_mode_settings_v1",
                dashboard="shared",
                tenant_id="TEN-WM",
                value_text=json.dumps({
                    "primaryOffice": {
                        "name": "WM HQ",
                        "latitude": 17.4435,
                        "longitude": 78.3772,
                        "geofenceRadiusMeters": 200,
                    }
                }),
                updated_by="ADMIN",
            ),
        ])
        db.commit()

    app = create_app()

    def _override_get_db():
        with TestingSession() as s:
            yield s

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app, raise_server_exceptions=False) as client:
        yield {"client": client, "emp": _login_hdr(client, "emp@wm.test")}
    app.dependency_overrides.clear()
    engine.dispose()


def test_wfh_variants_normalize_to_canonical_wfh(mode_env):
    c, emp = mode_env["client"], mode_env["emp"]
    res = c.post(
        "/api/v1/attendance/punch-in",
        headers=emp,
        json={"workDate": "2027-07-01", "workMode": "Work from home"},
    )
    assert res.status_code == 201, res.text
    assert res.json()["data"]["workMode"] == "wfh"


def test_remote_variants_normalize_to_canonical_remote(mode_env):
    c, emp = mode_env["client"], mode_env["emp"]
    res = c.post(
        "/api/v1/attendance/punch-in",
        headers=emp,
        json={"workDate": "2027-07-02", "workMode": "Remote Work"},
    )
    assert res.status_code == 201, res.text
    assert res.json()["data"]["workMode"] == "remote"


def test_invalid_work_mode_rejected_never_defaults_to_remote(mode_env):
    c, emp = mode_env["client"], mode_env["emp"]
    res = c.post(
        "/api/v1/attendance/punch-in",
        headers=emp,
        json={"workDate": "2027-07-03", "workMode": "beach-party"},
    )
    assert res.status_code == 400, res.text
    assert res.json()["code"] == "INVALID_WORK_MODE"

    res_compat = c.post(
        "/api/hrms/attendance",
        headers=emp,
        json={"workDate": "2027-07-03", "checkIn": "09:30:00", "workMode": "spaceship"},
    )
    assert res_compat.status_code == 400, res_compat.text
    assert res_compat.json()["code"] == "INVALID_WORK_MODE"


def test_office_still_enforces_geofence_after_mode_normalization(mode_env):
    c, emp = mode_env["client"], mode_env["emp"]
    no_gps = c.post(
        "/api/v1/attendance/punch-in",
        headers=emp,
        json={"workDate": "2027-07-04", "workMode": "WFO"},
    )
    assert no_gps.status_code == 400, no_gps.text
    assert no_gps.json()["code"] == "GEOFENCE_COORDS_REQUIRED"

    inside = c.post(
        "/api/v1/attendance/punch-in",
        headers=emp,
        json={
            "workDate": "2027-07-04",
            "workMode": "On-Site",
            "location": {"latitude": 17.4435, "longitude": 78.3772},
        },
    )
    assert inside.status_code == 201, inside.text
    assert inside.json()["data"]["workMode"] == "office"
