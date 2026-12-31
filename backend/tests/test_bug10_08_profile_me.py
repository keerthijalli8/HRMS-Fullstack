"""Regression tests for BUG-10-08: /api/v1/auth/me profile endpoint auth and schema."""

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
def profile_client():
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
            TenantRecord(id="TEN-PR", name="Profile T1", domain="pr.test", status="Active"),
            Organization(id="ORG-PR", tenant_id="TEN-PR", name="Org PR", tagline="PR", domain="pr.test", status="ACTIVE"),
            Employee(id="EMP-PR", organization_id="ORG-PR", name="Alice PR", work_email="alice@pr.test", role="EMPLOYEE", department="Eng", designation="Dev", is_active=1),
            UserAccount(id="u-pr", employee_id="EMP-PR", email="alice@pr.test", password_hash=pw, role="EMPLOYEE", is_locked=0),
        ])
        db.commit()

    app = create_app()

    def _override_get_db():
        with TestingSession() as s:
            yield s

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client
    app.dependency_overrides.clear()
    engine.dispose()


def test_me_requires_auth_and_returns_expected_profile_shape(profile_client):
    assert profile_client.get("/api/v1/auth/me").status_code == 401

    login = profile_client.post("/api/v1/auth/login", json={"identifier": "alice@pr.test", "password": "Pass@123"})
    assert login.status_code == 200, login.text
    hdr = {"Authorization": f"Bearer {login.json()['accessToken']}"}

    me = profile_client.get("/api/v1/auth/me", headers=hdr)
    assert me.status_code == 200, me.text
    body = me.json()
    assert body["success"] is True
    assert body["user"]["employeeId"] == "EMP-PR"
    assert body["user"]["email"] == "alice@pr.test"
