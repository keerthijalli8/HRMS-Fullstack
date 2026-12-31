"""Attendance logs, punch-in/punch-out, and regularization endpoints."""

from __future__ import annotations

import json
import secrets
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.attendance_gps import (
    apply_punch_locations,
    enforce_office_geofence,
    normalize_work_mode,
    resolve_record_locations,
)
from app.core.database import get_db
from app.core.security import (
    AppError,
    CurrentUser,
    HR_ROLES,
    IST,
    LEADERSHIP_ROLES,
    authenticate,
    company_today,
    is_valid_iso_date,
    require_hr,
    require_leadership,
    record_platform_access,
    resolve_platform_scope,
    require_tenant_context,
    today_ist,
)
from app.models.core import (
    AttendanceRecord,
    AttendanceRegularization,
    AuditEvent,
    Employee,
    NotificationItem,
    Organization,
)
from app.services.restrictions_service import get_checkin_eligibility

router = APIRouter(prefix="/attendance", tags=["Attendance & Regularization"])


def _now_time_str() -> str:
    return datetime.now(IST).strftime("%I:%M %p")


def _tenant_id_for_user(user: CurrentUser) -> str:
    require_tenant_context(user)
    return user.tenant_id


def _employee_query_for_user(employee_id: str, tenant_id: str | None):
    stmt = select(Employee).where(func.lower(Employee.id) == employee_id.lower())
    if tenant_id is not None:
        stmt = stmt.join(Employee.organization).where(
            Organization.tenant_id == tenant_id
        )
    return stmt


def _scope_attendance_to_tenant(stmt, tenant_id: str | None):
    if tenant_id is None:
        return stmt
    return stmt.where(
        AttendanceRecord.employee_id.in_(
            select(Employee.id)
            .join(Employee.organization)
            .where(Organization.tenant_id == tenant_id)
        )
    )


def _scope_regularizations_to_tenant(stmt, tenant_id: str | None):
    if tenant_id is None:
        return stmt
    return stmt.where(
        AttendanceRegularization.employee_id.in_(
            select(Employee.id)
            .join(Employee.organization)
            .where(Organization.tenant_id == tenant_id)
        )
    )


class PunchPayload(BaseModel):
    workDate: str | None = None
    workMode: str = "office"
    location: dict[str, Any] | None = None
    checkInLocation: dict[str, Any] | None = None
    checkOutLocation: dict[str, Any] | None = None
    notes: str | None = None
    breakMinutes: int = 0


class BreakStartPayload(BaseModel):
    workDate: str | None = None
    type: str = "Break"
    reason: str | None = None
    start: str | None = None


class BreakEndPayload(BaseModel):
    workDate: str | None = None
    end: str | None = None
    breakMinutes: int | None = None


class RegularizationCreate(BaseModel):
    workDate: str = Field(..., min_length=8)
    issueType: str = Field(..., min_length=1)
    correctedCheckIn: str | None = None
    correctedCheckOut: str | None = None
    reason: str = Field(..., min_length=2)


class RegularizationReview(BaseModel):
    status: str = Field(..., min_length=3)
    comment: str | None = None


def _now_ist_iso() -> str:
    return datetime.now(IST).isoformat()


def _parse_breaks_list(raw_json: str | None) -> list[dict[str, Any]]:
    try:
        parsed = json.loads(raw_json or "[]")
        return [b for b in parsed if isinstance(b, dict)] if isinstance(parsed, list) else []
    except Exception:
        return []


def _find_active_break(breaks: list[dict[str, Any]]) -> dict[str, Any] | None:
    for item in reversed(breaks):
        if not item.get("end"):
            return item
    return None


def _calc_duration_seconds(start_val: Any, end_val: Any, fallback_dt: datetime | None = None) -> int:
    def _to_sec(val: Any) -> int | None:
        if val is None:
            return None
        s = str(val).strip()
        try:
            if "T" in s:
                return int(datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp())
        except Exception:
            pass
        parts = s.split(":")
        if len(parts) >= 2:
            try:
                hh = int(parts[0])
                mm = int(parts[1][:2])
                ss = int(parts[2][:2]) if len(parts) > 2 else 0
                if "PM" in s.upper() and hh < 12:
                    hh += 12
                elif "AM" in s.upper() and hh == 12:
                    hh = 0
                base = datetime.now(IST).replace(hour=hh, minute=mm, second=ss, microsecond=0)
                return int(base.timestamp())
            except Exception:
                return None
        return None

    s_sec = _to_sec(start_val)
    e_sec = _to_sec(end_val)
    if s_sec is not None and e_sec is not None:
        return max(1, e_sec - s_sec)
    if fallback_dt is not None and s_sec is not None:
        return max(1, int(fallback_dt.timestamp()) - s_sec)
    return 60


def _close_open_breaks(breaks: list[dict[str, Any]], end_iso: str) -> tuple[list[dict[str, Any]], int]:
    now_ist = datetime.now(IST)
    updated: list[dict[str, Any]] = []
    total_seconds = 0
    for item in breaks:
        entry = dict(item)
        if not entry.get("end"):
            entry["end"] = end_iso
            entry["endIso"] = end_iso
            dur_sec = _calc_duration_seconds(entry.get("startIso") or entry.get("start"), end_iso, now_ist)
            entry["durationSeconds"] = dur_sec
            entry["duration"] = max(1, dur_sec // 60)
            entry["durationMin"] = max(1, dur_sec // 60)
        else:
            dur_sec = int(entry.get("durationSeconds") or (int(entry.get("durationMin") or entry.get("duration") or 0) * 60))
        total_seconds += max(0, dur_sec)
        updated.append(entry)
    return updated, max(0, total_seconds // 60)


def _serialize_attendance(r: AttendanceRecord) -> dict[str, Any]:
    breaks = _parse_breaks_list(getattr(r, "breaks_json", "[]"))
    active_break = _find_active_break(breaks)
    check_in_loc, check_out_loc, unified_loc = resolve_record_locations(r)
    return {
        "id": r.id,
        "employeeId": r.employee_id,
        "workDate": r.work_date,
        "checkIn": r.check_in,
        "checkOut": r.check_out,
        "workMode": r.work_mode,
        "status": r.status,
        "notes": r.notes,
        "breakMinutes": r.break_minutes,
        "breaks": breaks,
        "activeBreak": active_break,
        "location": unified_loc,
        "checkInLocation": check_in_loc or None,
        "checkOutLocation": check_out_loc or None,
        "createdAt": r.created_at,
    }


# A person asks for this before the day, so there is no attendance to correct yet.
WFH_REQUEST = "Work from home request"


def _notify(db: Session, employee_id: str, title: str, message: str, reg: AttendanceRegularization, icon: str) -> None:
    db.add(
        NotificationItem(
            id=f"NOTIF_{secrets.token_hex(4)}", employee_id=employee_id, category="attendance", icon=icon,
            title=title, message=message, is_read=0,
            meta_json=json.dumps({"regularizationId": reg.id, "employeeId": reg.employee_id, "workDate": reg.work_date}),
        )
    )


def _serialize_reg(r: AttendanceRegularization) -> dict[str, Any]:
    return {
        "id": r.id,
        "employeeId": r.employee_id,
        "workDate": r.work_date,
        "date": r.work_date,
        "issueType": r.issue_type,
        "correctedCheckIn": r.corrected_check_in,
        "correctedCheckOut": r.corrected_check_out,
        "reason": r.reason,
        "status": r.status,
        "reviewedBy": r.reviewed_by,
        "reviewComment": r.review_comment,
        "createdAt": r.created_at,
    }


@router.get("")
def list_attendance(
    employeeId: str | None = Query(default=None),
    tenantId: str | None = Query(default=None),
    organizationId: str | None = Query(default=None),
    fromDate: str | None = Query(default=None),
    toDate: str | None = Query(default=None),
    user: CurrentUser = Depends(authenticate),
    db: Session = Depends(get_db),
):
    if (user.role or "").strip().upper() == "SUPER_ADMIN":
        tenant_id, organization_id = resolve_platform_scope(
            db, user, tenant_id=tenantId, organization_id=organizationId
        )
        record_platform_access(
            db, user, action="PLATFORM_ATTENDANCE_READ", module="Attendance",
            tenant_id=tenant_id, organization_id=organization_id,
        )
    else:
        tenant_id = _tenant_id_for_user(user)
        organization_id = user.organization_id
    requested_employee_id = (employeeId or "").strip()
    from_date = (fromDate or "").strip()
    to_date = (toDate or "").strip()

    if from_date and not is_valid_iso_date(from_date):
        raise AppError(status.HTTP_400_BAD_REQUEST, "fromDate must be YYYY-MM-DD.")
    if to_date and not is_valid_iso_date(to_date):
        raise AppError(status.HTTP_400_BAD_REQUEST, "toDate must be YYYY-MM-DD.")
    if from_date and to_date and from_date > to_date:
        raise AppError(status.HTTP_400_BAD_REQUEST, "fromDate cannot be after toDate.")

    is_hr = (
        (user.role or "").strip().upper() in LEADERSHIP_ROLES
        or (user.role or "").strip().upper() == "SUPER_ADMIN"
    ) and user.account_status == "ACTIVE"

    stmt = _scope_attendance_to_tenant(select(AttendanceRecord), tenant_id)
    if is_hr:
        if requested_employee_id:
            target_emp = db.scalars(
                _employee_query_for_user(requested_employee_id, tenant_id)
            ).first()
            if not target_emp:
                raise AppError(
                    status.HTTP_404_NOT_FOUND,
                    f"Employee '{requested_employee_id}' not found.",
                )
            stmt = stmt.where(AttendanceRecord.employee_id == target_emp.id)
    else:
        if requested_employee_id and requested_employee_id.lower() != user.employee_id.lower():
            raise AppError(
                status.HTTP_403_FORBIDDEN,
                "Access denied. You can only view your own attendance records.",
            )
        stmt = stmt.where(AttendanceRecord.employee_id == user.employee_id)

    if from_date:
        stmt = stmt.where(AttendanceRecord.work_date >= from_date)
    if to_date:
        stmt = stmt.where(AttendanceRecord.work_date <= to_date)

    rows = db.scalars(
        stmt.order_by(AttendanceRecord.work_date.desc(), AttendanceRecord.created_at.desc())
    ).all()
    if (user.role or "").strip().upper() == "SUPER_ADMIN":
        db.commit()
    items = [_serialize_attendance(r) for r in rows]
    return {"count": len(items), "data": items}


@router.post("/punch-in", status_code=status.HTTP_201_CREATED)
def punch_in(
    payload: PunchPayload,
    user: CurrentUser = Depends(authenticate),
    db: Session = Depends(get_db),
):
    tenant_id = _tenant_id_for_user(user)
    eligibility = get_checkin_eligibility(db, user.employee_id)
    if not eligibility.allowed:
        raise AppError(
            status.HTTP_403_FORBIDDEN,
            eligibility.message,
            code=eligibility.code,
            extra={"until": eligibility.until.isoformat() if eligibility.until else None},
        )
    if not user.can_check_in:
        raise AppError(status.HTTP_403_FORBIDDEN, "Check-in is restricted for your account.")

    work_date = payload.workDate or today_ist()
    if not is_valid_iso_date(work_date):
        raise AppError(status.HTTP_400_BAD_REQUEST, "workDate must be YYYY-MM-DD.")

    rec = db.scalars(
        select(AttendanceRecord).where(
            AttendanceRecord.employee_id == user.employee_id,
            AttendanceRecord.work_date == work_date,
        )
    ).first()

    if rec and rec.check_in:
        raise AppError(
            status.HTTP_409_CONFLICT,
            f"Already punched in for {work_date} at {rec.check_in}.",
            code="ALREADY_PUNCHED_IN",
        )

    canonical_work_mode = normalize_work_mode(payload.workMode)
    server_geofence = enforce_office_geofence(
        db,
        tenant_id,
        canonical_work_mode,
        payload.location,
        explicit_check_in=payload.checkInLocation,
    )

    now_time = _now_time_str()
    if rec:
        rec.check_in = now_time
        rec.work_mode = canonical_work_mode
        if payload.notes is not None:
            rec.notes = payload.notes
        apply_punch_locations(
            rec,
            payload.location,
            explicit_check_in=payload.checkInLocation,
            explicit_check_out=payload.checkOutLocation,
            is_check_in=True,
            server_geofence=server_geofence,
        )
    else:
        rec = AttendanceRecord(
            id=f"ATT_{secrets.token_hex(4)}",
            employee_id=user.employee_id,
            work_date=work_date,
            check_in=now_time,
            check_out=None,
            work_mode=canonical_work_mode,
            status="Present",
            notes=payload.notes,
            break_minutes=payload.breakMinutes,
        )
        apply_punch_locations(
            rec,
            payload.location,
            explicit_check_in=payload.checkInLocation,
            explicit_check_out=payload.checkOutLocation,
            is_check_in=True,
            server_geofence=server_geofence,
        )
        db.add(rec)

    db.commit()
    return {"success": True, "data": _serialize_attendance(rec)}


@router.post("/punch-out")
def punch_out(
    payload: PunchPayload,
    user: CurrentUser = Depends(authenticate),
    db: Session = Depends(get_db),
):
    _tenant_id_for_user(user)
    if not user.can_check_out:
        raise AppError(status.HTTP_403_FORBIDDEN, "Check-out is restricted for your account.")

    work_date = payload.workDate or today_ist()
    if not is_valid_iso_date(work_date):
        raise AppError(status.HTTP_400_BAD_REQUEST, "workDate must be YYYY-MM-DD.")
    if payload.breakMinutes is not None and payload.breakMinutes < 0:
        raise AppError(status.HTTP_400_BAD_REQUEST, "breakMinutes cannot be negative.")
    rec = db.scalars(
        select(AttendanceRecord).where(
            AttendanceRecord.employee_id == user.employee_id,
            AttendanceRecord.work_date == work_date,
        )
    ).first()
    if not rec or not rec.check_in:
        raise AppError(status.HTTP_400_BAD_REQUEST, "No active check-in record found for this date.")

    rec.check_out = _now_time_str()
    breaks = _parse_breaks_list(getattr(rec, "breaks_json", "[]"))
    if _find_active_break(breaks):
        closed_breaks, total_mins = _close_open_breaks(breaks, _now_ist_iso())
        rec.breaks_json = json.dumps(closed_breaks)
        rec.break_minutes = max(payload.breakMinutes or 0, total_mins, rec.break_minutes or 0)
    else:
        rec.break_minutes = payload.breakMinutes or rec.break_minutes
    if payload.notes is not None:
        rec.notes = payload.notes
    apply_punch_locations(
        rec,
        payload.location,
        explicit_check_in=payload.checkInLocation,
        explicit_check_out=payload.checkOutLocation,
        is_check_out=True,
    )
    db.commit()
    return {"success": True, "data": _serialize_attendance(rec)}


@router.post("/break-start")
def start_break(
    payload: BreakStartPayload,
    user: CurrentUser = Depends(authenticate),
    db: Session = Depends(get_db),
):
    _tenant_id_for_user(user)
    work_date = payload.workDate or today_ist()
    if not is_valid_iso_date(work_date):
        raise AppError(status.HTTP_400_BAD_REQUEST, "workDate must be YYYY-MM-DD.")

    rec = db.scalars(
        select(AttendanceRecord).where(
            AttendanceRecord.employee_id == user.employee_id,
            AttendanceRecord.work_date == work_date,
        )
    ).first()
    if not rec or not rec.check_in:
        raise AppError(status.HTTP_400_BAD_REQUEST, "Please check in before starting a break.")
    if rec.check_out:
        raise AppError(status.HTTP_400_BAD_REQUEST, "Cannot start a break after checking out.")

    breaks = _parse_breaks_list(getattr(rec, "breaks_json", "[]"))
    if _find_active_break(breaks):
        return {"success": True, "data": _serialize_attendance(rec)}

    now_iso = _now_ist_iso()
    start_val = (payload.start or "").strip() or now_iso
    breaks.append(
        {
            "id": f"brk-{secrets.token_hex(4)}",
            "type": (payload.type or "Break").strip() or "Break",
            "reason": (payload.reason or "").strip(),
            "start": start_val,
            "startIso": now_iso,
            "end": None,
            "duration": None,
            "durationSeconds": None,
        }
    )
    rec.breaks_json = json.dumps(breaks)
    db.commit()
    return {"success": True, "data": _serialize_attendance(rec)}


@router.post("/break-end")
def end_break(
    payload: BreakEndPayload,
    user: CurrentUser = Depends(authenticate),
    db: Session = Depends(get_db),
):
    _tenant_id_for_user(user)
    work_date = payload.workDate or today_ist()
    if not is_valid_iso_date(work_date):
        raise AppError(status.HTTP_400_BAD_REQUEST, "workDate must be YYYY-MM-DD.")

    rec = db.scalars(
        select(AttendanceRecord).where(
            AttendanceRecord.employee_id == user.employee_id,
            AttendanceRecord.work_date == work_date,
        )
    ).first()
    if not rec or not rec.check_in:
        raise AppError(status.HTTP_400_BAD_REQUEST, "No active attendance record found for this date.")

    breaks = _parse_breaks_list(getattr(rec, "breaks_json", "[]"))
    if not _find_active_break(breaks):
        return {"success": True, "data": _serialize_attendance(rec)}

    end_val = (payload.end or "").strip() or _now_ist_iso()
    closed_breaks, total_mins = _close_open_breaks(breaks, end_val)
    rec.breaks_json = json.dumps(closed_breaks)
    rec.break_minutes = max(payload.breakMinutes or 0, total_mins, rec.break_minutes or 0)
    db.commit()
    return {"success": True, "data": _serialize_attendance(rec)}


class AttendanceCorrection(BaseModel):
    employeeId: str = Field(..., min_length=1)
    workDate: str
    checkIn: str | None = None
    checkOut: str | None = None
    workMode: str = "office"
    status: str = "Present"
    reason: str = Field(..., min_length=10)


def _clock_label(value: str | None, field: str) -> str | None:
    raw = (value or "").strip()
    if not raw:
        return None
    for fmt in ("%H:%M", "%H:%M:%S", "%I:%M %p"):
        try:
            return datetime.strptime(raw.upper(), fmt).strftime("%I:%M %p")
        except ValueError:
            continue
    raise AppError(status.HTTP_400_BAD_REQUEST, f"{field} must be a time such as 09:30.")


@router.post("/corrections")
def correct_attendance(
    payload: AttendanceCorrection,
    user: CurrentUser = Depends(authenticate),
    db: Session = Depends(get_db),
):
    """HR or Admin sets one day's attendance. The old values and the reason go to the audit log."""
    if (user.role or "").strip().upper() not in {"ADMIN", "HR", "HR_ADMIN"}:
        raise AppError(status.HTTP_403_FORBIDDEN, "Only HR and Admin can correct attendance.")
    tenant_id = _tenant_id_for_user(user)
    if not is_valid_iso_date(payload.workDate):
        raise AppError(status.HTTP_400_BAD_REQUEST, "workDate must be YYYY-MM-DD.")
    if payload.workDate > company_today().isoformat():
        raise AppError(status.HTTP_400_BAD_REQUEST, "Attendance cannot be set for a future date.")
    employee = db.scalars(_employee_query_for_user(payload.employeeId.strip(), tenant_id)).first()
    if not employee:
        raise AppError(status.HTTP_404_NOT_FOUND, "Employee not found.")
    if employee.id == user.employee_id:
        raise AppError(status.HTTP_403_FORBIDDEN, "You cannot correct your own attendance.")

    record = db.scalars(
        select(AttendanceRecord).where(
            AttendanceRecord.employee_id == employee.id, AttendanceRecord.work_date == payload.workDate
        )
    ).first()
    before = {"status": record.status, "checkIn": record.check_in, "checkOut": record.check_out} if record else None
    if record is None:
        record = AttendanceRecord(id=f"ATT_{secrets.token_hex(4)}", employee_id=employee.id, work_date=payload.workDate)
        db.add(record)
    absent = payload.status.strip().casefold() == "absent"
    record.status = payload.status.strip()
    record.check_in = None if absent else _clock_label(payload.checkIn, "checkIn")
    record.check_out = None if absent else _clock_label(payload.checkOut, "checkOut")
    record.work_mode = payload.workMode.strip().lower() or "office"
    record.notes = f"Corrected by HR: {payload.reason.strip()}"
    actor = db.get(Employee, user.employee_id)
    db.add(
        AuditEvent(
            id=f"AUD_{secrets.token_hex(6)}",
            actor_id=user.employee_id,
            actor_name=actor.name if actor else user.email,
            category="Data changes",
            action="ATTENDANCE_CORRECTED",
            module="Attendance",
            entity_type="attendance",
            entity_id=record.id,
            summary=f"Attendance of {employee.name} for {payload.workDate} was corrected.",
            details_json=json.dumps({
                "employeeId": employee.id,
                "workDate": payload.workDate,
                "before": before,
                "after": {"status": record.status, "checkIn": record.check_in, "checkOut": record.check_out},
                "reason": payload.reason.strip(),
            }),
        )
    )
    db.commit()
    return {"success": True, "id": record.id, "data": _serialize_attendance(record)}


@router.get("/regularizations")
def list_regularizations(
    employeeId: str | None = Query(default=None),
    tenantId: str | None = Query(default=None),
    organizationId: str | None = Query(default=None),
    user: CurrentUser = Depends(authenticate),
    db: Session = Depends(get_db),
):
    if (user.role or "").strip().upper() == "SUPER_ADMIN":
        tenant_id, organization_id = resolve_platform_scope(
            db, user, tenant_id=tenantId, organization_id=organizationId
        )
        record_platform_access(
            db, user, action="PLATFORM_REGULARIZATION_READ", module="Attendance",
            tenant_id=tenant_id, organization_id=organization_id,
        )
    else:
        tenant_id = _tenant_id_for_user(user)
    requested_employee_id = (employeeId or "").strip()
    is_hr = (
        (user.role or "").strip().upper() in LEADERSHIP_ROLES
        or (user.role or "").strip().upper() == "SUPER_ADMIN"
    ) and user.account_status == "ACTIVE"

    stmt = _scope_regularizations_to_tenant(
        select(AttendanceRegularization), tenant_id
    )
    if is_hr:
        if requested_employee_id:
            target_emp = db.scalars(
                _employee_query_for_user(requested_employee_id, tenant_id)
            ).first()
            if not target_emp:
                raise AppError(
                    status.HTTP_404_NOT_FOUND,
                    f"Employee '{requested_employee_id}' not found.",
                )
            stmt = stmt.where(AttendanceRegularization.employee_id == target_emp.id)
    else:
        if requested_employee_id and requested_employee_id.lower() != user.employee_id.lower():
            raise AppError(
                status.HTTP_403_FORBIDDEN,
                "Access denied. You can only view your own regularization requests.",
            )
        stmt = stmt.where(AttendanceRegularization.employee_id == user.employee_id)
    rows = db.scalars(stmt.order_by(AttendanceRegularization.created_at.desc())).all()
    if (user.role or "").strip().upper() == "SUPER_ADMIN":
        db.commit()
    items = [_serialize_reg(r) for r in rows]
    return {"count": len(items), "data": items}


@router.post("/regularizations", status_code=status.HTTP_201_CREATED)
def submit_regularization(
    payload: RegularizationCreate,
    user: CurrentUser = Depends(authenticate),
    db: Session = Depends(get_db),
):
    _tenant_id_for_user(user)
    if not is_valid_iso_date(payload.workDate):
        raise AppError(status.HTTP_400_BAD_REQUEST, "workDate must be YYYY-MM-DD.")

    pending = db.scalars(
        select(AttendanceRegularization.id).where(
            AttendanceRegularization.employee_id == user.employee_id,
            AttendanceRegularization.work_date == payload.workDate,
            AttendanceRegularization.status == "Pending",
        )
    ).first()
    if pending:
        raise AppError(status.HTTP_409_CONFLICT, f"You already have a request waiting for approval for {payload.workDate}.")

    reg = AttendanceRegularization(
        id=f"REG_{secrets.token_hex(4)}",
        employee_id=user.employee_id,
        work_date=payload.workDate,
        issue_type=payload.issueType.strip(),
        corrected_check_in=payload.correctedCheckIn,
        corrected_check_out=payload.correctedCheckOut,
        reason=payload.reason.strip(),
        status="Pending",
    )
    db.add(reg)
    from app.routers.v1.leaves import approver_ids
    person = db.get(Employee, user.employee_id)
    name = person.name if person else user.employee_id
    for approver in approver_ids(db, user.tenant_id, user.employee_id):
        _notify(db, approver, f"{reg.issue_type}: {name}", f"{name} asked for approval for {reg.work_date}: {reg.reason}", reg, "clock")
    db.commit()
    return {"success": True, "id": reg.id, "data": _serialize_reg(reg)}


@router.delete("/regularizations/{reg_id}")
def withdraw_regularization(
    reg_id: str,
    user: CurrentUser = Depends(authenticate),
    db: Session = Depends(get_db),
):
    reg = db.get(AttendanceRegularization, reg_id)
    if not reg or reg.employee_id != user.employee_id:
        raise AppError(status.HTTP_404_NOT_FOUND, "Regularization request not found.")
    if reg.status != "Pending":
        raise AppError(status.HTTP_409_CONFLICT, f"Regularization request is already {reg.status}.")
    db.delete(reg)
    db.commit()
    return {"success": True, "id": reg_id}


@router.patch("/regularizations/{reg_id}")
def review_regularization(
    reg_id: str,
    payload: RegularizationReview,
    user: CurrentUser = Depends(require_leadership),
    db: Session = Depends(get_db),
):
    tenant_id = _tenant_id_for_user(user)
    reg = db.get(AttendanceRegularization, reg_id)
    if not reg:
        raise AppError(status.HTTP_404_NOT_FOUND, "Regularization request not found.")
    if tenant_id is not None and not db.scalars(
        _employee_query_for_user(reg.employee_id, tenant_id)
    ).first():
        raise AppError(status.HTTP_404_NOT_FOUND, "Regularization request not found.")
    if reg.employee_id == user.employee_id:
        raise AppError(status.HTTP_403_FORBIDDEN, "You cannot approve or reject your own regularization request.")
    role = (user.role or "").strip().upper()
    if role in {"MANAGER", "TEAM_LEAD"}:
        from app.core.security import get_task_team_employee_ids
        if reg.employee_id not in set(get_task_team_employee_ids(db, user)):
            raise AppError(status.HTTP_403_FORBIDDEN, "Regularization request is outside your authorized team scope.")
    if reg.status != "Pending":
        raise AppError(status.HTTP_409_CONFLICT, f"Regularization request is already {reg.status}.")
    normalized_status = payload.status.strip().title()
    if normalized_status not in {"Approved", "Rejected"}:
        raise AppError(status.HTTP_400_BAD_REQUEST, "Status must be Approved or Rejected.")

    reg.status = normalized_status
    reg.reviewed_by = user.employee_id
    reg.review_comment = payload.comment

    if normalized_status == "Approved":
        att = db.scalars(
            select(AttendanceRecord).where(
                AttendanceRecord.employee_id == reg.employee_id,
                AttendanceRecord.work_date == reg.work_date,
            )
        ).first()
        if reg.issue_type == WFH_REQUEST:
            if att:
                att.work_mode = "wfh"
        elif att:
            if reg.corrected_check_in:
                att.check_in = reg.corrected_check_in
            if reg.corrected_check_out:
                att.check_out = reg.corrected_check_out
            att.status = "Present"
        else:
            db.add(
                AttendanceRecord(
                    id=f"ATT_{secrets.token_hex(4)}",
                    employee_id=reg.employee_id,
                    work_date=reg.work_date,
                    check_in=reg.corrected_check_in or "09:30 AM",
                    check_out=reg.corrected_check_out or "06:30 PM",
                    work_mode="wfh" if "work from home" in reg.issue_type.lower() else "office",
                    status="Present",
                    notes=f"Regularized: {reg.issue_type}",
                )
            )

    comment = f" Comment: {reg.review_comment}" if reg.review_comment else ""
    _notify(
        db, reg.employee_id, f"{reg.issue_type} {normalized_status.lower()}",
        f"Your request for {reg.work_date} was {normalized_status.lower()}.{comment}", reg,
        "check-circle" if normalized_status == "Approved" else "x-circle",
    )
    db.commit()
    return {"success": True, "id": reg.id, "data": _serialize_reg(reg)}
