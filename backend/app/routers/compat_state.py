"""Compatibility router preserving /api/state/* shared dashboard state persistence."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from urllib.parse import unquote

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.core.security import AppError, CurrentUser, authenticate, require_verified_tenant_context
from app.models.core import DashboardState
from app.services.shared_state import PERSONAL_KEYS, SHARED_KEYS, can_read, can_write, storage_key

router = APIRouter(prefix="/api/state", tags=["Dashboard State Persistence (/api/state)"])


def infer_dashboard(store_key: str) -> str:
    k = str(store_key or "").lower()
    if k.startswith("super") or k.startswith("sa_") or "tenant" in k or "subscription" in k or "plan" in k:
        return "super-admin"
    if k.startswith("it_") or "it_admin" in k or "asset" in k or "helpdesk" in k:
        return "it-admin"
    if k.startswith("admin_") or "branding" in k or "workflow" in k or "department_hierarchy" in k:
        return "admin"
    if k.startswith("hr_") or "payroll" in k or "onboarding" in k or "offboarding" in k or "lop" in k:
        return "hr"
    if k.startswith("mgr_") or k.startswith("manager_"):
        return "manager"
    if k.startswith("tl_") or "team_lead" in k or "teamlead" in k:
        return "team-lead"
    if k.startswith("emp_") or k.startswith("hrms_emp") or "employee_" in k:
        return "employee"
    return "shared"


PLATFORM_SCOPE = "PLATFORM"


def _state_scope(db: Session, user: CurrentUser) -> str:
    """Tenant users share state inside their tenant; the platform Super Admin (no company) gets its own scope."""
    if (user.role or "").strip().upper() == "SUPER_ADMIN" and not getattr(user, "tenant_id", None):
        return PLATFORM_SCOPE
    return require_verified_tenant_context(db, user)


def _check_write(user: CurrentUser, key: str) -> None:
    if not can_write(key, user.role):
        raise AppError(status.HTTP_403_FORBIDDEN, "You do not have permission to change this shared setting.")


def _upsert_entry(db: Session, key: str, value_text: str, employee_id: str, tenant_id: str) -> bool:
    """Save the value and say whether it was different from what was stored."""
    scoped_key = storage_key(tenant_id, key, employee_id)
    updated_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    dashboard = infer_dashboard(key)
    existing = db.get(DashboardState, scoped_key)
    if existing:
        if existing.value_text == value_text:
            return False
        existing.dashboard = dashboard
        existing.value_text = value_text
        existing.tenant_id = tenant_id
        existing.updated_by = employee_id
        existing.updated_at = updated_at
    else:
        db.add(
            DashboardState(
                store_key=scoped_key,
                dashboard=dashboard,
                value_text=value_text,
                tenant_id=tenant_id,
                updated_by=employee_id,
                updated_at=updated_at,
            )
        )
    return True


@router.get("")
@router.get("/")
def get_all_state(user: CurrentUser = Depends(authenticate), db: Session = Depends(get_db)):
    tenant_id = _state_scope(db, user)
    rows = db.scalars(
        select(DashboardState)
        .where(DashboardState.tenant_id == tenant_id)
        .order_by(DashboardState.store_key.asc())
    ).all()
    prefix = f"{tenant_id}::"
    mine = f"u:{user.employee_id}::"
    data: dict[str, str] = {}
    personal: dict[str, str] = {}
    for row in rows:
        logical_key = row.store_key[len(prefix):] if row.store_key.startswith(prefix) else row.store_key
        if logical_key.startswith("u:"):
            if logical_key.startswith(mine) and logical_key[len(mine):] in PERSONAL_KEYS:
                personal[logical_key[len(mine):]] = row.value_text
            continue
        if logical_key in SHARED_KEYS and can_read(logical_key, user.role):
            data[logical_key] = row.value_text
    data.update(personal)
    return {
        "count": len(data),
        "database": "postgres" if settings.is_postgres else "sqlite",
        "data": data,
    }


async def _parse_json_object(request: Request) -> dict:
    try:
        body = await request.json()
    except (json.JSONDecodeError, ValueError):
        raise AppError(status.HTTP_400_BAD_REQUEST, "Invalid JSON request body.")
    if not isinstance(body, dict):
        raise AppError(status.HTTP_400_BAD_REQUEST, "Invalid JSON request body.")
    return body


@router.post("/bulk")
async def bulk_upsert_state(
    request: Request,
    user: CurrentUser = Depends(authenticate),
    db: Session = Depends(get_db),
):
    tenant_id = _state_scope(db, user)
    body = await _parse_json_object(request)
    entries = body.get("entries")
    if not isinstance(entries, dict):
        raise AppError(status.HTTP_400_BAD_REQUEST, "entries object is required.")

    # Browsers send whatever changed; anything this person may not share is left in their browser.
    allowed = [key for key in entries if can_write(key, user.role)]
    changed = False
    for key in allowed:
        raw_val = entries[key]
        val_text = raw_val if isinstance(raw_val, str) else json.dumps(raw_val)
        changed = _upsert_entry(db, key, val_text, user.employee_id, tenant_id) or changed

    db.commit()
    request.state.skip_live_sync = not changed
    return {"success": True, "count": len(allowed), "ignored": sorted(set(entries) - set(allowed))}


@router.get("/{key:path}")
def get_state_entry(
    key: str,
    user: CurrentUser = Depends(authenticate),
    db: Session = Depends(get_db),
):
    tenant_id = _state_scope(db, user)
    clean_key = unquote(key or "").strip()
    if not clean_key:
        raise AppError(status.HTTP_400_BAD_REQUEST, "State key is required.")
    if not can_read(clean_key, user.role):
        raise AppError(status.HTTP_403_FORBIDDEN, "Not authorized to read this state key.")
    scoped_key = storage_key(tenant_id, clean_key, user.employee_id)
    row = db.get(DashboardState, scoped_key)
    if not row or row.tenant_id != tenant_id:
        raise AppError(status.HTTP_404_NOT_FOUND, "State key not found.")
    try:
        parsed = json.loads(row.value_text)
    except (TypeError, json.JSONDecodeError):
        parsed = row.value_text
    return {"success": True, "key": clean_key, "value": parsed}


def _validate_admin_settings_payload(raw_val: object) -> None:
    if isinstance(raw_val, str):
        try:
            raw_val = json.loads(raw_val)
        except (TypeError, json.JSONDecodeError):
            raise AppError(status.HTTP_400_BAD_REQUEST, "Admin settings must be a valid JSON object.")
    if not isinstance(raw_val, dict):
        raise AppError(status.HTTP_400_BAD_REQUEST, "Admin settings must be a JSON object.")
    policies = raw_val.get("policies")
    if policies is not None:
        if not isinstance(policies, dict):
            raise AppError(status.HTTP_400_BAD_REQUEST, "Leave policies must be an object.")
        for field, val in policies.items():
            try:
                num = float(val)
            except (TypeError, ValueError):
                raise AppError(
                    status.HTTP_400_BAD_REQUEST,
                    f"Invalid value for leave policy '{field}'; must be a non-negative number.",
                )
            if num < 0 or num != num or num in {float("inf"), float("-inf")}:
                raise AppError(
                    status.HTTP_400_BAD_REQUEST,
                    f"Invalid value for leave policy '{field}'; must be a non-negative number.",
                )


@router.put("/{key:path}")
async def put_state_entry(
    key: str,
    request: Request,
    user: CurrentUser = Depends(authenticate),
    db: Session = Depends(get_db),
):
    tenant_id = _state_scope(db, user)
    clean_key = unquote(key or "").strip()
    if not clean_key:
        raise AppError(status.HTTP_400_BAD_REQUEST, "State key is required.")

    body = await _parse_json_object(request)
    if "value" not in body or body["value"] is None:
        raise AppError(status.HTTP_400_BAD_REQUEST, "value is required.")

    _check_write(user, clean_key)
    raw_val = body["value"]
    if clean_key == "hrms-admin-settings":
        _validate_admin_settings_payload(raw_val)
    val_text = raw_val if isinstance(raw_val, str) else json.dumps(raw_val)
    changed = _upsert_entry(db, clean_key, val_text, user.employee_id, tenant_id)
    db.commit()
    request.state.skip_live_sync = not changed
    return {"success": True, "key": clean_key}


@router.delete("/{key:path}")
def delete_state_entry(
    key: str,
    user: CurrentUser = Depends(authenticate),
    db: Session = Depends(get_db),
):
    tenant_id = _state_scope(db, user)
    clean_key = unquote(key or "").strip()
    if not clean_key:
        raise AppError(status.HTTP_400_BAD_REQUEST, "State key is required.")

    _check_write(user, clean_key)
    scoped_key = storage_key(tenant_id, clean_key, user.employee_id)
    row = db.get(DashboardState, scoped_key)
    if row:
        if row.tenant_id != tenant_id:
            raise AppError(status.HTTP_403_FORBIDDEN, "Access denied.")
        db.delete(row)
        db.commit()
    return {"success": True, "key": clean_key}
