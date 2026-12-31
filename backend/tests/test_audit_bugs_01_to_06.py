"""Isolated regression tests for BUG-01 through BUG-06 (in-memory SQLite only)."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base, get_db
from app.core.security import hash_pbkdf2_password
from app.main import create_app
from app.models.core import Department, Employee, Organization, SubscriptionPlan, TenantRecord, UserAccount


@pytest.fixture()
def audit_client():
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
            Department(id="DEPT-1", name="Engineering", code="ENG", tenant_id="T1", organization_id="O1"),
            SubscriptionPlan(id="PLN-1", name="Starter", tier="Starter", price=100),
            SubscriptionPlan(id="PLN-2", name="Growth", tier="Growth", price=200),
            Employee(id="SA-1", name="Super Admin", work_email="sa@t1.in", department="Platform", designation="SA", role="SUPER_ADMIN", organization_id="O1", is_active=1),
            Employee(id="ADM-1", name="Admin", work_email="adm@t1.in", department="Admin", designation="Admin", role="ADMIN", organization_id="O1", is_active=1),
            Employee(id="HR-1", name="HR", work_email="hr@t1.in", department="HR", designation="HR", role="HR", organization_id="O1", is_active=1),
            Employee(id="EMP-1", name="Emp", work_email="emp@t1.in", department="Engineering", designation="Dev", role="EMPLOYEE", organization_id="O1", is_active=1),
            UserAccount(id="u-sa", employee_id="SA-1", email="sa@t1.in", password_hash=pw, role="SUPER_ADMIN", is_locked=0),
            UserAccount(id="u-adm", employee_id="ADM-1", email="adm@t1.in", password_hash=pw, role="ADMIN", is_locked=0),
            UserAccount(id="u-hr", employee_id="HR-1", email="hr@t1.in", password_hash=pw, role="HR", is_locked=0),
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


def test_bug01_restriction_patch_empty_body_returns_422(audit_client: TestClient):
    adm = _hdr(audit_client, "adm@t1.in")
    res = audit_client.patch("/api/admin/restrictions/1", headers=adm, json={})
    assert res.status_code == 422, res.text
    assert res.json()["code"] == "VALIDATION_ERROR"
    assert "at least one field" in res.json()["message"].lower()


def test_bug02_suspend_invalid_date_range_returns_422(audit_client: TestClient):
    adm = _hdr(audit_client, "adm@t1.in")
    today = date.today()
    res = audit_client.post(
        "/api/admin/employees/EMP-1/suspend",
        headers=adm,
        json={
            "start_date": (today + timedelta(days=5)).isoformat(),
            "end_date": (today + timedelta(days=2)).isoformat(),
            "reason": "Testing invalid date range behavior",
        },
    )
    assert res.status_code == 422, res.text
    assert res.json()["code"] == "VALIDATION_ERROR"
    assert "end_date" in res.json()["message"].lower()


def test_bug03_terminate_past_date_without_backdate_returns_422(audit_client: TestClient):
    adm = _hdr(audit_client, "adm@t1.in")
    today = date.today()
    res = audit_client.post(
        "/api/admin/employees/EMP-1/terminate",
        headers=adm,
        json={
            "last_working_date": (today - timedelta(days=5)).isoformat(),
            "termination_type": "RESIGNATION",
            "reason": "Testing past termination date behavior",
        },
    )
    assert res.status_code == 422, res.text
    assert res.json()["code"] == "VALIDATION_ERROR"
    assert "last_working_date" in res.json()["message"].lower()


def test_bug04_departments_malformed_json_returns_400(audit_client: TestClient):
    hr = _hdr(audit_client, "hr@t1.in")
    res_post = audit_client.post(
        "/api/hrms/departments",
        headers={**hr, "Content-Type": "application/json"},
        content="{",
    )
    assert res_post.status_code == 400, res_post.text
    assert res_post.json()["message"] == "Invalid JSON request body."

    res_patch = audit_client.patch(
        "/api/hrms/departments/DEPT-1",
        headers={**hr, "Content-Type": "application/json"},
        content="{",
    )
    assert res_patch.status_code == 400, res_patch.text
    assert res_patch.json()["message"] == "Invalid JSON request body."


def test_bug05_plan_update_duplicate_name_returns_409_and_self_update_succeeds(audit_client: TestClient):
    sa = _hdr(audit_client, "sa@t1.in")
    dup = audit_client.put(
        "/api/v1/platform/plans/PLN-2",
        headers=sa,
        json={"name": "Starter", "tier": "Growth", "price": 200},
    )
    assert dup.status_code == 409, dup.text
    assert "already exists" in dup.json()["message"].lower()

    # Case-insensitive duplicate check
    dup_ci = audit_client.put(
        "/api/v1/platform/plans/PLN-2",
        headers=sa,
        json={"name": "starter", "tier": "Growth", "price": 200},
    )
    assert dup_ci.status_code == 409, dup_ci.text

    # Updating a plan without changing its own name remains valid
    same = audit_client.put(
        "/api/v1/platform/plans/PLN-2",
        headers=sa,
        json={"name": "Growth", "tier": "Growth", "price": 250},
    )
    assert same.status_code == 200, same.text
    assert same.json()["data"]["price"] == 250.0


def test_bug06_department_duplicate_code_returns_409_without_raw_db_error(audit_client: TestClient):
    hr = _hdr(audit_client, "hr@t1.in")
    res = audit_client.post(
        "/api/hrms/departments",
        headers=hr,
        json={"name": "Engineering Two", "code": "ENG"},
    )
    assert res.status_code == 409, res.text
    msg = res.json()["message"]
    assert msg == "A department with this name or code already exists."
    assert "UNIQUE constraint" not in res.text
    assert "IntegrityError" not in res.text
    assert "departments.code" not in res.text

    # Valid unique department still creates cleanly
    ok = audit_client.post(
        "/api/hrms/departments",
        headers=hr,
        json={"name": "Operations", "code": "OPS"},
    )
    assert ok.status_code == 201, ok.text


def test_bug07_create_employee_malformed_json_and_duplicate_no_raw_db_error(audit_client: TestClient):
    hr = _hdr(audit_client, "hr@t1.in")
    bad = audit_client.post(
        "/api/hrms/employees",
        headers={**hr, "Content-Type": "application/json"},
        content="{",
    )
    assert bad.status_code == 400, bad.text
    assert bad.json()["message"] == "Invalid JSON request body."

    dup = audit_client.post(
        "/api/hrms/employees",
        headers=hr,
        json={
            "id": "EMP-1",
            "name": "Duplicate Emp",
            "workEmail": "emp@t1.in",
            "department": "Engineering",
            "designation": "Dev",
        },
    )
    assert dup.status_code == 409, dup.text
    assert dup.json()["message"] == "An employee with this ID or email already exists."
    assert "UNIQUE constraint" not in dup.text
    assert "IntegrityError" not in dup.text
