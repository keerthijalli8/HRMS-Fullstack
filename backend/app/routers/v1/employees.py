"""Employee directory and profile management endpoints."""

from __future__ import annotations

import json
import secrets
from typing import Any

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import (
    HR_ROLES,
    AppError,
    CurrentUser,
    _canonical_role,
    authenticate,
    active_task_assignee_filters,
    get_task_team_employee_ids,
    hash_pbkdf2_password,
    require_hr,
    require_roles,
    require_tenant_context,
    revoke_employee_sessions,
)
from app.deps import require_permission
from app.models.core import Employee, NotificationItem, Organization, UserAccount
from app.services.email_delivery import send_employee_credentials_email
from app.services.field_rules import profile_changes, profile_view

VALID_SYSTEM_ROLES = {
    "EMPLOYEE",
    "TEAM_LEAD",
    "MANAGER",
    "HR",
    "HR_ADMIN",
    "IT_ADMIN",
    "ADMIN",
    "TENANT_ADMIN",
    "SUPER_ADMIN",
}


def _normalize_system_role(raw_role: str | None, actor: CurrentUser) -> str:
    normalized = (raw_role or "").strip().upper()
    if normalized not in VALID_SYSTEM_ROLES:
        raise AppError(
            status.HTTP_400_BAD_REQUEST,
            f"Invalid system role '{raw_role}'. Must be one of: {', '.join(sorted(VALID_SYSTEM_ROLES))}.",
        )
    canonical = _canonical_role(normalized)
    actor_canonical = _canonical_role(actor.role)
    if canonical == "SUPER_ADMIN" and actor_canonical != "SUPER_ADMIN":
        raise AppError(
            status.HTTP_403_FORBIDDEN,
            "Only Super Admin can assign the platform role.",
            {"code": "PLATFORM_ROLE_REQUIRED"},
        )
    if canonical == "ADMIN" and actor_canonical not in {"SUPER_ADMIN", "ADMIN"}:
        raise AppError(
            status.HTTP_403_FORBIDDEN,
            "Only an Organization Admin can give someone the Admin role.",
            {"code": "ADMIN_ROLE_REQUIRED"},
        )
    return normalized


router = APIRouter(prefix="/employees", tags=["Employees"])


class EmployeeCreate(BaseModel):
    id: str | None = None
    name: str = Field(..., min_length=1)
    workEmail: str = Field(..., min_length=3)
    department: str = Field(..., min_length=1)
    designation: str = Field(..., min_length=1)
    role: str = "EMPLOYEE"
    phone: str | None = None
    workMode: str = "office"
    joiningDate: str | None = None
    password: str | None = None
    profile: dict[str, Any] | None = None
    sendCredentialsEmail: bool = True
    loginUrl: str | None = None


class EmployeeUpdate(BaseModel):
    name: str | None = None
    workEmail: str | None = None
    department: str | None = None
    designation: str | None = None
    role: str | None = None
    isActive: int | None = None
    phone: str | None = None
    workMode: str | None = None
    joiningDate: str | None = None
    profile: dict[str, Any] | None = None


# Bank, identity and salary details are only for HR, Admin and the person themselves.
PRIVATE_PROFILE_KEYS = {
    "bank", "bankDetails", "bankAccount", "bankName", "accountNumber", "ifsc", "ifscCode",
    "pan", "panNumber", "aadhaar", "aadhar", "aadhaarNumber", "uan", "uanNumber", "pfNumber", "esiNumber",
    "salary", "salary_breakdown", "ctc", "passportNumber",
}
PRIVATE_PROFILE_ROLES = {"SUPER_ADMIN", "ADMIN", "HR", "HR_ADMIN"}


def _serialize_employee_for(e: Employee, user: CurrentUser) -> dict[str, Any]:
    data = _serialize_employee(e)
    if (user.role or "").strip().upper() not in PRIVATE_PROFILE_ROLES and e.id != user.employee_id:
        data["profile"] = {k: v for k, v in data["profile"].items() if k not in PRIVATE_PROFILE_KEYS}
    return data


def _serialize_employee(e: Employee) -> dict[str, Any]:
    return {
        "id": e.id,
        "name": e.name,
        "work_email": e.work_email,
        "department": e.department,
        "designation": e.designation,
        "role": e.role,
        "is_active": e.is_active,
        "face_enrolled": e.face_enrolled,
        "phone": e.phone,
        "work_mode": e.work_mode,
        "joining_date": e.joining_date,
        "profile": profile_view(json.loads(e.profile_json or "{}")),
        "created_at": e.created_at,
    }


def _tenant_scope(user: CurrentUser) -> str | None:
    if user.role == "SUPER_ADMIN":
        if not user.tenant_id:
            raise AppError(
                403,
                "An explicit tenant context is required for employee access.",
                {"code": "PLATFORM_SCOPE_REQUIRED"},
            )
        return user.tenant_id
    return require_tenant_context(user).tenant_id


def _employee_for_user(db: Session, employee_id: str, user: CurrentUser) -> Employee | None:
    tenant_id = _tenant_scope(user)
    if tenant_id is None:
        return db.get(Employee, employee_id)

    return db.scalars(
        select(Employee)
        .join(Employee.organization)
        .where(
            Employee.id == employee_id,
            Organization.tenant_id == tenant_id,
        )
    ).first()


def _creation_organization_id(user: CurrentUser) -> str:
    require_tenant_context(user)
    if not user.organization_id or user.organization_status is None or user.tenant_status is None:
        raise AppError(
            status.HTTP_403_FORBIDDEN,
            "An active organization and tenant are required to create employees.",
            {"code": "TENANT_CONTEXT_REQUIRED"},
        )
    if user.organization_status.strip().casefold() != "active":
        raise AppError(
            status.HTTP_403_FORBIDDEN,
            "Organization access is inactive.",
            {"code": "ORGANIZATION_INACTIVE"},
        )
    if user.tenant_status.strip().casefold() != "active":
        raise AppError(
            status.HTTP_403_FORBIDDEN,
            "Tenant access is inactive.",
            {"code": "TENANT_INACTIVE"},
        )
    return user.organization_id


@router.get("")
def list_employees(
    user: CurrentUser = Depends(authenticate),
    db: Session = Depends(get_db),
    includeInactive: bool = Query(default=False),
    taskAssignees: bool = Query(default=False),
    search: str | None = Query(default=None),
):
    tenant_id = _tenant_scope(user)
    stmt = select(Employee)
    # Never expose platform SUPER_ADMIN accounts as regular HR employees
    if (user.role or "").strip().upper() != "SUPER_ADMIN" or taskAssignees:
        stmt = stmt.where(func.upper(func.trim(Employee.role)) != "SUPER_ADMIN")
    if taskAssignees:
        role = (user.role or "").strip().upper()
        if role not in HR_ROLES and role != "TEAM_LEAD":
            raise AppError(status.HTTP_403_FORBIDDEN, "Only managers and HR can load task assignees.")
        stmt = stmt.where(*active_task_assignee_filters())
        if role in {"MANAGER", "TEAM_LEAD"}:
            employee_ids = [
                employee_id
                for employee_id in get_task_team_employee_ids(db, user)
                if employee_id != user.employee_id
            ]
            if not employee_ids:
                return {"count": 0, "data": []}
            stmt = stmt.where(Employee.id.in_(employee_ids))
    if tenant_id is not None:
        stmt = stmt.join(Employee.organization).where(Organization.tenant_id == tenant_id)
    if isinstance(search, str) and search.strip():
        pattern = f"%{search.strip()}%"
        stmt = stmt.where(
            or_(
                Employee.name.ilike(pattern),
                Employee.id.ilike(pattern),
                Employee.work_email.ilike(pattern),
                Employee.department.ilike(pattern),
                Employee.designation.ilike(pattern),
            )
        )
    rows = db.scalars(stmt.order_by(Employee.name.asc())).all()
    show_inactive = includeInactive and not taskAssignees
    items = [
        _serialize_employee_for(e, user)
        for e in rows
        if show_inactive or getattr(e, "is_active", 1) != 0
    ]
    return {"count": len(items), "data": items}


@router.get("/{employee_id}")
def get_employee(
    employee_id: str,
    user: CurrentUser = Depends(authenticate),
    db: Session = Depends(get_db),
):
    emp = _employee_for_user(db, employee_id, user)
    if not emp:
        raise AppError(status.HTTP_404_NOT_FOUND, "Employee not found.")
    return {"success": True, "data": _serialize_employee_for(emp, user)}


@router.post("/{employee_id}/sign-out-everywhere")
def sign_out_employee_everywhere(
    employee_id: str,
    user: CurrentUser = Depends(require_permission("Employees", "Edit Employee")),
    db: Session = Depends(get_db),
):
    """Admin action (web and mobile): end every session of one employee in the admin's own company."""
    emp = _employee_for_user(db, employee_id, user)
    if not emp:
        raise AppError(status.HTTP_404_NOT_FOUND, "Employee not found.")
    revoke_employee_sessions(db, emp.id, bump_token_version=True)
    db.commit()
    return {"success": True, "id": emp.id}


@router.post("", status_code=status.HTTP_201_CREATED)
def create_employee(
    payload: EmployeeCreate,
    user: CurrentUser = Depends(require_permission("Employees", "Add Employee")),
    db: Session = Depends(get_db),
):
    organization_id = _creation_organization_id(user)
    emp_id = (payload.id or f"EMP-{secrets.randbelow(8000) + 2000}").strip()
    work_email = payload.workEmail.strip().lower()
    normalized_role = _normalize_system_role(payload.role, user)

    if isinstance(db, Session):
        existing_emp = db.scalars(
            select(Employee).where(
                or_(
                    func.lower(Employee.id) == emp_id.lower(),
                    func.lower(Employee.work_email) == work_email,
                )
            )
        ).first()
        if existing_emp:
            raise AppError(
                status.HTTP_409_CONFLICT,
                f"Employee already exists with ID '{existing_emp.id}' or email '{existing_emp.work_email}'.",
            )

    emp = Employee(
        id=emp_id,
        name=payload.name.strip(),
        work_email=work_email,
        department=payload.department.strip(),
        designation=payload.designation.strip(),
        role=normalized_role,
        phone=payload.phone.strip() if payload.phone else None,
        work_mode=payload.workMode.strip().lower(),
        joining_date=payload.joiningDate,
        profile_json=json.dumps(profile_changes({}, payload.profile or {})),
        is_active=1,
        face_enrolled=0,
        organization_id=organization_id,
    )
    db.add(emp)
    if isinstance(db, Session):
        db.flush()
        existing_user = db.scalars(
            select(UserAccount).where(
                or_(
                    UserAccount.employee_id == emp_id,
                    func.lower(UserAccount.email) == work_email,
                )
            )
        ).first()
    else:
        existing_user = True
    created_initial_password: str | None = None
    if not existing_user:
        initial_password = (payload.password or "").strip() or secrets.token_urlsafe(12)
        created_initial_password = initial_password
        db.add(
            UserAccount(
                id=f"usr-{secrets.token_hex(6)}",
                employee_id=emp_id,
                email=work_email,
                password_hash=hash_pbkdf2_password(initial_password),
                role=normalized_role,
                face_login_policy="OPTIONAL",
                failed_face_attempts=0,
                is_locked=0,
            )
        )
        db.add(
            NotificationItem(
                id=f"notif_{secrets.token_hex(5)}",
                employee_id=emp_id,
                category="system",
                icon="user-check",
                title=f"Welcome to TechnoMold HRMS ({emp_id})",
                message=(
                    f"Your employee login account ({work_email}) has been activated for {payload.designation.strip()} ({payload.department.strip()})."
                ),
                is_read=0,
                meta_json=json.dumps({"employeeId": emp_id, "tenantId": organization_id}),
            )
        )

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise AppError(status.HTTP_400_BAD_REQUEST, f"Employee already exists or invalid data: {exc.orig}")

    email_result: dict[str, Any] = {
        "emailStatus": "skipped",
        "emailSent": False,
        "mailtoUrl": None,
        "emailMessage": None,
    }
    if created_initial_password and payload.sendCredentialsEmail:
        sent_meta = send_employee_credentials_email(
            to_email=work_email,
            employee_id=emp_id,
            employee_name=payload.name.strip(),
            department=payload.department.strip(),
            designation=payload.designation.strip(),
            role=normalized_role,
            initial_password=created_initial_password,
            joining_date=payload.joiningDate,
            login_url=payload.loginUrl,
        )
        email_result = {
            "emailStatus": sent_meta.get("emailStatus"),
            "emailSent": bool(sent_meta.get("emailSent")),
            "mailtoUrl": sent_meta.get("mailtoUrl"),
            "emailMessage": sent_meta.get("message"),
        }

    return {
        "success": True,
        "id": emp_id,
        "data": _serialize_employee(emp),
        **email_result,
    }


class SendCredentialsPayload(BaseModel):
    password: str | None = None
    loginUrl: str | None = None
    role: str | None = None


@router.post("/{employee_id}/send-credentials")
def send_or_reset_employee_credentials(
    employee_id: str,
    payload: SendCredentialsPayload,
    user: CurrentUser = Depends(require_permission("Employees", "Edit Employee")),
    db: Session = Depends(get_db),
):
    emp = _employee_for_user(db, employee_id, user)
    if not emp:
        raise AppError(status.HTTP_404_NOT_FOUND, "Employee not found.")

    target_canonical = _canonical_role(emp.role)
    actor_canonical = _canonical_role(user.role)
    if target_canonical == "SUPER_ADMIN" and actor_canonical != "SUPER_ADMIN":
        raise AppError(
            status.HTTP_403_FORBIDDEN,
            "Only Super Admin can reset platform account credentials.",
            {"code": "PLATFORM_ROLE_REQUIRED"},
        )
    if target_canonical == "ADMIN" and actor_canonical not in {"SUPER_ADMIN", "ADMIN"}:
        raise AppError(
            status.HTTP_403_FORBIDDEN,
            "Only an Organization Admin can reset an Admin account's credentials.",
            {"code": "ADMIN_ROLE_REQUIRED"},
        )

    initial_password = (payload.password or "").strip() or secrets.token_urlsafe(12)
    normalized_role = _normalize_system_role(payload.role, user) if payload.role else (emp.role or "EMPLOYEE")
    emp.is_active = 1
    emp.role = normalized_role

    user_account = db.scalars(
        select(UserAccount).where(
            or_(
                func.lower(UserAccount.employee_id) == emp.id.lower(),
                func.lower(UserAccount.email) == emp.work_email.lower(),
            )
        )
    ).first()
    if user_account:
        user_account.password_hash = hash_pbkdf2_password(initial_password)
        user_account.role = normalized_role
        user_account.is_locked = 0
        user_account.failed_face_attempts = 0
    else:
        db.add(
            UserAccount(
                id=f"usr-{secrets.token_hex(6)}",
                employee_id=emp.id,
                email=emp.work_email.lower(),
                password_hash=hash_pbkdf2_password(initial_password),
                role=normalized_role,
                face_login_policy="OPTIONAL",
                failed_face_attempts=0,
                is_locked=0,
            )
        )

    revoke_employee_sessions(db, emp.id, bump_token_version=True)
    db.commit()

    sent_meta = send_employee_credentials_email(
        to_email=emp.work_email,
        employee_id=emp.id,
        employee_name=emp.name,
        department=emp.department,
        designation=emp.designation,
        role=normalized_role,
        initial_password=initial_password,
        joining_date=emp.joining_date,
        login_url=payload.loginUrl,
    )
    return {
        "success": True,
        "id": emp.id,
        "data": _serialize_employee(emp),
        "emailStatus": sent_meta.get("emailStatus"),
        "emailSent": bool(sent_meta.get("emailSent")),
        "mailtoUrl": sent_meta.get("mailtoUrl"),
        "emailMessage": sent_meta.get("message"),
    }


def _change_work_email(db: Session, emp: Employee, value: str) -> None:
    """The work email is also the sign-in name, so both records move together."""
    email = value.strip().lower()
    if "@" not in email:
        raise AppError(status.HTTP_400_BAD_REQUEST, "Enter a valid work email address.")
    taken = db.scalars(select(Employee.id).where(func.lower(Employee.work_email) == email, Employee.id != emp.id)).first()
    account = db.scalars(select(UserAccount).where(UserAccount.employee_id == emp.id)).first()
    used = db.scalars(select(UserAccount).where(func.lower(UserAccount.email) == email)).first()
    if taken or (used and used.employee_id != emp.id):
        raise AppError(status.HTTP_409_CONFLICT, "Another account already uses this work email.")
    emp.work_email = email
    if account:
        account.email = email


@router.patch("/{employee_id}")
def update_employee(
    employee_id: str,
    payload: EmployeeUpdate,
    user: CurrentUser = Depends(require_permission("Employees", "Edit Employee")),
    db: Session = Depends(get_db),
):
    emp = _employee_for_user(db, employee_id, user)
    if not emp:
        raise AppError(status.HTTP_404_NOT_FOUND, "Employee not found.")

    if payload.name is not None:
        emp.name = payload.name.strip()
    if payload.workEmail is not None and payload.workEmail.strip().lower() != (emp.work_email or "").lower():
        _change_work_email(db, emp, payload.workEmail)
    if payload.department is not None:
        emp.department = payload.department.strip()
    if payload.designation is not None:
        emp.designation = payload.designation.strip()
    # Saving a form sends the role back even when nobody touched it.
    if payload.role is not None and payload.role.strip().upper() != (emp.role or "").strip().upper():
        if _canonical_role(emp.role) == "ADMIN":
            _normalize_system_role("ADMIN", user)
        normalized_role = _normalize_system_role(payload.role, user)
        emp.role = normalized_role
        user_account = db.scalars(
            select(UserAccount).where(UserAccount.employee_id == emp.id)
        ).first()
        if user_account:
            user_account.role = normalized_role
    if payload.isActive is not None:
        was_active = emp.is_active != 0
        emp.is_active = 1 if payload.isActive else 0
        if was_active != bool(payload.isActive) and isinstance(db, Session):
            user_account = db.scalars(
                select(UserAccount).where(UserAccount.employee_id == emp.id)
            ).first()
            if user_account:
                # Bringing someone back must also let them sign in again.
                user_account.is_locked = 0 if payload.isActive else 1
            if not payload.isActive:
                revoke_employee_sessions(db, emp.id, bump_token_version=True)
    if payload.phone is not None:
        emp.phone = payload.phone.strip()
    if payload.workMode is not None:
        emp.work_mode = payload.workMode.strip().lower()
    if payload.joiningDate is not None:
        emp.joining_date = payload.joiningDate
    if payload.profile is not None:
        merged = profile_changes(json.loads(emp.profile_json or "{}"), payload.profile)
        emp.profile_json = json.dumps(merged)

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise AppError(
            status.HTTP_409_CONFLICT,
            "An employee with this email or unique attribute already exists.",
        )
    return {"success": True, "id": emp.id, "data": _serialize_employee(emp)}


@router.delete("/{employee_id}")
def deactivate_employee(
    employee_id: str,
    user: CurrentUser = Depends(require_permission("Employees", "Delete Employee")),
    db: Session = Depends(get_db),
):
    emp = _employee_for_user(db, employee_id, user)
    if not emp:
        raise AppError(status.HTTP_404_NOT_FOUND, "Employee not found.")
    if emp.id.strip().lower() == (user.employee_id or "").strip().lower():
        raise AppError(status.HTTP_400_BAD_REQUEST, "You cannot delete your own account.")
    emp.is_active = 0
    if isinstance(db, Session):
        user_account = db.scalars(
            select(UserAccount).where(UserAccount.employee_id == emp.id)
        ).first()
        if user_account:
            user_account.is_locked = 1
        revoke_employee_sessions(db, emp.id, bump_token_version=True)
    db.commit()
    return {"success": True, "id": emp.id}
