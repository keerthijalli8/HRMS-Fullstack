"""Shift templates and employee shift assignment endpoints."""

from __future__ import annotations

import json
import secrets
from datetime import date, timedelta

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import AppError, CurrentUser, HR_ROLES, LEADERSHIP_ROLES, authenticate, get_leave_accessible_employee_ids, is_valid_iso_date, require_hr, require_leadership, today_ist
from app.models.core import Employee, NotificationItem, Organization, Shift, ShiftAssignment, ShiftSwapRequest

router = APIRouter(prefix="/shifts", tags=["Shifts"])
_SWAP_TABLE_READY = False


def _ensure_swap_table(db: Session) -> None:
    global _SWAP_TABLE_READY
    if _SWAP_TABLE_READY:
        return
    ShiftSwapRequest.__table__.create(bind=db.get_bind(), checkfirst=True)
    _SWAP_TABLE_READY = True


class ShiftCreate(BaseModel):
    name: str = Field(..., min_length=1)
    code: str = Field(..., min_length=1)
    startTime: str = Field(..., min_length=3)
    endTime: str = Field(..., min_length=3)
    graceMinutes: int = Field(default=15, ge=0, le=120)
    breakMinutes: int = Field(default=60, ge=0, le=240)
    weeklyOffs: str = "Saturday, Sunday"
    description: str = ""
    shiftType: str = "Custom"
    workMode: str = "Office"


class ShiftUpdate(BaseModel):
    name: str | None = None
    startTime: str | None = None
    endTime: str | None = None
    graceMinutes: int | None = None
    breakMinutes: int | None = None
    weeklyOffs: str | None = None
    description: str | None = None
    shiftType: str | None = None
    workMode: str | None = None
    isActive: int | None = None


class ShiftAssignPayload(BaseModel):
    employeeId: str = Field(..., min_length=1)
    shiftId: str = Field(..., min_length=1)
    effectiveDate: str | None = None


class ShiftSwapCreate(BaseModel):
    targetDate: str = Field(..., min_length=8)
    requestedShift: str = Field(..., min_length=1)
    currentShift: str | None = None
    swapWithId: str | None = None
    swapWithName: str | None = None
    reason: str = Field(..., min_length=3)


class ShiftSwapReview(BaseModel):
    status: str = Field(..., min_length=3)
    comment: str | None = None


def _read_shift_meta(db: Session, tenant_id: str | None) -> dict[str, dict]:
    if not tenant_id:
        return {}
    org = db.scalars(
        select(Organization)
        .where(Organization.tenant_id == tenant_id)
        .order_by(Organization.created_at.asc())
    ).first()
    if not org:
        return {}
    cfg = json.loads(org.config_json or "{}")
    meta = cfg.get("shiftMeta")
    return meta if isinstance(meta, dict) else {}


def _write_shift_meta(db: Session, shift_id: str, data: dict, tenant_id: str | None) -> None:
    if not tenant_id:
        return
    org = db.scalars(
        select(Organization)
        .where(Organization.tenant_id == tenant_id)
        .order_by(Organization.created_at.asc())
    ).first()
    if not org:
        return
    cfg = json.loads(org.config_json or "{}")
    meta = cfg.get("shiftMeta") if isinstance(cfg.get("shiftMeta"), dict) else {}
    meta[shift_id] = {**(meta.get(shift_id) or {}), **data}
    cfg["shiftMeta"] = meta
    org.config_json = json.dumps(cfg)


PREDEFINED_SHIFTS = [
    {
        "name": "General Shift",
        "code": "GEN",
        "startTime": "09:00",
        "endTime": "18:00",
        "graceMinutes": 15,
        "breakMinutes": 60,
        "weeklyOffs": "Saturday, Sunday",
        "description": "Standard office shift (09:00 AM - 06:00 PM)",
        "shiftType": "General",
        "workMode": "Office",
    },
    {
        "name": "B Shift",
        "code": "BSH",
        "startTime": "14:00",
        "endTime": "23:00",
        "graceMinutes": 15,
        "breakMinutes": 60,
        "weeklyOffs": "Saturday, Sunday",
        "description": "Afternoon shift (02:00 PM - 11:00 PM)",
        "shiftType": "B Shift",
        "workMode": "Office",
    },
    {
        "name": "C Shift",
        "code": "CSH",
        "startTime": "22:00",
        "endTime": "07:00",
        "graceMinutes": 15,
        "breakMinutes": 60,
        "weeklyOffs": "Saturday, Sunday",
        "description": "Overnight shift (10:00 PM - 07:00 AM next day)",
        "shiftType": "C Shift",
        "workMode": "Office",
    },
]


def _parse_hhmm_minutes(value: str | None) -> int | None:
    try:
        parts = str(value or "").strip().split(":")
        if len(parts) < 2:
            return None
        return int(parts[0]) * 60 + int(parts[1])
    except Exception:
        return None


def _compute_shift_timing(start_time: str, end_time: str, break_minutes: int) -> tuple[bool, float]:
    start_m = _parse_hhmm_minutes(start_time)
    end_m = _parse_hhmm_minutes(end_time)
    if start_m is None or end_m is None:
        return False, 8.0
    is_overnight = end_m <= start_m
    span_m = (end_m + 24 * 60 - start_m) if is_overnight else (end_m - start_m)
    net_m = max(span_m - max(break_minutes, 0), 0)
    return is_overnight, round(net_m / 60.0, 2)


def _ensure_predefined_shifts(db: Session, tenant_id: str) -> None:
    try:
        _add_missing_predefined_shifts(db, tenant_id)
    except IntegrityError:
        # Another page asked at the same moment and added them first.
        db.rollback()


def _add_missing_predefined_shifts(db: Session, tenant_id: str) -> None:
    existing = db.scalars(select(Shift).where(Shift.tenant_id == tenant_id)).all()
    existing_names = {(s.name or "").strip().lower() for s in existing}
    existing_codes = {(s.code or "").strip().upper() for s in existing}
    created = False
    for spec in PREDEFINED_SHIFTS:
        if spec["name"].lower() in existing_names or spec["code"].upper() in existing_codes:
            continue
        shift = Shift(
            id=f"SHF_{secrets.token_hex(4)}",
            tenant_id=tenant_id,
            name=spec["name"],
            code=spec["code"],
            start_time=spec["startTime"],
            end_time=spec["endTime"],
            grace_minutes=spec["graceMinutes"],
            work_mode=spec["workMode"],
            is_active=1,
        )
        db.add(shift)
        _write_shift_meta(
            db,
            shift.id,
            {
                "breakMinutes": spec["breakMinutes"],
                "weeklyOffs": spec["weeklyOffs"],
                "description": spec["description"],
                "shiftType": spec["shiftType"],
            },
            tenant_id,
        )
        existing_names.add(spec["name"].lower())
        existing_codes.add(spec["code"].upper())
        created = True
    if created:
        db.commit()


def _serialize_shift(s: Shift, meta: dict | None = None) -> dict:
    m = meta or {}
    break_minutes = int(m.get("breakMinutes", 60))
    is_overnight, duration_hours = _compute_shift_timing(s.start_time, s.end_time, break_minutes)
    return {
        "id": s.id,
        "name": s.name,
        "code": s.code,
        "startTime": s.start_time,
        "endTime": s.end_time,
        "isOvernight": is_overnight,
        "durationHours": duration_hours,
        "graceMinutes": s.grace_minutes,
        "breakMinutes": break_minutes,
        "weeklyOffs": m.get("weeklyOffs", "Saturday, Sunday"),
        "description": m.get("description", ""),
        "shiftType": m.get("shiftType", "General" if "general" in s.name.lower() else "Custom"),
        "workMode": s.work_mode,
        "isActive": bool(s.is_active),
        "createdAt": s.created_at,
    }


@router.get("")
def list_shifts(
    includeInactive: bool = Query(default=False),
    user: CurrentUser = Depends(authenticate),
    db: Session = Depends(get_db),
):
    from app.core.security import require_verified_tenant_context
    tenant_id = require_verified_tenant_context(db, user)
    _ensure_predefined_shifts(db, tenant_id)
    stmt = select(Shift).where(Shift.tenant_id == tenant_id, Shift.code != "WO")
    if not includeInactive:
        stmt = stmt.where(Shift.is_active == 1)
    rows = db.scalars(stmt.order_by(Shift.start_time.asc())).all()
    meta_map = _read_shift_meta(db, tenant_id)
    return {"count": len(rows), "data": [_serialize_shift(s, meta_map.get(s.id)) for s in rows]}


@router.post("", status_code=status.HTTP_201_CREATED)
def create_shift(
    payload: ShiftCreate,
    user: CurrentUser = Depends(require_hr),
    db: Session = Depends(get_db),
):
    from app.core.security import require_verified_tenant_context
    tenant_id = require_verified_tenant_context(db, user)
    clean_name = payload.name.strip()
    clean_code = payload.code.strip().upper()
    dup = db.scalars(
        select(Shift).where(
            Shift.tenant_id == tenant_id,
            (func.lower(Shift.name) == clean_name.lower()) | (func.upper(Shift.code) == clean_code),
        )
    ).first()
    if dup:
        raise AppError(status.HTTP_409_CONFLICT, f"Shift '{clean_name}' or code '{clean_code}' already exists.")
    shift = Shift(
        id=f"SHF_{secrets.token_hex(4)}",
        name=clean_name,
        code=clean_code,
        start_time=payload.startTime.strip(),
        end_time=payload.endTime.strip(),
        grace_minutes=payload.graceMinutes,
        work_mode=payload.workMode.strip(),
        tenant_id=tenant_id,
        is_active=1,
    )
    db.add(shift)
    meta = {
        "breakMinutes": payload.breakMinutes,
        "weeklyOffs": payload.weeklyOffs.strip() or "Saturday, Sunday",
        "description": payload.description.strip(),
        "shiftType": payload.shiftType.strip() or "Custom",
    }
    _write_shift_meta(db, shift.id, meta, tenant_id)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise AppError(status.HTTP_409_CONFLICT, "Shift name or code already exists.")
    return {"success": True, "id": shift.id, "data": _serialize_shift(shift, meta)}


@router.patch("/{shift_id}")
def update_shift(
    shift_id: str,
    payload: ShiftUpdate,
    user: CurrentUser = Depends(require_hr),
    db: Session = Depends(get_db),
):
    from app.core.security import require_verified_tenant_context
    tenant_id = require_verified_tenant_context(db, user)
    shift = db.get(Shift, shift_id)
    if not shift or shift.tenant_id != tenant_id:
        raise AppError(status.HTTP_404_NOT_FOUND, "Shift not found.")
    if payload.name is not None:
        shift.name = payload.name.strip()
    if payload.startTime is not None:
        shift.start_time = payload.startTime.strip()
    if payload.endTime is not None:
        shift.end_time = payload.endTime.strip()
    if payload.graceMinutes is not None:
        shift.grace_minutes = payload.graceMinutes
    if payload.workMode is not None:
        shift.work_mode = payload.workMode.strip()
    if payload.isActive is not None:
        shift.is_active = 1 if payload.isActive else 0
    meta_updates = {}
    if payload.breakMinutes is not None:
        meta_updates["breakMinutes"] = payload.breakMinutes
    if payload.weeklyOffs is not None:
        meta_updates["weeklyOffs"] = payload.weeklyOffs.strip()
    if payload.description is not None:
        meta_updates["description"] = payload.description.strip()
    if payload.shiftType is not None:
        meta_updates["shiftType"] = payload.shiftType.strip()
    if meta_updates:
        _write_shift_meta(db, shift.id, meta_updates, tenant_id)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise AppError(status.HTTP_409_CONFLICT, "Shift name or code already exists.")
    meta_map = _read_shift_meta(db, tenant_id)
    return {"success": True, "data": _serialize_shift(shift, meta_map.get(shift.id))}


@router.delete("/{shift_id}")
def delete_shift(
    shift_id: str,
    user: CurrentUser = Depends(require_hr),
    db: Session = Depends(get_db),
):
    from app.core.security import require_verified_tenant_context
    shift = db.get(Shift, shift_id)
    if not shift or shift.tenant_id != require_verified_tenant_context(db, user):
        raise AppError(status.HTTP_404_NOT_FOUND, "Shift not found.")
    if db.scalars(select(ShiftAssignment.id).where(ShiftAssignment.shift_id == shift_id).limit(1)).first():
        raise AppError(status.HTTP_409_CONFLICT, "People are assigned to this shift. Deactivate it instead.")
    db.delete(shift)
    db.commit()
    return {"success": True, "id": shift_id}


@router.get("/assignments")
def list_shift_assignments(
    employeeId: str | None = Query(default=None),
    user: CurrentUser = Depends(authenticate),
    db: Session = Depends(get_db),
):
    accessible_ids = set(get_leave_accessible_employee_ids(db, user) or [])
    stmt = select(ShiftAssignment, Shift).join(Shift, ShiftAssignment.shift_id == Shift.id).where(
        ShiftAssignment.employee_id.in_(accessible_ids)
    )
    if employeeId:
        target_id = employeeId.strip()
        if target_id not in accessible_ids:
            raise AppError(status.HTTP_404_NOT_FOUND, "Employee is outside the authorized shift scope.")
        stmt = stmt.where(ShiftAssignment.employee_id == target_id)

    rows = db.execute(stmt.order_by(ShiftAssignment.effective_date.desc())).all()
    from app.core.security import require_verified_tenant_context
    meta_map = _read_shift_meta(db, require_verified_tenant_context(db, user))
    data = [
        {
            "id": a.id,
            "employeeId": a.employee_id,
            "shiftId": a.shift_id,
            "effectiveDate": a.effective_date,
            "assignedBy": a.assigned_by,
            "shift": _serialize_shift(s, meta_map.get(s.id)),
            "createdAt": a.created_at,
        }
        for a, s in rows
    ]
    return {"count": len(data), "data": data}


@router.post("/assignments", status_code=status.HTTP_201_CREATED)
def assign_shift(
    payload: ShiftAssignPayload,
    user: CurrentUser = Depends(authenticate),
    db: Session = Depends(get_db),
):
    from app.core.security import require_verified_tenant_context
    role = (user.role or "").strip().upper()
    if role not in HR_ROLES and role != "MANAGER":
        raise AppError(status.HTTP_403_FORBIDDEN, "Only HR, Admin, or Manager can assign shifts.")
    tenant_id = require_verified_tenant_context(db, user)
    shift = db.scalars(
        select(Shift).where(
            Shift.tenant_id == tenant_id,
            (Shift.id == payload.shiftId.strip()) | (func.upper(Shift.code) == payload.shiftId.strip().upper()),
        )
    ).first()
    if not shift:
        raise AppError(status.HTTP_404_NOT_FOUND, "Shift not found.")
    accessible_ids = set(get_leave_accessible_employee_ids(db, user) or [])
    if payload.employeeId.strip() not in accessible_ids:
        raise AppError(status.HTTP_404_NOT_FOUND, "Employee is outside the authorized shift scope.")
    effective = payload.effectiveDate or today_ist()
    if not is_valid_iso_date(effective):
        raise AppError(status.HTTP_400_BAD_REQUEST, "effectiveDate must be YYYY-MM-DD.")

    assignment = ShiftAssignment(
        id=f"SHFA_{secrets.token_hex(4)}",
        employee_id=payload.employeeId.strip(),
        shift_id=shift.id,
        effective_date=effective,
        assigned_by=user.employee_id,
    )
    db.add(assignment)
    if assignment.employee_id != user.employee_id:
        _notify_shift(db, assignment.employee_id, "Shift assigned", f"You are on {shift.name} from {effective}.")
    db.commit()
    return {"success": True, "id": assignment.id, "shift": _serialize_shift(shift)}


# ---------- Weekly roster ----------
# An assignment applies from its date onward. A roster day (id starts with SHFD_) changes that one date only.

ROSTER_DAY_PREFIX = "SHFD_"
WEEK_OFF_CODE = "WO"
WEEK_DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


class RosterDay(BaseModel):
    employeeId: str = Field(..., min_length=1)
    date: str = Field(..., min_length=10)
    shiftCode: str = Field(..., min_length=1)


class RosterSave(BaseModel):
    days: list[RosterDay] = Field(..., min_length=1, max_length=5000)


def _week_off_shift(db: Session, tenant_id: str) -> Shift:
    """The inactive template that marks a rostered day off. It is hidden from the shift lists."""
    shift = db.scalars(select(Shift).where(Shift.tenant_id == tenant_id, Shift.code == WEEK_OFF_CODE)).first()
    if not shift:
        shift = Shift(
            id=f"SHF_{secrets.token_hex(4)}", name="Week off", code=WEEK_OFF_CODE, start_time="00:00", end_time="00:00",
            grace_minutes=0, work_mode="Office", tenant_id=tenant_id, is_active=0,
        )
        db.add(shift)
        db.flush()
    return shift


def _resolve_roster(db: Session, tenant_id: str, employee_ids: list[str], dates: list[str]) -> dict[str, dict[str, dict]]:
    shifts = db.scalars(select(Shift).where(Shift.tenant_id == tenant_id)).all()
    by_id = {s.id: s for s in shifts}
    meta_map = _read_shift_meta(db, tenant_id)
    default = next((s for s in shifts if s.code == "GEN" and s.is_active), None) or next(
        (s for s in shifts if s.is_active and s.code != WEEK_OFF_CODE), None
    )
    rows = db.scalars(
        select(ShiftAssignment)
        .where(ShiftAssignment.employee_id.in_(employee_ids), ShiftAssignment.effective_date <= dates[-1])
        .order_by(ShiftAssignment.effective_date.asc(), ShiftAssignment.created_at.asc())
    ).all()
    single_days: dict[tuple[str, str], Shift] = {}
    ongoing: dict[str, list[ShiftAssignment]] = {}
    for row in rows:
        if row.shift_id not in by_id:
            continue
        if row.id.startswith(ROSTER_DAY_PREFIX):
            single_days[(row.employee_id, row.effective_date)] = by_id[row.shift_id]
        else:
            ongoing.setdefault(row.employee_id, []).append(row)

    result: dict[str, dict[str, dict]] = {}
    for employee_id in employee_ids:
        days: dict[str, dict] = {}
        for day in dates:
            shift = single_days.get((employee_id, day))
            source = "roster"
            if not shift:
                current = [a for a in ongoing.get(employee_id, []) if a.effective_date <= day]
                shift = by_id[current[-1].shift_id] if current else default
                source = "assignment" if current else "default"
                offs = str((meta_map.get(shift.id) or {}).get("weeklyOffs", "Saturday, Sunday")) if shift else ""
                if WEEK_DAYS[date.fromisoformat(day).weekday()].lower() in offs.lower():
                    shift = None
            is_off = shift is None or shift.code == WEEK_OFF_CODE
            days[day] = {
                "code": WEEK_OFF_CODE if is_off else shift.code,
                "name": "Week off" if is_off else shift.name,
                "startTime": None if is_off else shift.start_time,
                "endTime": None if is_off else shift.end_time,
                "isWeekOff": is_off,
                "source": source,
            }
        result[employee_id] = days
    return result


def _save_roster_days(db: Session, user: CurrentUser, tenant_id: str, days: list[tuple[str, str, str]]) -> None:
    """Store single roster days and tell each person whose roster changed."""
    shifts = {s.code.upper(): s for s in db.scalars(select(Shift).where(Shift.tenant_id == tenant_id)).all()}
    changed: dict[str, list[str]] = {}
    for employee_id, day, code in days:
        code = code.strip().upper()
        shift = _week_off_shift(db, tenant_id) if code == WEEK_OFF_CODE else shifts.get(code)
        if not shift or (code != WEEK_OFF_CODE and not shift.is_active):
            raise AppError(status.HTTP_400_BAD_REQUEST, f"Shift {code} is not available.")
        row = db.scalars(
            select(ShiftAssignment).where(
                ShiftAssignment.employee_id == employee_id,
                ShiftAssignment.effective_date == day,
                ShiftAssignment.id.startswith(ROSTER_DAY_PREFIX, autoescape=True),
            )
        ).first()
        if row and row.shift_id == shift.id:
            continue
        if row:
            row.shift_id = shift.id
            row.assigned_by = user.employee_id
        else:
            db.add(
                ShiftAssignment(
                    id=f"{ROSTER_DAY_PREFIX}{secrets.token_hex(6)}", employee_id=employee_id, shift_id=shift.id,
                    effective_date=day, assigned_by=user.employee_id,
                )
            )
        changed.setdefault(employee_id, []).append(day)
    for employee_id, dates in changed.items():
        if employee_id != user.employee_id:
            _notify_shift(db, employee_id, "Your roster changed", f"Your shift changed on {', '.join(sorted(dates))}.")


def _notify_shift(db: Session, employee_id: str, title: str, message: str) -> None:
    db.add(
        NotificationItem(
            id=f"NOTIF_{secrets.token_hex(4)}", employee_id=employee_id, category="shift", icon="calendar",
            title=title, message=message, is_read=0, meta_json="{}",
        )
    )


@router.get("/roster")
def get_roster(
    start: str = Query(...),
    end: str = Query(...),
    employeeId: str | None = Query(default=None),
    user: CurrentUser = Depends(authenticate),
    db: Session = Depends(get_db),
):
    """The shift of each person on each date, worked out in one place for every dashboard."""
    from app.core.security import require_verified_tenant_context
    tenant_id = require_verified_tenant_context(db, user)
    if not is_valid_iso_date(start) or not is_valid_iso_date(end) or end < start:
        raise AppError(status.HTTP_400_BAD_REQUEST, "Choose a valid start and end date.")
    span = (date.fromisoformat(end) - date.fromisoformat(start)).days
    if span > 62:
        raise AppError(status.HTTP_400_BAD_REQUEST, "Choose at most two months.")
    _ensure_predefined_shifts(db, tenant_id)
    accessible_ids = set(get_leave_accessible_employee_ids(db, user) or []) | {user.employee_id}
    if employeeId:
        if employeeId.strip() not in accessible_ids:
            raise AppError(status.HTTP_404_NOT_FOUND, "Employee is outside the authorized shift scope.")
        accessible_ids = {employeeId.strip()}
    people = db.scalars(
        select(Employee).where(Employee.id.in_(accessible_ids), Employee.is_active == 1).order_by(Employee.name.asc())
    ).all()
    dates = [(date.fromisoformat(start) + timedelta(days=i)).isoformat() for i in range(span + 1)]
    days = _resolve_roster(db, tenant_id, [p.id for p in people], dates)
    data = [
        {"employeeId": p.id, "name": p.name, "designation": p.designation, "department": p.department, "days": days[p.id]}
        for p in people
    ]
    return {"count": len(data), "dates": dates, "data": data}


@router.post("/roster")
def save_roster(
    payload: RosterSave,
    user: CurrentUser = Depends(authenticate),
    db: Session = Depends(get_db),
):
    from app.core.security import require_verified_tenant_context
    role = (user.role or "").strip().upper()
    if role not in HR_ROLES and role != "MANAGER":
        raise AppError(status.HTTP_403_FORBIDDEN, "Only HR, Admin, or a manager can change the roster.")
    tenant_id = require_verified_tenant_context(db, user)
    _ensure_predefined_shifts(db, tenant_id)
    accessible_ids = set(get_leave_accessible_employee_ids(db, user) or [])
    for day in payload.days:
        if day.employeeId not in accessible_ids:
            raise AppError(status.HTTP_404_NOT_FOUND, "Employee is outside the authorized shift scope.")
        if not is_valid_iso_date(day.date):
            raise AppError(status.HTTP_400_BAD_REQUEST, "Roster dates must be YYYY-MM-DD.")
        if day.date < today_ist():
            raise AppError(status.HTTP_400_BAD_REQUEST, "Past days cannot be changed.")
    _save_roster_days(db, user, tenant_id, [(d.employeeId, d.date, d.shiftCode) for d in payload.days])
    db.commit()
    return {"success": True, "saved": len(payload.days)}


def _shift_from_text(db: Session, tenant_id: str, text: str) -> Shift | None:
    """Swap requests hold the shift as text such as "Morning Shift (06:00 – 14:30)"."""
    wanted = text.split("(")[0].strip().lower().removesuffix(" shift")
    for shift in db.scalars(select(Shift).where(Shift.tenant_id == tenant_id, Shift.is_active == 1)).all():
        if wanted in {shift.code.lower(), shift.name.strip().lower().removesuffix(" shift")}:
            return shift
    return None


def _apply_swap(db: Session, user: CurrentUser, tenant_id: str, record: ShiftSwapRequest) -> None:
    """An approved request changes the roster for that date. In a swap the colleague takes the other shift."""
    if record.target_date < today_ist():
        return
    people = [record.employee_id] + ([record.swap_with_id] if record.swap_with_id else [])
    before = _resolve_roster(db, tenant_id, people, [record.target_date])
    requested = _shift_from_text(db, tenant_id, record.requested_shift)
    if record.swap_with_id:
        code = before[record.swap_with_id][record.target_date]["code"]
    elif requested:
        code = requested.code
    else:
        return
    days = [(record.employee_id, record.target_date, code)]
    if record.swap_with_id:
        days.append((record.swap_with_id, record.target_date, before[record.employee_id][record.target_date]["code"]))
    _save_roster_days(db, user, tenant_id, days)


def _serialize_swap(row: ShiftSwapRequest) -> dict:
    is_swap = bool(row.swap_with_id or (row.swap_with_name and not row.swap_with_name.lower().startswith("none")))
    return {
        "id": row.id,
        "employeeId": row.employee_id,
        "requesterName": row.employee_name or row.employee_id,
        "requesterRole": row.requester_role or "Employee",
        "type": "Swap" if is_swap else "Change",
        "date": row.target_date,
        "targetDate": row.target_date,
        "currentShift": row.current_shift or "General Shift",
        "requestedShift": row.requested_shift,
        "swapWithId": row.swap_with_id,
        "swapWithName": row.swap_with_name,
        "swapWith": row.swap_with_name or "None (Schedule change)",
        "reason": row.reason,
        "status": row.status,
        "reviewedBy": row.reviewed_by,
        "reviewComment": row.review_comment,
        "appliedOn": row.applied_on,
        "createdAt": row.created_at,
    }


@router.get("/swaps")
def list_shift_swaps(
    mine: bool = Query(default=False),
    user: CurrentUser = Depends(authenticate),
    db: Session = Depends(get_db),
):
    _ensure_swap_table(db)
    accessible_ids = set(get_leave_accessible_employee_ids(db, user) or [])
    stmt = select(ShiftSwapRequest).where(ShiftSwapRequest.employee_id.in_(accessible_ids))
    if mine or user.role.upper() not in (HR_ROLES | LEADERSHIP_ROLES):
        stmt = stmt.where(ShiftSwapRequest.employee_id == user.employee_id)
    rows = db.scalars(stmt.order_by(ShiftSwapRequest.created_at.desc())).all()
    data = [_serialize_swap(r) for r in rows]
    return {"count": len(data), "data": data}


@router.post("/swaps", status_code=status.HTTP_201_CREATED)
def create_shift_swap(
    payload: ShiftSwapCreate,
    user: CurrentUser = Depends(authenticate),
    db: Session = Depends(get_db),
):
    from app.core.security import require_verified_tenant_context, resolve_employee_tenant_context
    tenant_id = require_verified_tenant_context(db, user)
    _ensure_swap_table(db)
    target_date = payload.targetDate.strip()
    if not is_valid_iso_date(target_date):
        raise AppError(status.HTTP_400_BAD_REQUEST, "Target date must be YYYY-MM-DD.")
    reason = payload.reason.strip()
    if len(reason) < 3:
        raise AppError(status.HTTP_400_BAD_REQUEST, "Please provide a valid reason for the shift change.")

    requester = db.get(Employee, user.employee_id)
    swap_with_id = (payload.swapWithId or "").strip() or None
    swap_with_name = (payload.swapWithName or "").strip() or None
    if swap_with_id:
        if swap_with_id == user.employee_id:
            raise AppError(status.HTTP_400_BAD_REQUEST, "Cannot propose a shift swap with yourself.")
        colleague = db.get(Employee, swap_with_id)
        _, colleague_tenant = resolve_employee_tenant_context(db, colleague) if colleague else (None, None)
        if not colleague or not colleague_tenant or colleague_tenant.id != tenant_id:
            raise AppError(status.HTTP_403_FORBIDDEN, "Shift swap colleague must belong to your organization.")
        swap_with_name = f"{colleague.name} ({colleague.designation})"

    record = ShiftSwapRequest(
        id=f"SHSW_{secrets.token_hex(4)}",
        employee_id=user.employee_id,
        employee_name=requester.name if requester else (user.email or user.employee_id),
        requester_role=requester.designation if requester else user.role,
        target_date=target_date,
        current_shift=(payload.currentShift or "").strip() or "General Shift",
        requested_shift=payload.requestedShift.strip(),
        swap_with_id=swap_with_id,
        swap_with_name=swap_with_name,
        reason=reason,
        status="Pending",
        applied_on=today_ist(),
    )
    db.add(record)
    db.commit()
    return {"success": True, "id": record.id, "data": _serialize_swap(record)}


@router.post("/swaps/{swap_id}/withdraw")
def withdraw_shift_swap(
    swap_id: str,
    user: CurrentUser = Depends(authenticate),
    db: Session = Depends(get_db),
):
    _ensure_swap_table(db)
    record = db.get(ShiftSwapRequest, swap_id)
    if not record:
        raise AppError(status.HTTP_404_NOT_FOUND, "Shift swap request not found.")
    if record.employee_id != user.employee_id and user.role.upper() not in HR_ROLES:
        raise AppError(status.HTTP_403_FORBIDDEN, "You can only withdraw your own shift swap request.")
    if record.status != "Pending":
        raise AppError(status.HTTP_400_BAD_REQUEST, "Only pending shift swap requests can be withdrawn.")
    record.status = "Withdrawn"
    db.commit()
    return {"success": True, "data": _serialize_swap(record)}


@router.post("/swaps/{swap_id}/restore")
def restore_shift_swap(
    swap_id: str,
    user: CurrentUser = Depends(authenticate),
    db: Session = Depends(get_db),
):
    _ensure_swap_table(db)
    record = db.get(ShiftSwapRequest, swap_id)
    if not record:
        raise AppError(status.HTTP_404_NOT_FOUND, "Shift swap request not found.")
    if record.employee_id != user.employee_id and user.role.upper() not in HR_ROLES:
        raise AppError(status.HTTP_403_FORBIDDEN, "You can only restore your own shift swap request.")
    if record.status != "Withdrawn":
        raise AppError(status.HTTP_400_BAD_REQUEST, "Only withdrawn requests can be restored.")
    record.status = "Pending"
    db.commit()
    return {"success": True, "data": _serialize_swap(record)}


@router.post("/swaps/{swap_id}/review")
def review_shift_swap(
    swap_id: str,
    payload: ShiftSwapReview,
    user: CurrentUser = Depends(require_leadership),
    db: Session = Depends(get_db),
):
    _ensure_swap_table(db)
    record = db.get(ShiftSwapRequest, swap_id)
    if not record:
        raise AppError(status.HTTP_404_NOT_FOUND, "Shift swap request not found.")
    accessible_ids = set(get_leave_accessible_employee_ids(db, user) or [])
    if record.employee_id not in accessible_ids:
        raise AppError(status.HTTP_404_NOT_FOUND, "Shift swap request not found.")
    if record.swap_with_id and record.swap_with_id not in accessible_ids:
        raise AppError(
            status.HTTP_403_FORBIDDEN,
            "Swap colleague is outside your authorized team scope.",
        )
    if record.employee_id == user.employee_id:
        raise AppError(status.HTTP_403_FORBIDDEN, "You cannot approve or reject your own shift swap request.")
    if record.status != "Pending":
        raise AppError(status.HTTP_409_CONFLICT, f"Shift swap request is already {record.status}.")
    next_status = payload.status.strip().capitalize()
    if next_status not in {"Approved", "Rejected"}:
        raise AppError(status.HTTP_400_BAD_REQUEST, "Status must be Approved or Rejected.")
    record.status = next_status
    record.reviewed_by = user.employee_id
    record.review_comment = (payload.comment or "").strip() or None
    if next_status == "Approved":
        from app.core.security import require_verified_tenant_context
        _apply_swap(db, user, require_verified_tenant_context(db, user), record)
    _notify_shift(
        db, record.employee_id, f"Shift request {next_status.lower()}",
        f"Your shift request for {record.target_date} was {next_status.lower()}."
        + (f" {record.review_comment}" if record.review_comment else ""),
    )
    db.commit()
    return {"success": True, "data": _serialize_swap(record)}
