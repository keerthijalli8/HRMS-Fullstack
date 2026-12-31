"""Regression tests for BUG-10-02: Sick Leave / Earned Leave working-day calculation & balance policy."""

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
from app.models.core import DashboardState, Employee, Holiday, Organization, TenantRecord, UserAccount


def _login_hdr(client: TestClient, email: str) -> dict[str, str]:
    res = client.post("/api/v1/auth/login", json={"identifier": email, "password": "Pass@123"})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['accessToken']}"}


@pytest.fixture(scope="module")
def leave_calc_env():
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
            TenantRecord(id="TEN-SL", name="Sick Leave Tenant", domain="sl.test", status="Active"),
            TenantRecord(id="TEN-ZERO", name="Zero Quota Tenant", domain="zero.test", status="Active"),
            Organization(id="ORG-SL", tenant_id="TEN-SL", name="Org SL", tagline="SL", domain="sl.test", status="ACTIVE"),
            Organization(id="ORG-ZERO", tenant_id="TEN-ZERO", name="Org Z", tagline="Z", domain="zero.test", status="ACTIVE"),
            Employee(id="EMP-SL", organization_id="ORG-SL", name="Priya SL", work_email="priya@sl.test", role="EMPLOYEE", department="Eng", designation="Dev", is_active=1),
            Employee(id="EMP-ZERO", organization_id="ORG-ZERO", name="Zero User", work_email="zero@zero.test", role="EMPLOYEE", department="Eng", designation="Dev", is_active=1),
            UserAccount(id="u-sl", employee_id="EMP-SL", email="priya@sl.test", password_hash=pw, role="EMPLOYEE", is_locked=0),
            UserAccount(id="u-zero", employee_id="EMP-ZERO", email="zero@zero.test", password_hash=pw, role="EMPLOYEE", is_locked=0),
            # Company holiday on Wednesday 2027-06-16 for TEN-SL
            Holiday(id="HOL-SL-1", title="Midweek Holiday", holiday_date="2027-06-16", category="Company", tenant_id="TEN-SL"),
            # TEN-SL policy has blank annual for Sick Leave -> must NOT silently zero out default quota
            DashboardState(
                store_key="TEN-SL::hrms-leave-policies",
                dashboard="shared",
                tenant_id="TEN-SL",
                value_text=json.dumps([
                    {"name": "Sick Leave", "annual": "", "status": "Active", "version": 2},
                ]),
                updated_by="ADMIN",
            ),
            # TEN-ZERO explicitly configures annual: 0 for Sick Leave -> must reject applications
            DashboardState(
                store_key="TEN-ZERO::hrms-leave-policies",
                dashboard="shared",
                tenant_id="TEN-ZERO",
                value_text=json.dumps([
                    {"name": "Sick Leave", "annual": 0, "status": "Active", "version": 2},
                ]),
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
            "priya": _login_hdr(client, "priya@sl.test"),
            "zero": _login_hdr(client, "zero@zero.test"),
        }
    app.dependency_overrides.clear()
    engine.dispose()


def test_sick_leave_blank_policy_preserves_default_quota_and_excludes_weekend(leave_calc_env):
    c, priya = leave_calc_env["client"], leave_calc_env["priya"]
    # 2027-06-11 (Fri) to 2027-06-14 (Mon) = 2 working days (Sat/Sun excluded)
    res = c.post(
        "/api/v1/leaves",
        headers=priya,
        json={
            "leaveType": "Sick Leave",
            "startDate": "2027-06-11",
            "endDate": "2027-06-14",
            "days": 2,
            "reason": "Fever recovery",
        },
    )
    assert res.status_code == 201, res.text
    assert res.json()["data"]["days"] == 2.0


def test_earned_leave_excludes_holiday_and_recomputes_tampered_days(leave_calc_env):
    c, priya = leave_calc_env["client"], leave_calc_env["priya"]
    # 2027-06-15 (Tue) to 2027-06-17 (Thu); 2027-06-16 is a holiday -> 2 working days
    # Client tampers days=1 -> server must authoritatively store 2.0
    res = c.post(
        "/api/v1/leaves",
        headers=priya,
        json={
            "leaveType": "Earned Leave",
            "startDate": "2027-06-15",
            "endDate": "2027-06-17",
            "days": 1,
            "reason": "Family event",
        },
    )
    assert res.status_code == 201, res.text
    assert res.json()["data"]["days"] == 2.0


def test_weekend_only_leave_rejected(leave_calc_env):
    c, priya = leave_calc_env["client"], leave_calc_env["priya"]
    # 2027-06-19 (Sat) to 2027-06-20 (Sun)
    res = c.post(
        "/api/v1/leaves",
        headers=priya,
        json={
            "leaveType": "Sick Leave",
            "startDate": "2027-06-19",
            "endDate": "2027-06-20",
            "days": 2,
            "reason": "Weekend",
        },
    )
    assert res.status_code == 400, res.text
    assert res.json()["code"] == "NO_WORKING_DAYS"


def test_half_day_sick_leave_accepted(leave_calc_env):
    c, priya = leave_calc_env["client"], leave_calc_env["priya"]
    res = c.post(
        "/api/v1/leaves",
        headers=priya,
        json={
            "leaveType": "Sick Leave",
            "startDate": "2027-06-21",
            "endDate": "2027-06-21",
            "days": 0.5,
            "reason": "Doctor visit",
        },
    )
    assert res.status_code == 201, res.text
    assert res.json()["data"]["days"] == 0.5


def test_explicit_zero_quota_policy_rejects_application(leave_calc_env):
    c, zero = leave_calc_env["client"], leave_calc_env["zero"]
    res = c.post(
        "/api/v1/leaves",
        headers=zero,
        json={
            "leaveType": "Sick Leave",
            "startDate": "2027-06-22",
            "endDate": "2027-06-22",
            "days": 1,
            "reason": "Unwell",
        },
    )
    assert res.status_code == 400, res.text
    assert res.json()["code"] == "INSUFFICIENT_LEAVE_BALANCE"
