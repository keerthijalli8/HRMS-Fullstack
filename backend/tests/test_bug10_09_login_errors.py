"""Regression tests for BUG-10-09: Safe, explicit INVALID_CREDENTIALS login error response."""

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
def login_err_client():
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
            TenantRecord(id="TEN-LG", name="Login T1", domain="lg.test", status="Active"),
            Organization(id="ORG-LG", tenant_id="TEN-LG", name="Org LG", tagline="LG", domain="lg.test", status="ACTIVE"),
            Employee(id="EMP-LG", organization_id="ORG-LG", name="Alice LG", work_email="alice@lg.test", role="EMPLOYEE", department="Eng", designation="Dev", is_active=1),
            UserAccount(id="u-lg", employee_id="EMP-LG", email="alice@lg.test", password_hash=pw, role="EMPLOYEE", is_locked=0),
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


def test_wrong_password_and_unknown_user_return_identical_invalid_credentials(login_err_client):
    r_wrong_pw = login_err_client.post("/api/v1/auth/login", json={"identifier": "alice@lg.test", "password": "WrongPassword!"})
    r_unknown = login_err_client.post("/api/v1/auth/login", json={"identifier": "nobody@lg.test", "password": "WrongPassword!"})

    assert r_wrong_pw.status_code == 401
    assert r_unknown.status_code == 401
    assert r_wrong_pw.json()["code"] == "INVALID_CREDENTIALS"
    assert r_unknown.json()["code"] == "INVALID_CREDENTIALS"
    assert r_wrong_pw.json()["message"] == "Invalid email or password. Please try again."
    assert r_unknown.json()["message"] == r_wrong_pw.json()["message"]
