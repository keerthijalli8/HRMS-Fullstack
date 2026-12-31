"""Regression tests for SA-BUG-002: GET /api/v1/departments schema compatibility & legacy tenant_id=None rows."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base, get_db
from app.core.security import hash_pbkdf2_password
from app.main import create_app
from app.models.core import Department, Employee, Organization, TenantRecord, UserAccount


@pytest.fixture()
def dept_reg_client():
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
            TenantRecord(id="TEN-1", name="Tenant 1", domain="t1.in", status="Active"),
            TenantRecord(id="TEN-2", name="Tenant 2", domain="t2.in", status="Active"),
            Organization(id="ORG-1", tenant_id="TEN-1", name="Org 1", tagline="T1", domain="t1.in", status="ACTIVE"),
            Organization(id="ORG-2", tenant_id="TEN-2", name="Org 2", tagline="T2", domain="t2.in", status="ACTIVE"),
            Department(id="DEPT-LEG", tenant_id=None, organization_id="ORG-1", name="Engineering", code="ENG", status="Active"),
            Department(id="DEPT-OTHER", tenant_id="TEN-2", organization_id="ORG-2", name="Finance", code="FIN", status="Active"),
            Employee(id="HR-1", name="HR One", work_email="hr@t1.in", department="Engineering", designation="HR", role="HR", organization_id="ORG-1", is_active=1),
            UserAccount(id="usr-hr-1", employee_id="HR-1", email="hr@t1.in", password_hash=pw, role="HR", is_locked=0),
        ])
        s.commit()

    app = create_app()

    def override_get_db():
        with TestingSession() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()


def test_list_departments_includes_legacy_null_tenant_and_excludes_other_tenants(dept_reg_client: TestClient):
    c = dept_reg_client
    tok = c.post("/api/v1/auth/login", json={"identifier": "hr@t1.in", "password": "Pass@123"}).json()["accessToken"]
    res = c.get("/api/v1/departments", headers={"Authorization": f"Bearer {tok}"})
    assert res.status_code == 200, res.text
    rows = res.json()["data"]
    assert {r["id"] for r in rows} == {"DEPT-LEG"}
    assert "DEPT-OTHER" not in {r["id"] for r in rows}
    assert rows[0]["employeeCount"] == 1
    assert "location" in rows[0] and rows[0]["location"] is None
