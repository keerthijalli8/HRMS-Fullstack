"""Isolated regression tests for AUD-P0-01: TENANT_ADMIN privilege escalation."""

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


@pytest.fixture(scope="module")
def tenant_admin_client():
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
            Employee(id="TA-1", name="Tenant Admin", work_email="ta@t1.in", department="Admin", designation="Tenant Admin", role="TENANT_ADMIN", organization_id="O1", is_active=1),
            Employee(id="HR-1", name="HR", work_email="hr@t1.in", department="HR", designation="HR Manager", role="HR", organization_id="O1", is_active=1),
            Employee(id="EMP-1", name="Worker", work_email="emp@t1.in", department="Engineering", designation="Dev", role="EMPLOYEE", organization_id="O1", is_active=1),
            UserAccount(id="u-adm", employee_id="ADM-1", email="adm@t1.in", password_hash=pw, role="ADMIN", is_locked=0),
            UserAccount(id="u-ta", employee_id="TA-1", email="ta@t1.in", password_hash=pw, role="TENANT_ADMIN", is_locked=0),
            UserAccount(id="u-hr", employee_id="HR-1", email="hr@t1.in", password_hash=pw, role="HR", is_locked=0),
            UserAccount(id="u-emp", employee_id="EMP-1", email="emp@t1.in", password_hash=pw, role="EMPLOYEE", is_locked=0),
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


def test_hr_cannot_create_tenant_admin(tenant_admin_client: TestClient):
    hr = _hdr(tenant_admin_client, "hr@t1.in")
    res = tenant_admin_client.post(
        "/api/v1/employees",
        headers=hr,
        json={
            "name": "Evil Admin",
            "workEmail": "evil@t1.in",
            "department": "HR",
            "designation": "Lead",
            "role": "TENANT_ADMIN",
            "sendCredentialsEmail": False,
        },
    )
    assert res.status_code == 403, res.text
    assert res.json().get("code") == "ADMIN_ROLE_REQUIRED"


def test_hr_cannot_promote_employee_to_tenant_admin(tenant_admin_client: TestClient):
    hr = _hdr(tenant_admin_client, "hr@t1.in")
    res = tenant_admin_client.patch(
        "/api/v1/employees/EMP-1",
        headers=hr,
        json={"role": "TENANT_ADMIN"},
    )
    assert res.status_code == 403, res.text
    assert res.json().get("code") == "ADMIN_ROLE_REQUIRED"


def test_hr_cannot_demote_existing_tenant_admin(tenant_admin_client: TestClient):
    hr = _hdr(tenant_admin_client, "hr@t1.in")
    res = tenant_admin_client.patch(
        "/api/v1/employees/TA-1",
        headers=hr,
        json={"role": "EMPLOYEE"},
    )
    assert res.status_code == 403, res.text
    assert res.json().get("code") == "ADMIN_ROLE_REQUIRED"


def test_hr_cannot_escalate_via_send_credentials(tenant_admin_client: TestClient):
    hr = _hdr(tenant_admin_client, "hr@t1.in")
    res = tenant_admin_client.post(
        "/api/v1/employees/EMP-1/send-credentials",
        headers=hr,
        json={"role": "TENANT_ADMIN"},
    )
    assert res.status_code == 403, res.text
    assert res.json().get("code") == "ADMIN_ROLE_REQUIRED"


def test_admin_can_assign_tenant_admin_and_hr_can_create_employee(tenant_admin_client: TestClient):
    adm = _hdr(tenant_admin_client, "adm@t1.in")
    res_ta = tenant_admin_client.post(
        "/api/v1/employees",
        headers=adm,
        json={
            "name": "Legit Tenant Admin",
            "workEmail": "legitta@t1.in",
            "department": "Admin",
            "designation": "Tenant Admin",
            "role": "TENANT_ADMIN",
            "sendCredentialsEmail": False,
        },
    )
    assert res_ta.status_code == 201, res_ta.text

    hr = _hdr(tenant_admin_client, "hr@t1.in")
    res_emp = tenant_admin_client.post(
        "/api/v1/employees",
        headers=hr,
        json={
            "name": "Normal Employee",
            "workEmail": "normal@t1.in",
            "department": "Engineering",
            "designation": "Engineer",
            "role": "EMPLOYEE",
            "sendCredentialsEmail": False,
        },
    )
    assert res_emp.status_code == 201, res_emp.text
