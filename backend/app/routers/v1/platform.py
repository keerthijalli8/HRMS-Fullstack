
"""Super Admin & Admin subscription plans, licenses, platform modules, and registration endpoints."""

from __future__ import annotations

import json
import secrets
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.config import settings
from app.core.security import AppError, CurrentUser, authenticate, require_roles, require_verified_tenant_context, today_ist
from app.models.core import (
    CompanyLicense,
    NotificationItem,
    Organization,
    SubscriptionPayment,
    PlatformModule,
    SubscriptionPlan,
    SubscriptionRequest,
    OrganizationSubscription,
    TenantRecord,
    Employee,
    AuditEvent,
)

router = APIRouter(prefix="/platform", tags=["Platform Plans, Licenses & Modules"])


@router.get("/usage")
def platform_usage(
    _user: CurrentUser = Depends(require_roles("SUPER_ADMIN")),
    db: Session = Depends(get_db),
):
    """Return only metrics backed by existing records; unavailable telemetry stays empty."""
    tenant_count = db.scalar(select(func.count()).select_from(TenantRecord)) or 0
    employee_count = db.scalar(select(func.count()).select_from(Employee)) or 0
    audit_count = db.scalar(select(func.count()).select_from(AuditEvent)) or 0
    return {
        "metrics": {
            "tenants": tenant_count,
            "employees": employee_count,
            "auditEvents": audit_count,
        },
        "databases": [{
            "id": "primary",
            "name": settings.database_target,
            "type": "PostgreSQL" if settings.is_postgres else "SQLite",
            "status": "Connected",
            "connections": None,
            "maxConnections": None,
            "queryTime": None,
            "storage": None,
        }],
        "apis": [],
        "jobs": [],
        "incidents": [],
    }


class PlanUpsert(BaseModel):
    name: str = Field(..., min_length=1)
    tier: str | None = None
    price: float = 0.0
    annualPrice: float = 0.0
    branches: int = 1
    storage: int = 5
    status: str = "Active"
    description: str = ""
    features: list[Any] = Field(default_factory=list)
    dashboardModules: dict[str, Any] = Field(default_factory=dict)
    customFeatures: list[Any] = Field(default_factory=list)


class LicenseCreate(BaseModel):
    licenseKey: str | None = None
    tenantId: str | None = None
    organizationId: str | None = None
    company: str = Field(..., min_length=1)
    planName: str = "Starter"
    status: str = "Active"
    issuedAt: str | None = None
    expiresAt: str | None = None
    meta: dict[str, Any] = Field(default_factory=dict)


class LicenseUpdate(BaseModel):
    licenseKey: str | None = None
    planName: str | None = None
    status: str | None = None
    expiresAt: str | None = None
    meta: dict[str, Any] | None = None


class LicenseValidatePayload(BaseModel):
    licenseKey: str = Field(..., min_length=1)


class ModuleUpsert(BaseModel):
    name: str = Field(..., min_length=1)
    description: str = ""
    category: str = "Core HR"
    status: bool = True


class SubscriptionRequestCreate(BaseModel):
    company: str = Field(..., min_length=1)
    contactPerson: str = Field(..., min_length=1)
    email: str = Field(..., min_length=3)
    phone: str = ""
    address: str = ""
    employees: int = Field(default=1, ge=1)
    plan: str = "Starter"
    billing: str = "Annual"
    perEmployeeRate: float = 0.0
    amount: float = 0.0
    licenseKey: str | None = None
    licenseTenantId: str | None = None


class SubscriptionUpdate(BaseModel):
    plan: str | None = None
    billing: str | None = None
    employees: int | None = Field(default=None, ge=1)
    amount: float | None = Field(default=None, ge=0)
    status: str | None = None
    paymentConfirmed: bool = False


def _serialize_plan(p: SubscriptionPlan) -> dict[str, Any]:
    return {
        "id": p.id,
        "name": p.name,
        "tier": p.tier,
        "price": p.price,
        "annualPrice": p.annual_price,
        "branches": p.branches,
        "storage": p.storage_gb,
        "status": p.status,
        "description": p.description,
        "features": json.loads(p.features_json or "[]"),
        "dashboardModules": json.loads(p.dashboard_modules_json or "{}"),
        "customFeatures": json.loads(p.custom_features_json or "[]"),
        "createdAt": p.created_at,
    }


def _serialize_license(lic: CompanyLicense, tenant_created_at: str | None = None) -> dict[str, Any]:
    return {
        "id": lic.id,
        "key": lic.license_key,
        "licenseKey": lic.license_key,
        "tenantId": lic.tenant_id,
        "organizationId": lic.organization_id,
        "company": lic.company,
        "planName": lic.plan_name,
        "status": lic.status,
        "issuedAt": lic.issued_at,
        "tenantCreatedAt": tenant_created_at,
        "expiresAt": lic.expires_at,
        "meta": json.loads(lic.meta_json or "{}"),
        "createdAt": lic.created_at,
    }


def _serialize_module(m: PlatformModule) -> dict[str, Any]:
    return {
        "id": m.id,
        "name": m.name,
        "description": m.description,
        "category": m.category,
        "status": bool(m.status),
        "createdAt": m.created_at,
    }


def _serialize_sub_req(r: SubscriptionRequest) -> dict[str, Any]:
    return {
        "requestId": r.id,
        "company": r.company,
        "contactPerson": r.contact_person,
        "email": r.email,
        "phone": r.phone,
        "address": r.address,
        "employees": r.employees_count,
        "plan": r.plan_name,
        "billing": r.billing_cycle,
        "perEmployeeRate": r.per_employee_rate,
        "amount": r.amount,
        "licenseKey": r.license_key,
        "licenseTenantId": r.license_tenant_id,
        "status": r.status,
        "submittedAt": r.submitted_at,
    }


# ---------- Plans ----------


@router.get("/plans")
def list_plans(
    _user: CurrentUser = Depends(require_roles("SUPER_ADMIN", "ADMIN")),
    db: Session = Depends(get_db),
):
    rows = db.scalars(select(SubscriptionPlan).order_by(SubscriptionPlan.price.asc())).all()
    return {"count": len(rows), "data": [_serialize_plan(p) for p in rows]}


@router.post("/plans", status_code=status.HTTP_201_CREATED)
def create_plan(
    payload: PlanUpsert,
    _user: CurrentUser = Depends(require_roles("SUPER_ADMIN")),
    db: Session = Depends(get_db),
):
    exists = db.scalars(
        select(SubscriptionPlan).where(func.lower(SubscriptionPlan.name) == payload.name.strip().lower())
    ).first()
    if exists:
        raise AppError(status.HTTP_400_BAD_REQUEST, "A plan with this name already exists.")
    plan = SubscriptionPlan(
        id=f"PLN_{secrets.token_hex(4)}",
        name=payload.name.strip(),
        tier=(payload.tier or payload.name).strip(),
        price=float(payload.price or 0),
        annual_price=float(payload.annualPrice or 0),
        branches=int(payload.branches or 1),
        storage_gb=int(payload.storage or 5),
        status=payload.status.strip() or "Active",
        description=payload.description.strip(),
        features_json=json.dumps(payload.features),
        dashboard_modules_json=json.dumps(payload.dashboardModules),
        custom_features_json=json.dumps(payload.customFeatures),
    )
    db.add(plan)
    db.commit()
    return {"success": True, "id": plan.id, "data": _serialize_plan(plan)}


@router.put("/plans/{plan_id}")
def update_plan(
    plan_id: str,
    payload: PlanUpsert,
    _user: CurrentUser = Depends(require_roles("SUPER_ADMIN")),
    db: Session = Depends(get_db),
):
    plan = db.get(SubscriptionPlan, plan_id)
    if not plan:
        raise AppError(status.HTTP_404_NOT_FOUND, "Plan not found.")
    normalized_name = payload.name.strip()
    dup = db.scalars(
        select(SubscriptionPlan).where(
            func.lower(SubscriptionPlan.name) == normalized_name.lower(),
            SubscriptionPlan.id != plan_id,
        )
    ).first()
    if dup:
        raise AppError(status.HTTP_409_CONFLICT, "A plan with this name already exists.")
    plan.name = normalized_name
    plan.tier = (payload.tier or payload.name).strip()
    plan.price = float(payload.price or 0)
    plan.annual_price = float(payload.annualPrice or 0)
    plan.branches = int(payload.branches or 1)
    plan.storage_gb = int(payload.storage or 5)
    plan.status = payload.status.strip() or plan.status
    plan.description = payload.description.strip()
    plan.features_json = json.dumps(payload.features)
    plan.dashboard_modules_json = json.dumps(payload.dashboardModules)
    plan.custom_features_json = json.dumps(payload.customFeatures)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise AppError(status.HTTP_409_CONFLICT, "A plan with this name already exists.")
    return {"success": True, "data": _serialize_plan(plan)}


@router.delete("/plans/{plan_id}")
def delete_plan(
    plan_id: str,
    _user: CurrentUser = Depends(require_roles("SUPER_ADMIN")),
    db: Session = Depends(get_db),
):
    plan = db.get(SubscriptionPlan, plan_id)
    if not plan:
        raise AppError(status.HTTP_404_NOT_FOUND, "Plan not found.")
    db.delete(plan)
    db.commit()
    return {"success": True, "id": plan_id}


# ---------- Licenses ----------


@router.get("/licenses")
def list_licenses(
    _user: CurrentUser = Depends(require_roles("SUPER_ADMIN")),
    db: Session = Depends(get_db),
):
    rows = db.scalars(select(CompanyLicense).order_by(CompanyLicense.created_at.desc())).all()
    tenants = {
        tenant.id: tenant.created_at
        for tenant in db.scalars(select(TenantRecord)).all()
    }
    return {
        "count": len(rows),
        "data": [_serialize_license(license_row, tenants.get(license_row.tenant_id)) for license_row in rows],
    }


@router.post("/licenses", status_code=status.HTTP_201_CREATED)
def create_license(
    payload: LicenseCreate,
    _user: CurrentUser = Depends(require_roles("SUPER_ADMIN")),
    db: Session = Depends(get_db),
):
    if not payload.tenantId:
        raise AppError(status.HTTP_400_BAD_REQUEST, "A tenant is required to generate a license.")

    tenant = db.scalars(
        select(TenantRecord)
        .where(TenantRecord.id == payload.tenantId)
        .with_for_update()
    ).first()
    if not tenant:
        raise AppError(status.HTTP_404_NOT_FOUND, "Tenant not found.")

    organization = db.scalars(
        select(Organization).where(Organization.tenant_id == tenant.id)
    ).first()
    if payload.organizationId:
        requested_organization = db.get(Organization, payload.organizationId)
        organization_matches = requested_organization and (
            requested_organization.tenant_id == tenant.id
            or (
                requested_organization.tenant_id is None
                and (
                    requested_organization.name.strip().lower() == tenant.name.strip().lower()
                    or (
                        tenant.domain
                        and requested_organization.domain
                        and requested_organization.domain.strip().lower() == tenant.domain.strip().lower()
                    )
                )
            )
        )
        organization = requested_organization if organization_matches else None
    elif not organization:
        organization = db.scalars(
            select(Organization).where(
                func.lower(Organization.name) == tenant.name.strip().lower(),
                Organization.tenant_id.is_(None),
            )
        ).first()
    if organization and organization.tenant_id is None:
        organization.tenant_id = tenant.id
    if not organization:
        raise AppError(
            status.HTTP_400_BAD_REQUEST,
            "The tenant is not linked to the requested organization.",
        )

    existing = db.scalars(
        select(CompanyLicense).where(CompanyLicense.tenant_id == tenant.id)
    ).first()
    if existing:
        raise AppError(status.HTTP_409_CONFLICT, "This tenant already has a license.")

    plan_name = payload.planName.strip() or "Starter"
    plan = db.scalars(
        select(SubscriptionPlan).where(func.lower(SubscriptionPlan.name) == plan_name.lower())
    ).first()
    if not plan or plan.status.strip().lower() != "active":
        raise AppError(status.HTTP_400_BAD_REQUEST, "Select an active subscription plan.")

    key = (payload.licenseKey or f"TMHR-{secrets.token_hex(2)}-{secrets.token_hex(2)}-{secrets.token_hex(2)}-{secrets.token_hex(2)}").strip().upper()
    if db.scalar(select(CompanyLicense.id).where(func.upper(CompanyLicense.license_key) == key)):
        raise AppError(status.HTTP_409_CONFLICT, "The license key is already in use.")

    lic = CompanyLicense(
        id=f"LIC_{secrets.token_hex(4)}",
        license_key=key,
        tenant_id=tenant.id,
        organization_id=organization.id,
        company=tenant.name,
        plan_name=plan.name,
        status=payload.status.strip() or "Active",
        issued_at=payload.issuedAt or today_ist(),
        expires_at=payload.expiresAt,
        meta_json=json.dumps(payload.meta or {}),
    )
    db.add(lic)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise AppError(status.HTTP_409_CONFLICT, "A license was already generated for this tenant.") from exc
    return {"success": True, "id": lic.id, "data": _serialize_license(lic, tenant.created_at)}


@router.patch("/licenses/{license_id}")
def update_license(
    license_id: str,
    payload: LicenseUpdate,
    _user: CurrentUser = Depends(require_roles("SUPER_ADMIN")),
    db: Session = Depends(get_db),
):
    license_row = db.get(CompanyLicense, license_id)
    if not license_row:
        raise AppError(status.HTTP_404_NOT_FOUND, "License not found.")

    allowed_statuses = {"Pending Activation", "Active", "Expired", "Suspended", "Terminated", "Revoked"}
    if payload.status is not None:
        next_status = payload.status.strip()
        if next_status not in allowed_statuses:
            raise AppError(status.HTTP_422_UNPROCESSABLE_CONTENT, "Unsupported license status.")
        current_status = (license_row.status or "").strip()
        if current_status == "Revoked" and next_status != "Revoked":
            raise AppError(status.HTTP_409_CONFLICT, "A revoked license cannot be reactivated.")
        if current_status == "Terminated" and next_status not in {"Terminated", "Revoked"}:
            raise AppError(status.HTTP_409_CONFLICT, "A terminated license can only be revoked.")
        if next_status == "Revoked" and current_status != "Terminated":
            raise AppError(status.HTTP_409_CONFLICT, "Terminate the license before revoking it.")
        license_row.status = next_status

    if payload.licenseKey is not None:
        key = payload.licenseKey.strip().upper()
        if not key:
            raise AppError(status.HTTP_422_UNPROCESSABLE_CONTENT, "License key cannot be empty.")
        duplicate = db.scalar(
            select(CompanyLicense.id).where(
                func.upper(CompanyLicense.license_key) == key,
                CompanyLicense.id != license_row.id,
            )
        )
        if duplicate:
            raise AppError(status.HTTP_409_CONFLICT, "The license key is already in use.")
        license_row.license_key = key
    if payload.planName is not None:
        license_row.plan_name = payload.planName.strip()
    if payload.expiresAt is not None:
        license_row.expires_at = payload.expiresAt.strip() or None
    if payload.meta is not None:
        existing_meta = json.loads(license_row.meta_json or "{}")
        existing_meta.update(payload.meta)
        license_row.meta_json = json.dumps(existing_meta)

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise AppError(status.HTTP_409_CONFLICT, "License update conflicts with an existing license.") from exc
    tenant = db.get(TenantRecord, license_row.tenant_id) if license_row.tenant_id else None
    return {"success": True, "data": _serialize_license(license_row, tenant.created_at if tenant else None)}


@router.post("/validate-license")
def validate_license(
    payload: LicenseValidatePayload,
    user: CurrentUser = Depends(authenticate),
    db: Session = Depends(get_db),
):
    from app.core.security import _canonical_role, require_verified_tenant_context

    actor_role = _canonical_role(user.role)
    if actor_role not in {"SUPER_ADMIN", "ADMIN"}:
        raise AppError(
            status.HTTP_403_FORBIDDEN,
            "Only Super Admin or Organization Admin can validate license keys.",
        )

    key = payload.licenseKey.strip().upper()
    lic = db.scalars(
        select(CompanyLicense).where(func.upper(CompanyLicense.license_key) == key)
    ).first()
    if not lic:
        raise AppError(status.HTTP_404_NOT_FOUND, "License key not found.")

    if actor_role != "SUPER_ADMIN":
        caller_tenant = require_verified_tenant_context(db, user)
        if not lic.tenant_id or lic.tenant_id != caller_tenant:
            raise AppError(status.HTTP_404_NOT_FOUND, "License key not found.")

    if lic.status in {"Revoked", "Suspended", "Terminated", "Expired"} or (lic.expires_at and lic.expires_at < today_ist()):
        return {"valid": False, "message": f"License key is {lic.status.lower()}."}
    tenant = db.get(TenantRecord, lic.tenant_id) if lic.tenant_id else None
    if tenant and tenant.status in {"Suspended", "Revoked"}:
        return {"valid": False, "message": f"Organization status is {tenant.status}."}
    return {
        "valid": True,
        "license": _serialize_license(lic),
        "tenant": {
            "id": tenant.id,
            "name": tenant.name,
            "planName": tenant.plan_name,
            "status": tenant.status,
        }
        if tenant
        else None,
    }


# ---------- Platform Modules ----------


@router.get("/modules")
def list_modules(
    _user: CurrentUser = Depends(require_roles("SUPER_ADMIN")),
    db: Session = Depends(get_db),
):
    rows = db.scalars(select(PlatformModule).order_by(PlatformModule.created_at.asc())).all()
    return {"count": len(rows), "data": [_serialize_module(m) for m in rows]}


@router.post("/modules", status_code=status.HTTP_201_CREATED)
def create_module(
    payload: ModuleUpsert,
    _user: CurrentUser = Depends(require_roles("SUPER_ADMIN")),
    db: Session = Depends(get_db),
):
    mod = PlatformModule(
        id=f"MOD_{secrets.token_hex(4)}",
        name=payload.name.strip(),
        description=payload.description.strip(),
        category=payload.category.strip() or "Core HR",
        status=1 if payload.status else 0,
    )
    db.add(mod)
    db.commit()
    return {"success": True, "id": mod.id, "data": _serialize_module(mod)}


@router.patch("/modules/{mod_id}")
def update_module(
    mod_id: str,
    payload: ModuleUpsert,
    _user: CurrentUser = Depends(require_roles("SUPER_ADMIN")),
    db: Session = Depends(get_db),
):
    mod = db.get(PlatformModule, mod_id)
    if not mod:
        raise AppError(status.HTTP_404_NOT_FOUND, "Module not found.")
    mod.name = payload.name.strip()
    mod.description = payload.description.strip()
    mod.category = payload.category.strip() or mod.category
    mod.status = 1 if payload.status else 0
    db.commit()
    return {"success": True, "data": _serialize_module(mod)}


@router.delete("/modules/{mod_id}")
def delete_module(
    mod_id: str,
    _user: CurrentUser = Depends(require_roles("SUPER_ADMIN")),
    db: Session = Depends(get_db),
):
    mod = db.get(PlatformModule, mod_id)
    if not mod:
        raise AppError(status.HTTP_404_NOT_FOUND, "Module not found.")
    db.delete(mod)
    db.commit()
    return {"success": True, "id": mod_id}


# ---------- Subscription Registration Requests ----------


@router.get("/subscription-requests")
def list_subscription_requests(
    _user: CurrentUser = Depends(require_roles("SUPER_ADMIN")),
    db: Session = Depends(get_db),
):
    rows = db.scalars(select(SubscriptionRequest).order_by(SubscriptionRequest.submitted_at.desc())).all()
    return {"count": len(rows), "data": [_serialize_sub_req(r) for r in rows]}


@router.post("/subscription-requests", status_code=status.HTTP_201_CREATED)
def submit_subscription_request(
    payload: SubscriptionRequestCreate,
    _user: CurrentUser = Depends(require_roles("SUPER_ADMIN", "ADMIN")),
    db: Session = Depends(get_db),
):
    tenant_id = payload.licenseTenantId
    if (_user.role or "").strip().upper() != "SUPER_ADMIN":
        # A company can only ask for itself, whatever the page sends.
        tenant_id = require_verified_tenant_context(db, _user)
        owner = db.scalar(select(CompanyLicense).where(CompanyLicense.license_key == payload.licenseKey)) if payload.licenseKey else None
        if owner and owner.tenant_id and owner.tenant_id != tenant_id:
            raise AppError(status.HTTP_403_FORBIDDEN, "This license belongs to another company.")
    req = SubscriptionRequest(
        id=f"REQ-{secrets.token_hex(4).upper()}",
        company=payload.company.strip(),
        contact_person=payload.contactPerson.strip(),
        email=payload.email.strip().lower(),
        phone=payload.phone.strip(),
        address=payload.address.strip(),
        employees_count=int(payload.employees),
        plan_name=payload.plan.strip() or "Starter",
        billing_cycle=payload.billing.strip() or "Annual",
        per_employee_rate=float(payload.perEmployeeRate or 0),
        amount=float(payload.amount or 0),
        license_key=payload.licenseKey,
        license_tenant_id=tenant_id,
        status="Pending",
    )
    db.add(req)
    db.commit()
    return {"success": True, "id": req.id, "data": _serialize_sub_req(req)}


@router.get("/subscriptions")
def list_subscriptions(
    _user: CurrentUser = Depends(require_roles("SUPER_ADMIN")),
    db: Session = Depends(get_db),
):
    rows = db.scalars(select(SubscriptionRequest).order_by(SubscriptionRequest.submitted_at.desc())).all()
    return {"count": len(rows), "data": [_serialize_sub_req(row) for row in rows]}


@router.get("/organization-subscriptions")
def list_organization_subscriptions(
    _user: CurrentUser = Depends(require_roles("SUPER_ADMIN")),
    db: Session = Depends(get_db),
):
    """Read authoritative subscription rows for Super Admin views."""
    rows = db.scalars(
        select(OrganizationSubscription).order_by(OrganizationSubscription.created_at.desc())
    ).all()
    tenants = {tenant.id: tenant for tenant in db.scalars(select(TenantRecord)).all()}
    organizations = {org.id: org for org in db.scalars(select(Organization)).all()}
    data = []
    for row in rows:
        tenant_id = row.tenant_id if row.tenant_id in tenants else None
        if not tenant_id and row.organization_id in organizations:
            tenant_id = organizations[row.organization_id].tenant_id
        if not tenant_id:
            matches = [
                tenant for tenant in tenants.values()
                if tenant.name.strip().casefold() == row.company.strip().casefold()
            ]
            if len(matches) == 1:
                tenant_id = matches[0].id
        data.append({
            "id": row.id,
            "subscriptionId": row.id,
            "organizationId": row.organization_id,
            "tenantId": tenant_id,
            "company": row.company,
            "planId": row.plan_id,
            "planName": row.plan_name,
            "billingCycle": row.billing_cycle,
            "employeeLimit": row.employee_limit,
            "totalAmount": row.total_amount,
            "currency": row.currency,
            "status": row.status,
            "paymentStatus": row.payment_status,
            "startDate": row.start_date,
            "expiryDate": row.expiry_date,
            "nextRenewalDate": row.next_renewal_date,
            "licenseId": row.license_id,
            "createdAt": row.created_at,
            "updatedAt": row.updated_at,
        })
    return {"count": len(data), "data": data}


def _activate_request(db: Session, request: SubscriptionRequest, user: CurrentUser) -> OrganizationSubscription:
    """Turn a request whose payment was received outside the gateway into the company's active subscription."""
    from app.routers.v1 import licensing

    lic = db.scalar(select(CompanyLicense).where(CompanyLicense.license_key == request.license_key)) if request.license_key else None
    if not lic:
        raise AppError(status.HTTP_409_CONFLICT, "This request has no valid license key. Issue a license to the company first.")
    plan = db.scalar(select(SubscriptionPlan).where(func.lower(SubscriptionPlan.name) == request.plan_name.strip().lower()))
    if not plan:
        raise AppError(status.HTTP_409_CONFLICT, f"The plan {request.plan_name} no longer exists.")
    org = db.get(Organization, lic.organization_id) if lic.organization_id else None
    tenant_id = lic.tenant_id or (org.tenant_id if org else None)
    cycle = "Yearly" if request.billing_cycle.strip().lower() in {"annual", "yearly"} else "Monthly"
    company = org.name if org else request.company
    modules = licensing._json_list(lic.allowed_modules_json) or licensing._extract_modules_from_plan(plan)
    sub = OrganizationSubscription(
        id=f"SUB_{secrets.token_hex(4).upper()}", organization_id=lic.organization_id, tenant_id=tenant_id,
        company=company, admin_user_id=lic.assigned_admin_id or user.employee_id, admin_email=request.email,
        plan_id=plan.id, plan_name=plan.name, billing_cycle=cycle, unit_price=request.amount, tax_amount=0.0,
        total_amount=request.amount, currency="INR", employee_limit=request.employees_count,
        modules_json=json.dumps(modules), features_json=plan.features_json or "[]", license_id=lic.id,
        license_key_masked=licensing._mask_license_key(lic.license_key),
    )
    db.add(sub)
    db.flush()
    payment = SubscriptionPayment(
        id=f"PAY_{secrets.token_hex(4).upper()}", subscription_id=sub.id, organization_id=sub.organization_id,
        company=company, license_id=lic.id, plan_id=plan.id, plan_name=plan.name, billing_cycle=cycle,
        subtotal_amount=request.amount, tax_amount=0.0, amount=request.amount, currency="INR",
        gateway="offline", created_by=user.employee_id,
    )
    db.add(payment)
    licensing._activate_subscription_tx(db, sub, payment, lic)
    return sub


def _tell_company_admins(db: Session, tenant_id: str | None, title: str, message: str) -> None:
    if not tenant_id:
        return
    admins = db.scalars(
        select(Employee)
        .join(Organization, Organization.id == Employee.organization_id)
        .where(Organization.tenant_id == tenant_id, func.upper(Employee.role) == "ADMIN", Employee.is_active == 1)
    ).all()
    for admin in admins:
        db.add(NotificationItem(
            id=f"NOTIF_{secrets.token_hex(6)}", employee_id=admin.id, title=title, message=message,
            category="organization", icon="credit-card",
        ))


def _update_active_subscription(db: Session, sub: OrganizationSubscription, payload: SubscriptionUpdate) -> dict[str, Any]:
    if payload.billing is not None:
        sub.billing_cycle = "Yearly" if payload.billing.strip().lower() in {"annual", "yearly"} else "Monthly"
    if payload.employees is not None:
        sub.employee_limit = payload.employees
    if payload.amount is not None:
        sub.total_amount = payload.amount
    if payload.status is not None:
        requested = payload.status.strip().title()
        if requested == "Active" and sub.payment_status not in {"Paid", "Trial"} and not payload.paymentConfirmed:
            raise AppError(status.HTTP_409_CONFLICT, "Subscription activation requires verified payment confirmation.")
        if requested == "Pending":
            # A renewal waits for payment. The company keeps its current access until the expiry date.
            sub.payment_status = "Pending"
        else:
            sub.status = requested
        _tell_company_admins(db, sub.tenant_id, "Subscription updated", f"Your {sub.plan_name} subscription is now {'waiting for renewal payment' if requested == 'Pending' else requested.lower()}.")
    sub.updated_at = datetime.now(timezone.utc).isoformat()
    db.commit()
    return {"success": True, "id": sub.id, "data": {"id": sub.id, "status": sub.status, "paymentStatus": sub.payment_status}}


@router.patch("/subscriptions/{subscription_id}")
def update_subscription(
    subscription_id: str,
    payload: SubscriptionUpdate,
    _user: CurrentUser = Depends(require_roles("SUPER_ADMIN")),
    db: Session = Depends(get_db),
):
    active = db.get(OrganizationSubscription, subscription_id)
    if active:
        return _update_active_subscription(db, active, payload)
    record = db.get(SubscriptionRequest, subscription_id)
    if not record:
        raise AppError(status.HTTP_404_NOT_FOUND, "Subscription record not found.")
    if payload.plan is not None:
        record.plan_name = payload.plan.strip()
    if payload.billing is not None:
        record.billing_cycle = payload.billing.strip()
    if payload.employees is not None:
        record.employees_count = payload.employees
    if payload.amount is not None:
        record.amount = payload.amount
    if payload.status is not None:
        requested_status = payload.status.strip()
        if requested_status.casefold() in {"active", "activated"} and not payload.paymentConfirmed:
            raise AppError(status.HTTP_409_CONFLICT, "Subscription activation requires verified payment confirmation.")
        if requested_status.casefold() in {"active", "activated"}:
            if record.status == "Active":
                raise AppError(status.HTTP_409_CONFLICT, "This request is already active.")
            requested_status = "Active"
            _activate_request(db, record, _user)
        record.status = requested_status
        messages = {
            "Approved": "was approved. Access starts when the payment is confirmed.",
            "Active": "is paid and active.",
            "Rejected": "was not approved. Contact support for details.",
        }
        if requested_status in messages:
            _tell_company_admins(db, record.license_tenant_id, "Subscription request", f"Your request for the {record.plan_name} plan {messages[requested_status]}")
    db.commit()
    return {"success": True, "id": record.id, "data": _serialize_sub_req(record)}
