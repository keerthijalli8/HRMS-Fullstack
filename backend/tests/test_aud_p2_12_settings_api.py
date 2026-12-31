"""End-to-end API & migration tests for Batch 7.1 (AUD-P2-12 Settings persistence & AUD-P2-14 constraint migration)."""

from __future__ import annotations

from pathlib import Path

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base, get_db
from app.core.security import hash_pbkdf2_password
from app.main import create_app
from app.models.core import Employee, Organization, TenantRecord, UserAccount


@pytest.fixture(scope="module")
def b71_client():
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
            TenantRecord(id="T2", name="Tenant 2", domain="t2.in", status="Active"),
            Organization(id="O1", tenant_id="T1", name="Org 1", tagline="T1", domain="t1.in", status="ACTIVE"),
            Organization(id="O2", tenant_id="T2", name="Org 2", tagline="T2", domain="t2.in", status="ACTIVE"),
            Employee(id="ADM-1", name="Admin 1", work_email="adm1@t1.in", department="Admin", designation="Admin", role="ADMIN", organization_id="O1", is_active=1),
            Employee(id="ADM-2", name="Admin 2", work_email="adm2@t2.in", department="Admin", designation="Admin", role="ADMIN", organization_id="O2", is_active=1),
            Employee(id="HR-1", name="HR 1", work_email="hr1@t1.in", department="HR", designation="HR", role="HR", organization_id="O1", is_active=1),
            Employee(id="EMP-1", name="Emp 1", work_email="emp1@t1.in", department="Eng", designation="Dev", role="EMPLOYEE", organization_id="O1", is_active=1),
            UserAccount(id="u-adm1", employee_id="ADM-1", email="adm1@t1.in", password_hash=pw, role="ADMIN", is_locked=0),
            UserAccount(id="u-adm2", employee_id="ADM-2", email="adm2@t2.in", password_hash=pw, role="ADMIN", is_locked=0),
            UserAccount(id="u-hr1", employee_id="HR-1", email="hr1@t1.in", password_hash=pw, role="HR", is_locked=0),
            UserAccount(id="u-emp1", employee_id="EMP-1", email="emp1@t1.in", password_hash=pw, role="EMPLOYEE", is_locked=0),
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


def test_aud_p2_12_admin_settings_api_rbac_isolation_persistence_and_validation(b71_client: TestClient):
    adm1 = _hdr(b71_client, "adm1@t1.in")
    adm2 = _hdr(b71_client, "adm2@t2.in")
    hr1 = _hdr(b71_client, "hr1@t1.in")
    emp1 = _hdr(b71_client, "emp1@t1.in")

    # Initially not set -> 404
    assert b71_client.get("/api/state/hrms-admin-settings", headers=adm1).status_code == 404

    # Unauthorized roles rejected
    assert b71_client.put("/api/state/hrms-admin-settings", headers=emp1, json={"value": {"company": {"name": "X"}}}).status_code == 403
    assert b71_client.get("/api/state/hrms-admin-settings", headers=emp1).status_code == 403
    assert b71_client.put("/api/state/hrms-admin-settings", headers=hr1, json={"value": {"company": {"name": "X"}}}).status_code == 403

    # Invalid Leave Policy numeric values rejected with HTTP 400
    assert b71_client.put(
        "/api/state/hrms-admin-settings",
        headers=adm1,
        json={"value": {"policies": {"casual": "-5", "sick": "10"}}},
    ).status_code == 400
    assert b71_client.put(
        "/api/state/hrms-admin-settings",
        headers=adm1,
        json={"value": {"policies": {"casual": "abc"}}},
    ).status_code == 400

    # ADMIN saves settings -> persisted & readable by same-tenant ADMIN & HR
    payload_v1 = {
        "company": {"name": "Acme Corp", "email": "hr@acme.in"},
        "policies": {"casual": "12", "sick": "10", "earned": "15", "notice": "30"},
        "notifications": {"leave": True, "payroll": True},
    }
    assert b71_client.put("/api/state/hrms-admin-settings", headers=adm1, json={"value": payload_v1}).status_code == 200
    got_adm = b71_client.get("/api/state/hrms-admin-settings", headers=adm1)
    assert got_adm.status_code == 200
    assert got_adm.json()["value"]["company"]["name"] == "Acme Corp"
    assert b71_client.get("/api/state/hrms-admin-settings", headers=hr1).status_code == 200

    # Tenant 2 ADMIN cannot see Tenant 1 settings
    assert b71_client.get("/api/state/hrms-admin-settings", headers=adm2).status_code == 404

    # Subsequent PUT updates persisted values
    payload_v2 = {**payload_v1, "company": {"name": "Acme Updated", "email": "ops@acme.in"}}
    assert b71_client.put("/api/state/hrms-admin-settings", headers=adm1, json={"value": payload_v2}).status_code == 200
    got_v2 = b71_client.get("/api/state/hrms-admin-settings", headers=adm1)
    assert got_v2.json()["value"]["company"]["name"] == "Acme Updated"


def test_aud_p2_14_alembic_head_includes_exclusion_constraint_migration():
    backend_dir = Path(__file__).resolve().parents[1]
    cfg = Config(str(backend_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_dir / "alembic"))
    script = ScriptDirectory.from_config(cfg)
    assert script.get_heads() == ["20261231_02"]
    mig_text = (backend_dir / "alembic" / "versions" / "20261231_02_ensure_suspension_excl_constraint.py").read_text(encoding="utf-8")
    assert "excl_no_overlapping_active_suspension" in mig_text
    assert "core.employee_restrictions" in mig_text
    assert 'if bind.dialect.name == "postgresql":' in mig_text
