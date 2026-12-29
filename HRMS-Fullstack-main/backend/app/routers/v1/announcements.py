"""Company announcement publishing and feed endpoints."""

from __future__ import annotations

import json
import secrets
import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, object_session

from app.core.database import get_db
from app.core.live_sync import live_sync_broker
from app.core.security import (
    COMPANY_TZ,
    AppError,
    CurrentUser,
    authenticate,
    require_verified_tenant_context,
)
from app.deps import require_permission
from app.models.core import Announcement, Employee, NotificationItem, Organization, WorkspaceProject
from app.services.field_rules import announcement_priority, announcement_status, load_json

# These roles may post announcements but not change what someone else posted.
OWN_ONLY_ROLES = {"MANAGER", "TEAM_LEAD", "EMPLOYEE", "IT_ADMIN"}
router = APIRouter(prefix="/announcements", tags=["Announcements"])


class AnnouncementCreate(BaseModel):
    title: str = Field(..., min_length=1)
    message: str = Field(..., min_length=1)
    audience: str = "ALL"
    priority: str = "Normal"
    category: str = "General"
    status: str = "Published"
    publishAt: str | None = None
    expiresAt: str | None = None
    meta: dict[str, Any] | None = None


class AnnouncementUpdate(BaseModel):
    title: str | None = None
    message: str | None = None
    audience: str | None = None
    priority: str | None = None
    category: str | None = None
    status: str | None = None
    publishAt: str | None = None
    expiresAt: str | None = None
    meta: dict[str, Any] | None = None


# These roles write announcements, so they also see drafts, scheduled items and every audience.
ANNOUNCEMENT_MANAGER_ROLES = {"ADMIN", "HR", "HR_ADMIN"}
_AUDIENCE_KINDS = {
    "all": "all", "all employees": "all", "everyone": "all", "company": "all",
    "departments": "departments", "department": "departments", "specific department": "departments",
    "specific departments": "departments",
    "employees": "employees", "selected": "employees", "selected employees": "employees", "selected people": "employees",
    "roles": "roles", "designations": "designations", "projects": "projects", "my team": "employees",
}


def _audience(ann: Announcement) -> tuple[str, set[str]]:
    """Turn the ways HR, Admin and Manager describe an audience into one kind and its values."""
    meta = load_json(ann.meta_json, {})
    chosen = meta.get("audience") if isinstance(meta.get("audience"), dict) else {}
    kind = _AUDIENCE_KINDS.get(str(ann.audience or chosen.get("type") or "ALL").strip().casefold())
    values = {
        "departments": meta.get("targetDepartments"),
        "employees": meta.get("targetEmployeeIds") or meta.get("recipients"),
        "roles": meta.get("targetRoles"),
        "designations": meta.get("targetDesignations"),
        "projects": meta.get("targetProjects"),
    }.get(kind or "") or chosen.get("values") or []
    if kind is None:
        # An audience written as a plain name is a department name.
        kind, values = "departments", [ann.audience]
    ids = {str(v.get("id") or v.get("name") if isinstance(v, dict) else v).strip().casefold() for v in values}
    return kind, ids - {"", "none"}


def _is_addressed_to(ann: Announcement, employee: Employee, project_members: set[str] | None = None) -> bool:
    kind, values = _audience(ann)
    if kind == "all":
        return True
    if kind == "employees":
        return employee.id.casefold() in values
    if kind == "departments":
        return (employee.department or "").strip().casefold() in values
    if kind == "roles":
        role = (employee.role or "").strip().casefold()
        return role in values or role.replace("_", " ") in values
    if kind == "designations":
        return (employee.designation or "").strip().casefold() in values
    if project_members is None:
        session = object_session(ann)
        project_members = _project_member_ids(session, ann.tenant_id, values) if session else set()
    return employee.id in project_members


def _project_member_ids(db: Session, tenant_id: str, names: set[str]) -> set[str]:
    members: set[str] = set()
    for project in db.scalars(select(WorkspaceProject).where(WorkspaceProject.tenant_id == tenant_id)).all():
        if {project.id.casefold(), project.name.casefold(), project.code.casefold()} & names:
            members.add(project.lead_id)
            members.update(
                str(m.get("id") or "") for m in load_json(project.members_json, []) if isinstance(m, dict)
            )
    return members


def _notify_audience(db: Session, ann: Announcement, tenant_id: str) -> None:
    """Notify everyone only when the announcement is for everyone; otherwise only the people it names."""
    kind, values = _audience(ann)
    if kind == "all":
        targets = ["ALL"]
    else:
        project_members = _project_member_ids(db, tenant_id, values) if kind == "projects" else None
        staff = db.scalars(
            select(Employee)
            .join(Organization, Employee.organization_id == Organization.id)
            .where(Organization.tenant_id == tenant_id, Employee.is_active == 1)
        ).all()
        if kind == "employees" and values - {e.id.casefold() for e in staff}:
            raise AppError(status.HTTP_404_NOT_FOUND, "One of the selected employees was not found in your organization.")
        targets = [e.id for e in staff if _is_addressed_to(ann, e, project_members)]
        if not targets:
            raise AppError(status.HTTP_400_BAD_REQUEST, "No active employees match the selected audience.")
    for target in targets:
        db.add(
            NotificationItem(
                id=f"NOTIF_{uuid.uuid4().hex[:12]}",
                employee_id=target,
                category="announcement",
                icon="megaphone",
                title=ann.title,
                message=ann.message,
                is_read=0,
                meta_json=json.dumps({
                    "announcementId": ann.id,
                    "priority": ann.priority,
                    "category": ann.category,
                    "tenantId": tenant_id,
                }),
            )
        )


def _parse_when(value: str | None, *, end_of_day: bool = False) -> datetime | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    if len(raw) == 10 and end_of_day:
        parsed = parsed.replace(hour=23, minute=59, second=59)
    # Dates typed without a time zone are company time.
    return parsed.replace(tzinfo=COMPANY_TZ) if parsed.tzinfo is None else parsed


def _initial_status(payload: AnnouncementCreate) -> str:
    wanted = announcement_status(payload.status)
    due = _parse_when(payload.publishAt)
    if wanted == "Scheduled" and (due is None or due <= datetime.now(timezone.utc)):
        return "Published"
    return wanted


def publish_due_announcements(db: Session, tenant_id: str) -> None:
    """Publish scheduled announcements whose time has come, whoever happens to be signed in."""
    now = datetime.now(timezone.utc)
    changed = False
    for ann in db.scalars(
        select(Announcement).where(Announcement.tenant_id == tenant_id, func.lower(Announcement.status) == "scheduled")
    ).all():
        due = _parse_when(ann.publish_at)
        if due is None or due > now:
            continue
        # Only one request may move a row from Scheduled to Published, so nobody is notified twice.
        claimed = db.execute(
            update(Announcement)
            .where(Announcement.id == ann.id, func.lower(Announcement.status) == "scheduled")
            .values(status="Published")
        ).rowcount
        if claimed:
            db.refresh(ann)
            try:
                _notify_audience(db, ann, tenant_id)
            except AppError:
                pass  # The chosen people have left. The announcement is still published.
            changed = True
    if changed:
        db.commit()
        live_sync_broker.bump({"announcements", "notifications"})


def _author_name(db: Session, ann: Announcement) -> str | None:
    author = db.get(Employee, ann.created_by) if ann.created_by else None
    return author.name if author else None


def _serialize_announcement(a: Announcement, author_name: str | None = None) -> dict[str, Any]:
    return {
        "id": a.id,
        "title": a.title,
        "message": a.message,
        "content": a.message,
        "description": a.message,
        "audience": a.audience,
        "priority": announcement_priority(a.priority),
        "category": a.category,
        "status": announcement_status(a.status),
        "publishAt": a.publish_at,
        "expiresAt": a.expires_at,
        "meta": json.loads(a.meta_json or "{}"),
        "createdBy": author_name or a.created_by,
        "createdById": a.created_by,
        "authorName": author_name or a.created_by,
        "createdAt": a.created_at,
    }


@router.get("")
def list_announcements(
    user: CurrentUser = Depends(authenticate),
    db: Session = Depends(get_db),
):
    tenant_id = require_verified_tenant_context(db, user)
    publish_due_announcements(db, tenant_id)
    rows = db.scalars(
        select(Announcement)
        .where(Announcement.tenant_id == tenant_id)
        .order_by(Announcement.created_at.desc())
    ).all()
    me = db.get(Employee, user.employee_id)
    is_publisher = (user.role or "").strip().upper() in ANNOUNCEMENT_MANAGER_ROLES
    now = datetime.now(timezone.utc)
    names = dict(
        db.execute(select(Employee.id, Employee.name).where(Employee.id.in_({a.created_by for a in rows if a.created_by}))).all()
    )
    items = []
    for a in rows:
        if a.created_by != user.employee_id and not is_publisher:
            # Staff see only published, current announcements that are addressed to them.
            expires = _parse_when(a.expires_at, end_of_day=True)
            if announcement_status(a.status) != "Published" or (expires and expires < now):
                continue
            if me is None or not _is_addressed_to(a, me):
                continue
        items.append(_serialize_announcement(a, names.get(a.created_by)))
    return {"count": len(items), "data": items}


@router.post("", status_code=status.HTTP_201_CREATED)
def create_announcement(
    payload: AnnouncementCreate,
    user: CurrentUser = Depends(require_permission("Announcements", "Create Announcement")),
    db: Session = Depends(get_db),
):
    tenant_id = require_verified_tenant_context(db, user)
    ann = Announcement(
        id=f"ANN_{secrets.token_hex(4)}",
        title=payload.title.strip(),
        message=payload.message.strip(),
        audience=payload.audience.strip() or "ALL",
        priority=announcement_priority(payload.priority),
        category=payload.category.strip() or "General",
        status=_initial_status(payload),
        tenant_id=tenant_id,
        publish_at=payload.publishAt,
        expires_at=payload.expiresAt,
        meta_json=json.dumps(payload.meta or {}),
        created_by=user.employee_id,
    )
    db.add(ann)
    if ann.status == "Published":
        _notify_audience(db, ann, tenant_id)
    db.commit()
    return {"success": True, "id": ann.id, "data": _serialize_announcement(ann, _author_name(db, ann))}


@router.patch("/{ann_id}")
def update_announcement(
    ann_id: str,
    payload: AnnouncementUpdate,
    user: CurrentUser = Depends(require_permission("Announcements", "Edit Announcement")),
    db: Session = Depends(get_db),
):
    tenant_id = require_verified_tenant_context(db, user)
    ann = db.get(Announcement, ann_id)
    if not ann or ann.tenant_id != tenant_id:
        raise AppError(status.HTTP_404_NOT_FOUND, "Announcement not found.")
    if user.role in OWN_ONLY_ROLES and ann.created_by != user.employee_id:
        raise AppError(status.HTTP_403_FORBIDDEN, "You can only change announcements that you created.")
    if payload.title is not None:
        ann.title = payload.title.strip()
    if payload.message is not None:
        ann.message = payload.message.strip()
    if payload.audience is not None:
        ann.audience = payload.audience.strip()
    if payload.priority is not None:
        ann.priority = announcement_priority(payload.priority)
    if payload.category is not None:
        ann.category = payload.category.strip()
    prev_status = ann.status
    if payload.status is not None:
        ann.status = announcement_status(payload.status)
    if payload.publishAt is not None:
        ann.publish_at = payload.publishAt
    if payload.expiresAt is not None:
        ann.expires_at = payload.expiresAt
    if payload.meta is not None:
        merged = json.loads(ann.meta_json or "{}")
        merged.update(payload.meta)
        ann.meta_json = json.dumps(merged)
    if prev_status != "Published" and ann.status == "Published":
        _notify_audience(db, ann, tenant_id)
    db.commit()
    return {"success": True, "data": _serialize_announcement(ann, _author_name(db, ann))}


@router.delete("/{ann_id}")
def delete_announcement(
    ann_id: str,
    user: CurrentUser = Depends(require_permission("Announcements", "Delete Announcement")),
    db: Session = Depends(get_db),
):
    tenant_id = require_verified_tenant_context(db, user)
    ann = db.get(Announcement, ann_id)
    if not ann or ann.tenant_id != tenant_id:
        raise AppError(status.HTTP_404_NOT_FOUND, "Announcement not found.")
    if user.role in OWN_ONLY_ROLES and ann.created_by != user.employee_id:
        raise AppError(status.HTTP_403_FORBIDDEN, "You can only change announcements that you created.")
    db.delete(ann)
    db.commit()
    return {"success": True, "id": ann_id}
