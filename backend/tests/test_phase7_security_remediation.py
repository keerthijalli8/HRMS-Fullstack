"""Phase 7 security regression tests for RPC-F1 through RPC-F5."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

os.environ["DATABASE_URL"] = ""
os.environ["NODE_ENV"] = "test"

from app.core.database import Base, get_db  # noqa: E402
from app.core.security import issue_onboarding_token  # noqa: E402
from app.main import create_app  # noqa: E402
from app.models.core import (  # noqa: E402
    DashboardState,
    JobApplicant,
    JobPosting,
    OnboardingCandidate,
    TenantRecord,
)
from app.routers.v1 import recruitment as rec_mod  # noqa: E402


@pytest.fixture()
def sec_env():
    rec_mod._career_apply_hits.clear()
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        execution_options={
            "schema_translate_map": {
                "core": None,
                "workforce": None,
                "payroll": None,
                "operations": None,
                "talent": None,
                "it_assets": None,
                "platform": None,
            }
        },
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    with TestingSession() as db:
        db.add(TenantRecord(id="TEN-A", name="Tenant A", domain="a.in", status="Active"))
        db.add(TenantRecord(id="TEN-B", name="Tenant B", domain="b.in", status="Active"))
        db.add(JobPosting(id="JOB-A", tenant_id="TEN-A", title="Dev A", department="Eng", status="OPEN"))
        db.add(JobPosting(id="JOB-B", tenant_id="TEN-B", title="Dev B", department="Eng", status="OPEN"))
        # Same email in both tenants with different phone/address
        db.add(JobApplicant(id="APP-A", job_id="JOB-A", tenant_id="TEN-A", full_name="Shared User", email="shared@x.in", phone="111-AAA", address="Addr A", role_title="Dev A"))
        db.add(JobApplicant(id="APP-B", job_id="JOB-B", tenant_id="TEN-B", full_name="Shared User", email="shared@x.in", phone="999-BBB", address="Addr B", role_title="Dev B"))
        db.add(OnboardingCandidate(
            id="ONB-A", tenant_id="TEN-A", name="Shared User", email="shared@x.in",
            role_title="Dev A", department="Eng", status="Offer Accepted",
            offer_json=json.dumps({"salary": "12,00,000"}),
        ))
        # Unscoped global DashboardState entry that must NEVER leak
        db.add(DashboardState(store_key="hrms_registered_users", value_text=json.dumps([
            {"id": "GHOST-1", "email": "ghost@global.in", "name": "Global Leak"}
        ])))
        db.commit()

    app = create_app()

    def _override():
        with TestingSession() as s:
            yield s

    app.dependency_overrides[get_db] = _override
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()
    rec_mod._career_apply_hits.clear()
    engine.dispose()


def test_rpc_f1_f2_f3_public_onboarding_scoping_and_no_ctc(sec_env: TestClient):
    tok = issue_onboarding_token("ONB-A", email="shared@x.in")
    res = sec_env.get(f"/api/v1/onboarding/public/ONB-A?token={tok}")
    assert res.status_code == 200, res.text
    data = res.json()["data"]
    # RPC-F2: Must get Tenant A's phone/address, NEVER Tenant B's
    assert data["phone"] == "111-AAA"
    assert data["address"] == "Addr A"
    # RPC-F3: Must NOT expose annualCTC publicly
    assert "annualCTC" not in data


def test_rpc_f1_onboarding_rejects_invalid_and_expired_token(sec_env: TestClient):
    assert sec_env.get("/api/v1/onboarding/public/ONB-A?token=bad.jwt.here").status_code == 401
    expired = issue_onboarding_token("ONB-A", email="shared@x.in", expires_days=-1)
    assert sec_env.get(f"/api/v1/onboarding/public/ONB-A?token={expired}").status_code == 401


def test_rpc_f5_global_dashboard_state_never_leaks_when_tenant_missing(sec_env: TestClient):
    tok = issue_onboarding_token("GHOST-1", email="ghost@global.in")
    res = sec_env.get(f"/api/v1/onboarding/public/GHOST-1?token={tok}")
    assert res.status_code == 404


def test_rpc_f4_careers_apply_rate_limiting_returns_429(sec_env: TestClient):
    # First 5 attempts for same job+email pass limit (1st creates, 2-5 return 409 duplicate)
    statuses = []
    for _ in range(6):
        r = sec_env.post("/api/v1/public/careers/apply", json={
            "jobId": "JOB-A",
            "fullName": "Rate Tester",
            "email": "ratelimit@example.com",
        })
        statuses.append(r.status_code)
    assert statuses[0] == 201
    assert 429 in statuses, f"Expected 429 in {statuses}"
