"""Isolated regression tests for AUD-P0-03 (ORM/schema mismatches) and AUD-P0-04 (Alembic metadata/revisions)."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi.testclient import TestClient
from sqlalchemy import UniqueConstraint, create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base, get_db
from app.core.security import hash_pbkdf2_password
from app.main import create_app
from app.models.core import Announcement, Department, Employee, Holiday, ItAsset, Organization, TenantRecord, UserAccount


def _no_duplicate_class_attrs(model_cls: type) -> list[str]:
    """Ensure no ORM class defines the same annotated attribute twice in source."""
    import inspect

    source = inspect.getsource(model_cls)
    tree = ast.parse(source)
    cls_node = next(n for n in tree.body if isinstance(n, ast.ClassDef))
    seen: set[str] = set()
    dupes: list[str] = []
    for stmt in cls_node.body:
        if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
            name = stmt.target.id
            if name in seen:
                dupes.append(name)
            seen.add(name)
    return dupes


def test_aud_p0_03_no_duplicate_tenant_id_on_announcement_and_holiday():
    assert _no_duplicate_class_attrs(Announcement) == []
    assert _no_duplicate_class_attrs(Holiday) == []
    assert "tenant_id" in Announcement.__table__.columns
    assert "tenant_id" in Holiday.__table__.columns


def test_aud_p0_03_department_has_location_column():
    assert "location" in Department.__table__.columns
    assert Department.__table__.columns["location"].nullable is True


def test_aud_p0_03_it_asset_tag_uniqueness_is_tenant_scoped():
    col = ItAsset.__table__.columns["asset_tag"]
    assert not col.unique, "asset_tag must not be globally unique across tenants"
    uqs = [
        tuple(c.name for c in constraint.columns)
        for constraint in ItAsset.__table__.constraints
        if isinstance(constraint, UniqueConstraint)
    ]
    assert ("tenant_id", "asset_tag") in uqs


@pytest.fixture(scope="module")
def multi_tenant_client():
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
            UserAccount(id="u-adm1", employee_id="ADM-1", email="adm1@t1.in", password_hash=pw, role="ADMIN", is_locked=0),
            UserAccount(id="u-adm2", employee_id="ADM-2", email="adm2@t2.in", password_hash=pw, role="ADMIN", is_locked=0),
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


def test_aud_p0_03_department_location_persists_on_create_and_update(multi_tenant_client: TestClient):
    adm1 = _hdr(multi_tenant_client, "adm1@t1.in")
    created = multi_tenant_client.post(
        "/api/v1/departments",
        headers=adm1,
        json={"name": "Platform", "code": "PLT", "location": "Hyderabad"},
    )
    assert created.status_code == 201, created.text
    assert created.json()["data"]["location"] == "Hyderabad"
    dept_id = created.json()["id"]

    updated = multi_tenant_client.patch(
        f"/api/v1/departments/{dept_id}",
        headers=adm1,
        json={"location": "Bengaluru"},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["data"]["location"] == "Bengaluru"


def test_aud_p0_03_it_asset_tag_allowed_across_tenants_blocked_within_tenant(multi_tenant_client: TestClient):
    adm1 = _hdr(multi_tenant_client, "adm1@t1.in")
    adm2 = _hdr(multi_tenant_client, "adm2@t2.in")

    r1 = multi_tenant_client.post(
        "/api/v1/it/assets",
        headers=adm1,
        json={"assetTag": "LAP-001", "name": "MacBook T1"},
    )
    assert r1.status_code == 201, r1.text

    # Same tenant duplicate -> clean 409 (no raw exc.orig)
    r_dup = multi_tenant_client.post(
        "/api/v1/it/assets",
        headers=adm1,
        json={"assetTag": "LAP-001", "name": "Duplicate T1"},
    )
    assert r_dup.status_code == 409, r_dup.text
    assert r_dup.json()["message"] == "Asset tag already exists in your organization."

    # Different tenant same asset tag -> allowed!
    r2 = multi_tenant_client.post(
        "/api/v1/it/assets",
        headers=adm2,
        json={"assetTag": "LAP-001", "name": "MacBook T2"},
    )
    assert r2.status_code == 201, r2.text

    # Updating another asset in T1 to an existing tag in T1 -> clean 409
    r3 = multi_tenant_client.post(
        "/api/v1/it/assets",
        headers=adm1,
        json={"assetTag": "LAP-002", "name": "Second T1"},
    )
    assert r3.status_code == 201, r3.text
    r_upd_dup = multi_tenant_client.patch(
        f"/api/v1/it/assets/{r3.json()['id']}",
        headers=adm1,
        json={"assetTag": "LAP-001"},
    )
    assert r_upd_dup.status_code == 409, r_upd_dup.text
    assert r_upd_dup.json()["message"] == "Asset tag already exists in your organization."


def test_aud_p0_04_alembic_revision_chain_single_head():
    backend_dir = Path(__file__).resolve().parents[1]
    cfg = Config(str(backend_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_dir / "alembic"))
    script = ScriptDirectory.from_config(cfg)
    heads = script.get_heads()
    assert heads == ["20261231_02"], f"Expected single head 20261231_02, got {heads}"
    revisions = [r.revision for r in script.walk_revisions()]
    assert "20261228_02" in revisions
    assert "20261211_01" in revisions


def test_aud_p0_04_migration_scripts_use_correct_schemas_and_tables():
    versions_dir = Path(__file__).resolve().parents[1] / "alembic" / "versions"

    m_restr = (versions_dir / "20261211_01_employee_restrictions.py").read_text(encoding="utf-8")
    assert 'schema="core"' in m_restr
    assert 'with_variant(sa.Integer(), "sqlite")' in m_restr

    m_lic = (versions_dir / "20261215_01_license_subscription_system.py").read_text(encoding="utf-8")
    assert 'schema="platform"' in m_lic
    assert 'schema="core"' in m_lic
    assert "platform.subscription_plans.id" in m_lic
    assert "platform.company_licenses.id" in m_lic
    assert "core.organization_subscriptions.id" in m_lic

    m_sa = (versions_dir / "20261218_01_remove_super_admin_role.py").read_text(encoding="utf-8")
    assert "user_accounts" not in m_sa
    assert "users" in m_sa

    m_ten = (versions_dir / "20261223_01_tenant_isolation_columns.py").read_text(encoding="utf-8")
    assert '(None, "' not in m_ten
    assert '("operations", "dashboard_state")' in m_ten
    assert '("platform", "organization_integrations")' in m_ten
