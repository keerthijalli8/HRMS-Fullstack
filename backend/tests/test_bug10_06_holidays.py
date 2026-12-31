"""Regression tests for BUG-10-06: Holiday Calendar year filter, duplicate guard, RBAC, and tenant isolation."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base, get_db
from app.core.security import hash_pbkdf2_password
from app.main import create_app
from app.models.core import Employee, Holiday, Organization, TenantRecord, UserAccount


def _login_hdr(client: TestClient, email: str) -> dict[str, str]:
    res = client.post("/api/v1/auth/login", json={"identifier": email, "password": "Pass@123"})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['accessToken']}"}


@pytest.fixture(scope="module")
def holiday_env():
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
            TenantRecord(id="TEN-H1", name="Holiday T1", domain="h1.test", status="Active"),
            TenantRecord(id="TEN-H2", name="Holiday T2", domain="h2.test", status="Active"),
            Organization(id="ORG-H1", tenant_id="TEN-H1", name="Org H1", tagline="H1", domain="h1.test", status="ACTIVE"),
            Organization(id="ORG-H2", tenant_id="TEN-H2", name="Org H2", tagline="H2", domain="h2.test", status="ACTIVE"),
            Employee(id="HR-H1", organization_id="ORG-H1", name="HR H1", work_email="hr@h1.test", role="HR", department="HR", designation="HR", is_active=1),
            Employee(id="EMP-H1", organization_id="ORG-H1", name="Emp H1", work_email="emp@h1.test", role="EMPLOYEE", department="Eng", designation="Dev", is_active=1),
            Employee(id="HR-H2", organization_id="ORG-H2", name="HR H2", work_email="hr@h2.test", role="HR", department="HR", designation="HR", is_active=1),
            UserAccount(id="u-hr-h1", employee_id="HR-H1", email="hr@h1.test", password_hash=pw, role="HR", is_locked=0),
            UserAccount(id="u-emp-h1", employee_id="EMP-H1", email="emp@h1.test", password_hash=pw, role="EMPLOYEE", is_locked=0),
            UserAccount(id="u-hr-h2", employee_id="HR-H2", email="hr@h2.test", password_hash=pw, role="HR", is_locked=0),
            Holiday(id="HOL-2026", title="Republic Day", holiday_date="2026-01-26", category="Public", tenant_id="TEN-H1"),
            Holiday(id="HOL-2027", title="Republic Day", holiday_date="2027-01-26", category="Public", tenant_id="TEN-H1"),
            Holiday(id="HOL-T2", title="Tenant 2 Day", holiday_date="2026-05-01", category="Company", tenant_id="TEN-H2"),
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
            "hr1": _login_hdr(client, "hr@h1.test"),
            "emp1": _login_hdr(client, "emp@h1.test"),
            "hr2": _login_hdr(client, "hr@h2.test"),
        }
    app.dependency_overrides.clear()
    engine.dispose()


def test_list_holidays_year_filter_and_tenant_isolation(holiday_env):
    c, emp1, hr2 = holiday_env["client"], holiday_env["emp1"], holiday_env["hr2"]
    r26 = c.get("/api/v1/holidays?year=2026", headers=emp1)
    assert r26.status_code == 200
    assert [h["id"] for h in r26.json()["data"]] == ["HOL-2026"]

    r27 = c.get("/api/v1/holidays?year=2027", headers=emp1)
    assert r27.status_code == 200
    assert [h["id"] for h in r27.json()["data"]] == ["HOL-2027"]

    # Tenant 2 sees only its own holiday
    rt2 = c.get("/api/v1/holidays", headers=hr2)
    assert rt2.status_code == 200
    assert [h["id"] for h in rt2.json()["data"]] == ["HOL-T2"]


def test_employee_cannot_create_update_or_delete_holidays(holiday_env):
    c, emp1 = holiday_env["client"], holiday_env["emp1"]
    assert c.post("/api/v1/holidays", headers=emp1, json={"title": "X", "holidayDate": "2026-12-25"}).status_code == 403
    assert c.patch("/api/v1/holidays/HOL-2026", headers=emp1, json={"title": "Nope"}).status_code == 403
    assert c.delete("/api/v1/holidays/HOL-2026", headers=emp1).status_code == 403


def test_create_duplicate_and_update_duplicate_rejected(holiday_env):
    c, hr1 = holiday_env["client"], holiday_env["hr1"]
    # Invalid date
    assert c.post("/api/v1/holidays", headers=hr1, json={"title": "Bad", "holidayDate": "26-01-2026"}).status_code == 400
    # Duplicate on create
    dup_create = c.post("/api/v1/holidays", headers=hr1, json={"title": "Republic Day", "holidayDate": "2026-01-26"})
    assert dup_create.status_code == 409
    # Duplicate on update
    dup_patch = c.patch("/api/v1/holidays/HOL-2027", headers=hr1, json={"holidayDate": "2026-01-26"})
    assert dup_patch.status_code == 409


def test_cross_tenant_update_and_delete_rejected(holiday_env):
    c, hr2 = holiday_env["client"], holiday_env["hr2"]
    assert c.patch("/api/v1/holidays/HOL-2026", headers=hr2, json={"title": "Hack"}).status_code == 404
    assert c.delete("/api/v1/holidays/HOL-2026", headers=hr2).status_code == 404
