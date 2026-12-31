"""Parameterized regression tests for BUG-08: safe JSON object parsing across compat routers."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base, get_db
from app.core.security import hash_pbkdf2_password
from app.main import create_app
from app.models.core import Department, Employee, LeaveRequest, Organization, TenantRecord, UserAccount


@pytest.fixture(scope="module")
def bug08_client():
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
            Employee(id="ADM-1", name="Admin", work_email="adm@t1.in", department="Admin", designation="Admin", role="ADMIN", organization_id="O1", is_active=1),
            Employee(id="HR-1", name="HR", work_email="hr@t1.in", department="HR", designation="HR", role="HR", organization_id="O1", is_active=1),
            Employee(id="EMP-1", name="Emp", work_email="emp@t1.in", department="Engineering", designation="Dev", role="EMPLOYEE", organization_id="O1", is_active=1),
            LeaveRequest(id="LV-1", employee_id="EMP-1", leave_type="Casual", start_date="2026-12-20", end_date="2026-12-21", days=2, status="Pending"),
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
    return {"Authorization": f"Bearer {res.json()['accessToken']}", "Content-Type": "application/json"}


MALFORMED_CASES = [
    ("POST", "/api/hrms/employees", "hr@t1.in"),
    ("POST", "/api/hrms/suspensions", "adm@t1.in"),
    ("POST", "/api/hrms/departments", "hr@t1.in"),
    ("PATCH", "/api/hrms/departments/DEPT-1", "hr@t1.in"),
    ("POST", "/api/hrms/attendance", "hr@t1.in"),
    ("POST", "/api/hrms/leaves", "hr@t1.in"),
    ("PATCH", "/api/hrms/leaves/LV-1", "hr@t1.in"),
    ("POST", "/api/hrms/announcements", "hr@t1.in"),
    ("POST", "/api/hrms/holidays", "hr@t1.in"),
    ("POST", "/api/state/bulk", "hr@t1.in"),
    ("PUT", "/api/state/hr_test_key", "hr@t1.in"),
]


@pytest.mark.parametrize("method,path,email", MALFORMED_CASES)
@pytest.mark.parametrize("payload", ["{", "[]", '"string"', "123", "null"])
def test_bug08_malformed_or_non_object_json_returns_400(bug08_client: TestClient, method: str, path: str, email: str, payload: str):
    hdr = _hdr(bug08_client, email)
    res = bug08_client.request(method, path, headers=hdr, content=payload)
    assert res.status_code == 400, f"{method} {path} with {payload!r} -> {res.status_code}: {res.text}"
    assert res.json()["message"] == "Invalid JSON request body."
    assert "Traceback" not in res.text
    assert "JSONDecodeError" not in res.text


def test_bug08_valid_state_put_and_bulk_still_work(bug08_client: TestClient):
    hr = _hdr(bug08_client, "hr@t1.in")
    # Unlisted shared key must remain RBAC-protected (403)
    denied = bug08_client.put("/api/state/hr_test_key", headers=hr, json={"value": {"ok": True}})
    assert denied.status_code == 403, denied.text
    bulk_res = bug08_client.post("/api/state/bulk", headers=hr, json={"entries": {"hr_test_key_2": "hello"}})
    assert bulk_res.status_code == 200, bulk_res.text
