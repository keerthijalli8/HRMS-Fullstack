"""Isolated regression tests for AUD-P1-11 through AUD-P1-14 (+ shared_state theme key)."""

from __future__ import annotations

import hashlib
import hmac
import json
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import settings
from app.core.database import Base, get_db
from app.core.security import hash_pbkdf2_password
from app.main import create_app
from app.models.core import (
    BonusBatch,
    CompanyLicense,
    Employee,
    LeaveRequest,
    Organization,
    OrganizationSubscription,
    Reimbursement,
    SubscriptionPayment,
    SubscriptionPlan,
    TenantRecord,
    UserAccount,
)
from app.services.shared_state import can_read, can_write, storage_key


@pytest.fixture(scope="module")
def p1b3_env():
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
    future_exp = (datetime.now(timezone.utc).date() + timedelta(days=365)).isoformat()
    with TestingSession() as s:
        s.add_all([
            TenantRecord(id="T1", name="Tenant 1", domain="t1.in", status="Active"),
            TenantRecord(id="T2", name="Tenant 2", domain="t2.in", status="Active"),
            Organization(id="O1", tenant_id="T1", name="Org 1", tagline="T1", domain="t1.in", status="ACTIVE"),
            Organization(id="O2", tenant_id="T2", name="Org 2", tagline="T2", domain="t2.in", status="ACTIVE"),
            Employee(id="SA-1", name="Super Admin", work_email="sa@platform.in", department="Platform", designation="SA", role="SUPER_ADMIN", organization_id=None, is_active=1),
            Employee(id="ADM-1", name="Admin 1", work_email="adm1@t1.in", department="Admin", designation="Admin", role="ADMIN", organization_id="O1", is_active=1),
            Employee(id="ADM-2", name="Admin 2", work_email="adm2@t2.in", department="Admin", designation="Admin", role="ADMIN", organization_id="O2", is_active=1),
            Employee(id="HR-1", name="HR 1", work_email="hr1@t1.in", department="HR", designation="HR", role="HR", organization_id="O1", is_active=1),
            Employee(id="MGR-1", name="Mgr 1", work_email="mgr1@t1.in", department="Engineering", designation="Mgr", role="MANAGER", organization_id="O1", is_active=1),
            Employee(id="EMP-1", name="Emp 1", work_email="emp1@t1.in", department="Engineering", designation="Dev", role="EMPLOYEE", organization_id="O1", is_active=1),
            Employee(id="EMP-BAL", name="Emp Bal", work_email="empbal@t1.in", department="Engineering", designation="Dev", role="EMPLOYEE", organization_id="O1", is_active=1),
            UserAccount(id="u-sa1", employee_id="SA-1", email="sa@platform.in", password_hash=pw, role="SUPER_ADMIN", is_locked=0),
            UserAccount(id="u-adm1", employee_id="ADM-1", email="adm1@t1.in", password_hash=pw, role="ADMIN", is_locked=0),
            UserAccount(id="u-adm2", employee_id="ADM-2", email="adm2@t2.in", password_hash=pw, role="ADMIN", is_locked=0),
            UserAccount(id="u-hr1", employee_id="HR-1", email="hr1@t1.in", password_hash=pw, role="HR", is_locked=0),
            UserAccount(id="u-mgr1", employee_id="MGR-1", email="mgr1@t1.in", password_hash=pw, role="MANAGER", is_locked=0),
            UserAccount(id="u-emp1", employee_id="EMP-1", email="emp1@t1.in", password_hash=pw, role="EMPLOYEE", is_locked=0),
            UserAccount(id="u-empbal", employee_id="EMP-BAL", email="empbal@t1.in", password_hash=pw, role="EMPLOYEE", is_locked=0),
            SubscriptionPlan(id="PLAN-1", name="Starter", price=1000.0, annual_price=10000.0),
            CompanyLicense(id="LIC-T1", license_key="KEY-T1-AAA", tenant_id="T1", organization_id="O1", company="Org 1", status="Active", issued_at="2026-12-01", expires_at=future_exp),
            CompanyLicense(id="LIC-T2", license_key="KEY-T2-BBB", tenant_id="T2", organization_id="O2", company="Org 2", status="Active", issued_at="2026-12-01", expires_at=future_exp),
            CompanyLicense(id="LIC-WH", license_key="KEY-WH-111", tenant_id="T1", organization_id="O1", company="Org 1", status="Pending", issued_at="2026-12-01", expires_at=future_exp),
            CompanyLicense(id="LIC-USED", license_key="KEY-USED-222", tenant_id="T1", organization_id="O1", company="Org 1", status="Active", consumed_by_subscription_id="SUB-OTHER", issued_at="2026-12-01", expires_at=future_exp),
            OrganizationSubscription(id="SUB-WH", organization_id="O1", tenant_id="T1", company="Org 1", admin_user_id="ADM-1", plan_id="PLAN-1", plan_name="Starter", license_id="LIC-WH", license_key_masked="***111", status="Pending", payment_status="Pending"),
            OrganizationSubscription(id="SUB-USED", organization_id="O1", tenant_id="T1", company="Org 1", admin_user_id="ADM-1", plan_id="PLAN-1", plan_name="Starter", license_id="LIC-USED", license_key_masked="***222", status="Pending", payment_status="Pending"),
            OrganizationSubscription(id="SUB-CAN", organization_id="O1", tenant_id="T1", company="Org 1", admin_user_id="ADM-1", plan_id="PLAN-1", plan_name="Starter", license_id="LIC-T1", license_key_masked="***AAA", status="Cancelled", payment_status="Cancelled"),
            SubscriptionPayment(id="PAY-WH", subscription_id="SUB-WH", organization_id="O1", company="Org 1", license_id="LIC-WH", plan_id="PLAN-1", plan_name="Starter", amount=1000.0, gateway="razorpay", gateway_order_id="order_wh_1", status="Pending", created_by="ADM-1"),
            SubscriptionPayment(id="PAY-USED", subscription_id="SUB-USED", organization_id="O1", company="Org 1", license_id="LIC-USED", plan_id="PLAN-1", plan_name="Starter", amount=1000.0, gateway="razorpay", gateway_order_id="order_used_1", status="Pending", created_by="ADM-1"),
            SubscriptionPayment(id="PAY-CAN", subscription_id="SUB-CAN", organization_id="O1", company="Org 1", license_id="LIC-T1", plan_id="PLAN-1", plan_name="Starter", amount=1000.0, gateway="razorpay", gateway_order_id="order_can_1", status="Cancelled", created_by="ADM-1"),
            Reimbursement(id="RMB-PM", tenant_id="T1", employee_id="EMP-1", employee_name="Emp 1", department="Engineering", category="Travel", title="Cab", expense_date="2026-12-01", amount=500, status="Pending Manager", created_at="2026-12-01T00:00:00Z", updated_at="2026-12-01T00:00:00Z"),
            Reimbursement(id="RMB-PHR", tenant_id="T1", employee_id="EMP-1", employee_name="Emp 1", department="Engineering", category="Travel", title="Flight", expense_date="2026-12-01", amount=5000, status="Pending HR", created_at="2026-12-01T00:00:00Z", updated_at="2026-12-01T00:00:00Z"),
            BonusBatch(id="BON-APP", tenant_id="T1", name="Approved Batch", bonus_type="Performance", pay_cycle="2026-12", total_amount=100000, total_tds=0, total_net=100000, status="Approved", created_by="HR-1", created_at="2026-12-01T00:00:00Z", updated_at="2026-12-01T00:00:00Z"),
            # Prior year 2025 approved casual leave should NOT reduce 2026 balance
            LeaveRequest(id="LV-2025", employee_id="EMP-BAL", leave_type="Casual Leave", start_date="2025-12-01", end_date="2025-12-10", days=10.0, status="Approved"),
            LeaveRequest(id="LV-ADM-SELF", employee_id="ADM-1", leave_type="Casual Leave", start_date="2026-12-20", end_date="2026-12-21", days=2.0, status="Pending"),
        ])
        s.commit()

    app = create_app()

    def override_get_db():
        with TestingSession() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client, TestingSession
    app.dependency_overrides.clear()


def _hdr(client: TestClient, email: str) -> dict[str, str]:
    res = client.post("/api/v1/auth/login", json={"identifier": email, "password": "Pass@123"})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['accessToken']}"}


def _signed_webhook(client: TestClient, secret: str, event_name: str, order_id: str, pay_id: str):
    body = json.dumps({
        "event": event_name,
        "payload": {"payment": {"entity": {"order_id": order_id, "id": pay_id}}},
    }).encode("utf-8")
    sig = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return client.post(
        "/api/v1/payments/webhook",
        content=body,
        headers={"Content-Type": "application/json", "X-Razorpay-Signature": sig},
    )


# ---------------------------------------------------------------------------
# AUD-P1-11: Platform validate-license authorization & tenant scoping
# ---------------------------------------------------------------------------

def test_aud_p1_11_validate_license_rbac_and_tenant_isolation(p1b3_env):
    client, _ = p1b3_env
    emp = _hdr(client, "emp1@t1.in")
    mgr = _hdr(client, "mgr1@t1.in")
    adm1 = _hdr(client, "adm1@t1.in")
    sa = _hdr(client, "sa@platform.in")

    assert client.post("/api/v1/platform/validate-license", json={"licenseKey": "KEY-T1-AAA"}).status_code == 401
    assert client.post("/api/v1/platform/validate-license", headers=emp, json={"licenseKey": "KEY-T1-AAA"}).status_code == 403
    assert client.post("/api/v1/platform/validate-license", headers=mgr, json={"licenseKey": "KEY-T1-AAA"}).status_code == 403

    # Tenant admin can validate own tenant license, cannot validate other tenant's license
    own = client.post("/api/v1/platform/validate-license", headers=adm1, json={"licenseKey": "KEY-T1-AAA"})
    assert own.status_code == 200 and own.json()["valid"] is True
    cross = client.post("/api/v1/platform/validate-license", headers=adm1, json={"licenseKey": "KEY-T2-BBB"})
    assert cross.status_code == 404

    # SUPER_ADMIN can validate any tenant license
    sa_res = client.post("/api/v1/platform/validate-license", headers=sa, json={"licenseKey": "KEY-T2-BBB"})
    assert sa_res.status_code == 200 and sa_res.json()["valid"] is True


# ---------------------------------------------------------------------------
# AUD-P1-12: Payment webhook locking, idempotency, status & license guards
# ---------------------------------------------------------------------------

def test_aud_p1_12_webhook_idempotency_and_status_guards(p1b3_env, monkeypatch):
    client, _ = p1b3_env
    monkeypatch.setattr(settings, "razorpay_webhook_secret", "test_wh_secret_123")

    # Valid capture succeeds
    r1 = _signed_webhook(client, "test_wh_secret_123", "payment.captured", "order_wh_1", "pay_wh_1")
    assert r1.status_code == 200, r1.text

    # Duplicate capture is idempotent
    r2 = _signed_webhook(client, "test_wh_secret_123", "payment.captured", "order_wh_1", "pay_wh_1")
    assert r2.status_code == 200 and r2.json().get("duplicate") is True

    # Already-consumed license returns 409
    r_used = _signed_webhook(client, "test_wh_secret_123", "payment.captured", "order_used_1", "pay_used_1")
    assert r_used.status_code == 409, r_used.text

    # Cancelled payment status cannot be captured -> 409
    r_can = _signed_webhook(client, "test_wh_secret_123", "payment.captured", "order_can_1", "pay_can_1")
    assert r_can.status_code == 409, r_can.text


# ---------------------------------------------------------------------------
# AUD-P1-13: Reimbursement edit lock & Bonus batch limit / approval integrity
# ---------------------------------------------------------------------------

def test_aud_p1_13_reimbursement_and_bonus_integrity(p1b3_env):
    client, _ = p1b3_env
    emp1 = _hdr(client, "emp1@t1.in")
    hr1 = _hdr(client, "hr1@t1.in")

    # Employee CAN edit while Pending Manager
    assert client.put("/api/v1/payroll/reimbursements/RMB-PM", headers=emp1, json={"amount": 600}).status_code == 200
    # Employee CANNOT edit after Manager approval (Pending HR)
    assert client.put("/api/v1/payroll/reimbursements/RMB-PHR", headers=emp1, json={"amount": 99999}).status_code == 409

    # Approved bonus batch cannot be edited
    r_app = client.put(
        "/api/v1/payroll/bonuses/BON-APP",
        headers=hr1,
        json={"name": "Tampered", "bonusType": "Performance", "payCycle": "2026-12", "items": [{"employeeId": "EMP-1", "amount": 600000}]},
    )
    assert r_app.status_code == 409, r_app.text

    # Boundary: exactly ₹5,00,000 stays Draft; > ₹5,00,000 forces Pending Approval
    r_5l = client.post(
        "/api/v1/payroll/bonuses",
        headers=hr1,
        json={"name": "Exact 5L", "bonusType": "Performance", "payCycle": "2026-12", "items": [{"employeeId": "EMP-1", "amount": 500000}]},
    )
    assert r_5l.status_code == 201, r_5l.text
    r_over = client.post(
        "/api/v1/payroll/bonuses",
        headers=hr1,
        json={"name": "Over 5L", "bonusType": "Performance", "payCycle": "2026-12", "status": "Draft", "items": [{"employeeId": "EMP-1", "amount": 500001}]},
    )
    assert r_over.status_code == 201, r_over.text
    bon_id = r_over.json()["id"]
    assert client.patch(f"/api/v1/payroll/bonuses/{bon_id}/status", headers=hr1, json={"status": "Approved"}).status_code in {403, 409}


# ---------------------------------------------------------------------------
# AUD-P1-14: Leave days validation, year scoping, self-approval, compat balance
# ---------------------------------------------------------------------------

def test_aud_p1_14_leave_balance_and_self_approval_integrity(p1b3_env):
    client, _ = p1b3_env
    emp_bal = _hdr(client, "empbal@t1.in")
    adm1 = _hdr(client, "adm1@t1.in")

    # Manipulated days mismatch -> backend ignores tampered 0.5 and recomputes 8.0 working days (BUG-10-02)
    r_bad_days = client.post(
        "/api/v1/leaves",
        headers=emp_bal,
        json={"leaveType": "Casual Leave", "startDate": "2026-12-01", "endDate": "2026-12-10", "days": 0.5, "reason": "Sneaky"},
    )
    assert r_bad_days.status_code == 201, r_bad_days.text
    assert r_bad_days.json()["data"]["days"] == 8.0

    # Single-day half-day leave is allowed on a working day (2026-12-14 Mon), and 2025 leave does NOT consume 2026 balance
    r_half = client.post(
        "/api/v1/leaves",
        headers=emp_bal,
        json={"leaveType": "Casual Leave", "startDate": "2026-12-14", "endDate": "2026-12-14", "days": 0.5, "reason": "Half day"},
    )
    assert r_half.status_code == 201, r_half.text

    # Self-approval on PATCH /api/v1/leaves/{id} is blocked
    r_self = client.patch(
        "/api/v1/leaves/LV-ADM-SELF",
        headers=adm1,
        json={"status": "Approved"},
    )
    assert r_self.status_code == 403, r_self.text
    assert r_self.json().get("code") == "SELF_APPROVAL_FORBIDDEN"

    # Compatibility API enforces date/days match and balance check
    r_compat_days = client.post(
        "/api/hrms/leaves",
        headers=emp_bal,
        json={"leaveType": "Casual Leave", "startDate": "2026-12-10", "endDate": "2026-12-15", "days": 1},
    )
    assert r_compat_days.status_code == 400, r_compat_days.text

    r_compat_bal = client.post(
        "/api/hrms/leaves",
        headers=emp_bal,
        json={"leaveType": "Casual Leave", "startDate": "2026-12-01", "endDate": "2026-12-25"},
    )
    assert r_compat_bal.status_code == 400, r_compat_bal.text
    assert r_compat_bal.json().get("code") == "INSUFFICIENT_LEAVE_BALANCE"


# ---------------------------------------------------------------------------
# AUD-P1-15A (backend): hrms_emp_theme_* personal key allowed & isolated
# ---------------------------------------------------------------------------

def test_aud_p1_15a_shared_state_whitelists_personal_theme_key():
    key = "hrms_emp_theme_emp_1"
    assert can_read(key, "EMPLOYEE") is True
    assert can_write(key, "EMPLOYEE") is True
    assert storage_key("T1", key, "EMP-1") == "T1::u:EMP-1::hrms_emp_theme_emp_1"
