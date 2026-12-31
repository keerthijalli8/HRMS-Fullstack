"""Regression tests for BUG-10-03: P0 Server-Side Office Geofence Enforcement."""

from __future__ import annotations

import json
import math

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.attendance_gps import haversine_distance_meters
from app.core.database import Base, get_db
from app.core.security import hash_pbkdf2_password
from app.main import create_app
from app.models.core import DashboardState, Employee, Organization, TenantRecord, UserAccount


def _offset_lat(base_lat: float, meters: float) -> float:
    return base_lat + (meters / 6_371_000.0) * (180.0 / math.pi)


def _login_hdr(client: TestClient, email: str) -> dict[str, str]:
    res = client.post("/api/v1/auth/login", json={"identifier": email, "password": "Pass@123"})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['accessToken']}"}


@pytest.fixture(scope="module")
def geofence_env():
    schema_map = {t.schema: None for t in Base.metadata.tables.values() if t.schema}
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        execution_options={"schema_translate_map": schema_map},
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)

    office_lat = 17.4435
    office_lng = 78.3772
    radius = 200.0
    pw = hash_pbkdf2_password("Pass@123")

    with TestingSession() as db:
        db.add_all([
            TenantRecord(id="TEN-A", name="Tenant A Corp", domain="tena.test", status="Active"),
            TenantRecord(id="TEN-B", name="Tenant B Corp", domain="tenb.test", status="Active"),
            Organization(id="ORG-A", tenant_id="TEN-A", name="Tenant A Corp", tagline="A", domain="tena.test", status="ACTIVE"),
            Organization(id="ORG-B", tenant_id="TEN-B", name="Tenant B Corp", tagline="B", domain="tenb.test", status="ACTIVE"),
            Employee(
                id="EMP-A-GEO",
                organization_id="ORG-A",
                name="Alice Geo",
                work_email="alice@tena.test",
                role="EMPLOYEE",
                department="Engineering",
                designation="Engineer",
                is_active=1,
            ),
            Employee(
                id="EMP-B-GEO",
                organization_id="ORG-B",
                name="Bob Geo",
                work_email="bob@tenb.test",
                role="EMPLOYEE",
                department="Engineering",
                designation="Engineer",
                is_active=1,
            ),
            UserAccount(id="u-a-geo", employee_id="EMP-A-GEO", email="alice@tena.test", password_hash=pw, role="EMPLOYEE", is_locked=0),
            UserAccount(id="u-b-geo", employee_id="EMP-B-GEO", email="bob@tenb.test", password_hash=pw, role="EMPLOYEE", is_locked=0),
            DashboardState(
                store_key="TEN-A::hrms_work_mode_settings_v1",
                dashboard="shared",
                tenant_id="TEN-A",
                value_text=json.dumps({
                    "primaryOffice": {
                        "name": "Tenant A HQ",
                        "latitude": office_lat,
                        "longitude": office_lng,
                        "geofenceRadiusMeters": radius,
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
        yield {
            "client": client,
            "headers_a": _login_hdr(client, "alice@tena.test"),
            "headers_b": _login_hdr(client, "bob@tenb.test"),
            "office_lat": office_lat,
            "office_lng": office_lng,
            "radius": radius,
        }
    app.dependency_overrides.clear()
    engine.dispose()


def test_office_inside_radius_accepted_and_server_verified(geofence_env):
    c, h = geofence_env["client"], geofence_env["headers_a"]
    lat = _offset_lat(geofence_env["office_lat"], 50)
    res = c.post(
        "/api/v1/attendance/punch-in",
        headers=h,
        json={
            "workDate": "2026-12-10",
            "workMode": "office",
            "location": {"latitude": lat, "longitude": geofence_env["office_lng"]},
        },
    )
    assert res.status_code == 201, res.text
    loc = res.json()["data"]["checkInLocation"]
    assert loc["inGeofence"] is True
    assert loc["geofence"]["verifiedBy"] == "server"
    assert loc["distanceMeters"] <= 200


def test_office_exactly_on_boundary_accepted(geofence_env):
    c, h = geofence_env["client"], geofence_env["headers_a"]
    lat = _offset_lat(geofence_env["office_lat"], 199.9)
    dist = haversine_distance_meters(
        lat, geofence_env["office_lng"], geofence_env["office_lat"], geofence_env["office_lng"]
    )
    assert dist <= geofence_env["radius"]
    res = c.post(
        "/api/v1/attendance/punch-in",
        headers=h,
        json={
            "workDate": "2026-12-11",
            "workMode": "office",
            "location": {"latitude": lat, "longitude": geofence_env["office_lng"]},
        },
    )
    assert res.status_code == 201, res.text


def test_office_outside_radius_rejected_even_with_spoofed_client_flag(geofence_env):
    c, h = geofence_env["client"], geofence_env["headers_a"]
    home_lat = _offset_lat(geofence_env["office_lat"], 1500)
    res = c.post(
        "/api/v1/attendance/punch-in",
        headers=h,
        json={
            "workDate": "2026-12-12",
            "workMode": "office",
            "location": {
                "latitude": home_lat,
                "longitude": geofence_env["office_lng"],
                "inGeofence": True,
                "isInsideOffice": True,
                "geofence": {"isInside": True, "distanceMeters": 5},
            },
        },
    )
    assert res.status_code == 403, res.text
    assert res.json()["code"] == "OUTSIDE_OFFICE_GEOFENCE"


def test_client_in_geofence_false_while_inside_overridden_by_server(geofence_env):
    c, h = geofence_env["client"], geofence_env["headers_a"]
    res = c.post(
        "/api/v1/attendance/punch-in",
        headers=h,
        json={
            "workDate": "2026-12-13",
            "workMode": "office",
            "location": {
                "latitude": geofence_env["office_lat"],
                "longitude": geofence_env["office_lng"],
                "inGeofence": False,
                "isInsideOffice": False,
            },
        },
    )
    assert res.status_code == 201, res.text
    loc = res.json()["data"]["checkInLocation"]
    assert loc["inGeofence"] is True
    assert loc["geofence"]["verifiedBy"] == "server"


def test_office_missing_coords_rejected(geofence_env):
    c, h = geofence_env["client"], geofence_env["headers_a"]
    res = c.post(
        "/api/v1/attendance/punch-in",
        headers=h,
        json={"workDate": "2026-12-14", "workMode": "office"},
    )
    assert res.status_code == 400, res.text
    assert res.json()["code"] == "GEOFENCE_COORDS_REQUIRED"


def test_office_invalid_coords_rejected(geofence_env):
    c, h = geofence_env["client"], geofence_env["headers_a"]
    res = c.post(
        "/api/v1/attendance/punch-in",
        headers=h,
        json={
            "workDate": "2026-12-15",
            "workMode": "office",
            "location": {"latitude": 120.0, "longitude": 78.3772},
        },
    )
    assert res.status_code == 400, res.text
    assert res.json()["code"] == "GEOFENCE_INVALID_COORDS"


def test_office_simulated_gps_rejected(geofence_env):
    c, h = geofence_env["client"], geofence_env["headers_a"]
    res = c.post(
        "/api/v1/attendance/punch-in",
        headers=h,
        json={
            "workDate": "2026-12-16",
            "workMode": "office",
            "location": {
                "latitude": geofence_env["office_lat"],
                "longitude": geofence_env["office_lng"],
                "isSimulated": True,
                "source": "simulated_gps",
            },
        },
    )
    assert res.status_code == 400, res.text
    assert res.json()["code"] == "GEOFENCE_SIMULATED_GPS"


def test_missing_tenant_office_config_fails_closed_and_no_cross_tenant_fallback(geofence_env):
    c, h_b = geofence_env["client"], geofence_env["headers_b"]
    res = c.post(
        "/api/v1/attendance/punch-in",
        headers=h_b,
        json={
            "workDate": "2026-12-17",
            "workMode": "office",
            "location": {
                "latitude": geofence_env["office_lat"],
                "longitude": geofence_env["office_lng"],
            },
        },
    )
    assert res.status_code == 503, res.text
    assert res.json()["code"] == "GEOFENCE_NOT_CONFIGURED"


def test_compat_hrms_attendance_enforces_geofence(geofence_env):
    c, h = geofence_env["client"], geofence_env["headers_a"]
    home_lat = _offset_lat(geofence_env["office_lat"], 2500)
    bad = c.post(
        "/api/hrms/attendance",
        headers=h,
        json={
            "workDate": "2026-12-18",
            "checkIn": "09:30:00",
            "workMode": "office",
            "location": {"latitude": home_lat, "longitude": geofence_env["office_lng"], "inGeofence": True},
        },
    )
    assert bad.status_code == 403, bad.text
    assert bad.json()["code"] == "OUTSIDE_OFFICE_GEOFENCE"

    good = c.post(
        "/api/hrms/attendance",
        headers=h,
        json={
            "workDate": "2026-12-18",
            "checkIn": "09:30:00",
            "workMode": "office",
            "location": {"latitude": geofence_env["office_lat"], "longitude": geofence_env["office_lng"]},
        },
    )
    assert good.status_code == 201, good.text
    assert good.json()["checkInLocation"]["inGeofence"] is True


def test_authorized_remote_work_mode_remains_functional(geofence_env):
    c, h = geofence_env["client"], geofence_env["headers_a"]
    res = c.post(
        "/api/v1/attendance/punch-in",
        headers=h,
        json={"workDate": "2026-12-19", "workMode": "remote"},
    )
    assert res.status_code == 201, res.text
