"""Performance reviews, OKR goals, peer feedback, and appraisals endpoints."""

from __future__ import annotations

import json
import secrets
from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import (
    AppError,
    CurrentUser,
    LEADERSHIP_ROLES,
    authenticate,
    company_today,
    get_task_team_employee_ids,
    resolve_employee_tenant_context,
    require_verified_tenant_context,
)
from app.deps import assert_permission
from app.models.core import (
    Employee,
    NotificationItem,
    Organization,
    PerformanceKpi,
    PerformanceReview,
    TenantRecord,
    utc_now_str,
)
from app.services.field_rules import feedback_items, review_score, review_status

router = APIRouter(prefix="/performance", tags=["Performance & OKRs"])


class PerformanceCreate(BaseModel):
    employeeId: str | None = None
    employeeName: str | None = None
    department: str | None = None
    cycle: str = "Q3 FY27"
    overallScore: float = 0.0
    rating: str = "Meets Expectations"
    goals: list[dict[str, Any]] | None = None
    feedback: list[dict[str, Any]] | None = None
    addFeedback: dict[str, Any] | None = None
    selfReview: dict[str, Any] | None = None
    status: str = "Active"


class PerformanceUpdate(BaseModel):
    overallScore: float | None = None
    rating: str | None = None
    goals: list[dict[str, Any]] | None = None
    feedback: list[dict[str, Any]] | None = None
    addFeedback: dict[str, Any] | None = None
    selfReview: dict[str, Any] | None = None
    status: str | None = None


class PerformanceKpiCreate(BaseModel):
    employeeId: str = Field(min_length=1)
    name: str = Field(min_length=1, max_length=200)
    description: str | None = None
    targetValue: float = Field(gt=0, allow_inf_nan=False)
    actualValue: float = Field(default=0, ge=0, allow_inf_nan=False)
    unit: str = Field(default="", max_length=40)
    evaluationPeriod: str = Field(min_length=1, max_length=80)
    dueDate: date


class PerformanceKpiUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = None
    targetValue: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    actualValue: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    unit: str | None = Field(default=None, max_length=40)
    evaluationPeriod: str | None = Field(default=None, min_length=1, max_length=80)
    dueDate: date | None = None


def _serialize_perf(r: PerformanceReview) -> dict[str, Any]:
    return {
        "id": r.id,
        "employeeId": r.employee_id,
        "employeeName": r.employee_name or r.employee_id,
        "department": r.department or "",
        "cycle": r.cycle,
        "overallScore": review_score(r.overall_score),
        "starRating": round(review_score(r.overall_score) / 20, 1),
        "rating": r.rating,
        "goals": json.loads(r.goals_json or "[]"),
        "feedback": feedback_items(json.loads(r.feedback_json or "[]")),
        "selfReview": json.loads(r.self_review_json or "{}"),
        "status": review_status(r.status),
        "reviewedBy": r.reviewed_by,
        "createdAt": r.created_at,
    }


def _performance_employee_ids(db: Session, user: CurrentUser) -> set[str]:
    role = (user.role or "").strip().upper()
    tenant_id = require_verified_tenant_context(db, user)
    stmt = (
        select(Employee.id)
        .join(Organization, Employee.organization_id == Organization.id)
        .join(TenantRecord, Organization.tenant_id == TenantRecord.id)
        .where(
            Organization.tenant_id == tenant_id,
            func.lower(func.trim(Organization.status)) == "active",
            func.lower(func.trim(TenantRecord.status)) == "active",
            Employee.is_active == 1,
            func.upper(Employee.employment_status) == "ACTIVE",
        )
    )
    if role == "MANAGER":
        accessible_ids = set(get_task_team_employee_ids(db, user))
        accessible_ids.add(user.employee_id)
        return set(db.scalars(stmt.where(Employee.id.in_(accessible_ids))).all()) if accessible_ids else set()
    if role == "TEAM_LEAD":
        accessible_ids = set(get_task_team_employee_ids(db, user))
        accessible_ids.add(user.employee_id)
        return set(db.scalars(stmt.where(Employee.id.in_(accessible_ids))).all()) if accessible_ids else set()
    if role not in {"ADMIN", "HR", "HR_ADMIN"}:
        stmt = stmt.where(Employee.id == user.employee_id)
    return set(db.scalars(stmt).all())


def _reviewer_name(db: Session, user: CurrentUser) -> str:
    me = db.get(Employee, user.employee_id)
    return me.name if me else user.email


def _apply_feedback(
    review: PerformanceReview,
    payload: PerformanceCreate | PerformanceUpdate,
    user: CurrentUser,
    reviewer_name: str,
) -> None:
    """Add or update this reviewer's feedback. Entries written by other people are always kept."""
    if payload.feedback is None and payload.addFeedback is None:
        return
    stored = feedback_items(json.loads(review.feedback_json or "[]"))

    def signed(item: dict[str, Any]) -> dict[str, Any]:
        row = {k: v for k, v in item.items() if k != "id" or str(v) in {str(s["id"]) for s in stored}}
        row.setdefault("id", f"FB_{secrets.token_hex(4)}")
        row["authorId"] = user.employee_id
        if not (row.get("giver") or row.get("author")) or "author" in row and row["author"] in {"Admin", "Manager"}:
            row["giver"] = row["author"] = reviewer_name
        if not (row.get("date") or row.get("createdAt")):
            row["date"] = row["createdAt"] = utc_now_str()
        return feedback_items([row])[0]

    if payload.feedback is not None:
        others = [s for s in stored if s.get("authorId") != user.employee_id]
        known = {(s["content"], str(s["giver"])) for s in others} | {("id", str(s["id"])) for s in others}
        mine = [
            signed(item) for item in feedback_items(payload.feedback)
            if item["content"]
            and (item["content"], str(item["giver"])) not in known
            and ("id", str(item["id"])) not in known
        ]
        stored = others + mine
    if payload.addFeedback is not None:
        entry = signed(payload.addFeedback)
        if entry["content"]:
            stored.insert(0, entry)
    review.feedback_json = json.dumps(stored)


def _serialize_kpi(kpi: PerformanceKpi, employee: Employee) -> dict[str, Any]:
    progress = round((kpi.actual_value / kpi.target_value) * 100, 1) if kpi.target_value > 0 else 0
    if progress >= 100:
        kpi_status = "Achieved"
    elif kpi.due_date < company_today().isoformat():
        kpi_status = "Overdue"
    else:
        kpi_status = "In Progress"
    return {
        "id": kpi.id,
        "employeeId": kpi.employee_id,
        "employeeName": employee.name,
        "department": employee.department,
        "name": kpi.name,
        "description": kpi.description or "",
        "targetValue": kpi.target_value,
        "actualValue": kpi.actual_value,
        "progressPercentage": progress,
        "evaluationPeriod": kpi.evaluation_period,
        "dueDate": kpi.due_date,
        "unit": kpi.unit,
        "status": kpi_status,
        "createdBy": kpi.created_by,
        "createdAt": kpi.created_at,
        "updatedAt": kpi.updated_at,
    }


def _get_scoped_kpi(db: Session, user: CurrentUser, kpi_id: str) -> tuple[PerformanceKpi, Employee]:
    accessible_ids = _performance_employee_ids(db, user)
    row = db.execute(
        select(PerformanceKpi, Employee)
        .join(Employee, Employee.id == PerformanceKpi.employee_id)
        .where(
            PerformanceKpi.id == kpi_id,
            PerformanceKpi.employee_id.in_(accessible_ids),
        )
    ).first()
    if not row:
        raise AppError(status.HTTP_404_NOT_FOUND, "KPI record not found.")
    return row


@router.get("")
def list_performance_reviews(
    employeeId: str | None = Query(default=None),
    user: CurrentUser = Depends(authenticate),
    db: Session = Depends(get_db),
):
    assert_permission(db, user, "Performance", "View Performance", allow_suspended_read=True)
    accessible_ids = _performance_employee_ids(db, user)
    stmt = select(PerformanceReview).where(PerformanceReview.employee_id.in_(accessible_ids))
    if employeeId:
        target_id = employeeId.strip()
        if target_id not in accessible_ids:
            raise AppError(status.HTTP_404_NOT_FOUND, "Employee is outside your authorized performance scope.")
        stmt = stmt.where(PerformanceReview.employee_id == target_id)
    rows = db.scalars(stmt.order_by(PerformanceReview.created_at.desc())).all()
    items = [_serialize_perf(r) for r in rows]
    return {"count": len(items), "data": items}


@router.get("/kpis")
def list_performance_kpis(
    employeeId: str | None = Query(default=None),
    department: str | None = Query(default=None),
    evaluationPeriod: str | None = Query(default=None),
    statusFilter: str | None = Query(default=None),
    search: str | None = Query(default=None),
    user: CurrentUser = Depends(authenticate),
    db: Session = Depends(get_db),
):
    assert_permission(db, user, "Performance", "View Performance", allow_suspended_read=True)
    accessible_ids = _performance_employee_ids(db, user)
    if not accessible_ids:
        return {"count": 0, "data": [], "periods": []}

    periods = db.scalars(
        select(PerformanceKpi.evaluation_period)
        .where(PerformanceKpi.employee_id.in_(accessible_ids))
        .distinct()
        .order_by(PerformanceKpi.evaluation_period.asc())
    ).all()

    stmt = (
        select(PerformanceKpi, Employee)
        .join(Employee, Employee.id == PerformanceKpi.employee_id)
        .where(PerformanceKpi.employee_id.in_(accessible_ids))
    )
    if employeeId:
        stmt = stmt.where(PerformanceKpi.employee_id == employeeId.strip())
    if department:
        stmt = stmt.where(func.lower(Employee.department) == department.strip().lower())
    if evaluationPeriod:
        stmt = stmt.where(PerformanceKpi.evaluation_period == evaluationPeriod.strip())
    if search and search.strip():
        term = f"%{search.strip()}%"
        stmt = stmt.where(
            func.lower(PerformanceKpi.name).like(term.lower())
            | func.lower(Employee.name).like(term.lower())
            | func.lower(Employee.id).like(term.lower())
        )

    items = [
        _serialize_kpi(kpi, employee)
        for kpi, employee in db.execute(
            stmt.order_by(PerformanceKpi.due_date.asc(), PerformanceKpi.created_at.desc())
        ).all()
    ]
    if statusFilter:
        normalized_status = statusFilter.strip().casefold()
        items = [item for item in items if item["status"].casefold() == normalized_status]
    return {"count": len(items), "data": items, "periods": list(periods)}


@router.post("/kpis", status_code=status.HTTP_201_CREATED)
def create_performance_kpi(
    payload: PerformanceKpiCreate,
    user: CurrentUser = Depends(authenticate),
    db: Session = Depends(get_db),
):
    assert_permission(db, user, "Performance", "Create Review")
    employee_id = payload.employeeId.strip()
    if not employee_id or not payload.name.strip() or not payload.evaluationPeriod.strip():
        raise AppError(status.HTTP_422_UNPROCESSABLE_CONTENT, "Employee, KPI name, and evaluation period are required.")
    accessible_ids = _performance_employee_ids(db, user)
    if employee_id not in accessible_ids:
        raise AppError(status.HTTP_403_FORBIDDEN, "Employee is outside your authorized performance scope.")
    employee = db.get(Employee, employee_id)
    if not employee:
        raise AppError(status.HTTP_404_NOT_FOUND, "Employee not found.")

    now = utc_now_str()
    kpi = PerformanceKpi(
        id=f"KPI_{secrets.token_hex(6)}",
        employee_id=employee_id,
        name=payload.name.strip(),
        description=payload.description.strip() if payload.description else None,
        target_value=payload.targetValue,
        actual_value=payload.actualValue,
        unit=payload.unit.strip(),
        evaluation_period=payload.evaluationPeriod.strip(),
        due_date=payload.dueDate.isoformat(),
        created_by=user.employee_id,
        created_at=now,
        updated_at=now,
    )
    db.add(kpi)
    db.commit()
    db.refresh(kpi)
    return {"success": True, "data": _serialize_kpi(kpi, employee)}


@router.patch("/kpis/{kpi_id}")
def update_performance_kpi(
    kpi_id: str,
    payload: PerformanceKpiUpdate,
    user: CurrentUser = Depends(authenticate),
    db: Session = Depends(get_db),
):
    assert_permission(db, user, "Performance", "View Performance", allow_suspended_read=True)
    kpi, employee = _get_scoped_kpi(db, user, kpi_id)
    changes = payload.model_dump(exclude_unset=True)
    if not changes:
        raise AppError(status.HTTP_422_UNPROCESSABLE_CONTENT, "At least one KPI field must be provided.")
    if any(value is None for field, value in changes.items() if field != "description"):
        raise AppError(status.HTTP_422_UNPROCESSABLE_CONTENT, "KPI fields cannot be null.")
    if (
        ("name" in changes and not changes["name"].strip())
        or ("evaluationPeriod" in changes and not changes["evaluationPeriod"].strip())
    ):
        raise AppError(status.HTTP_422_UNPROCESSABLE_CONTENT, "KPI name and evaluation period cannot be empty.")

    if kpi.employee_id == user.employee_id and user.role.strip().upper() not in LEADERSHIP_ROLES:
        if set(changes) != {"actualValue"}:
            raise AppError(status.HTTP_403_FORBIDDEN, "Employees may update only their own KPI achievement.")
        assert_permission(db, user, "Performance", "View Performance")
    else:
        assert_permission(db, user, "Performance", "Edit Review")

    field_map = {
        "name": "name",
        "description": "description",
        "targetValue": "target_value",
        "actualValue": "actual_value",
        "unit": "unit",
        "evaluationPeriod": "evaluation_period",
        "dueDate": "due_date",
    }
    for field, value in changes.items():
        setattr(kpi, field_map[field], value.isoformat() if field == "dueDate" and value else value)
    if "name" in changes:
        kpi.name = kpi.name.strip()
    if "description" in changes and kpi.description:
        kpi.description = kpi.description.strip()
    if "unit" in changes:
        kpi.unit = kpi.unit.strip()
    if "evaluationPeriod" in changes:
        kpi.evaluation_period = kpi.evaluation_period.strip()
    kpi.updated_at = utc_now_str()
    db.commit()
    db.refresh(kpi)
    return {"success": True, "data": _serialize_kpi(kpi, employee)}


@router.post("", status_code=status.HTTP_201_CREATED)
def upsert_performance_review(
    payload: PerformanceCreate,
    user: CurrentUser = Depends(authenticate),
    db: Session = Depends(get_db),
):
    target_emp = (payload.employeeId or user.employee_id).strip()
    if target_emp not in _performance_employee_ids(db, user):
        raise AppError(status.HTTP_404_NOT_FOUND, "Employee is outside your authorized performance scope.")
    if target_emp != user.employee_id:
        assert_permission(db, user, "Performance", "Create Review")
    else:
        assert_permission(db, user, "Performance", "View Performance")

    emp = db.get(Employee, target_emp)
    review = db.scalars(
        select(PerformanceReview).where(
            PerformanceReview.employee_id == target_emp,
            PerformanceReview.cycle == payload.cycle.strip(),
        )
    ).first()

    # Nobody scores their own review, including managers and HR.
    is_leader = (user.role or "").strip().upper() in LEADERSHIP_ROLES and target_emp != user.employee_id
    emp_name = _reviewer_name(db, user)
    # A saved draft is not a submitted self review.
    submitted = target_emp == user.employee_id and bool(payload.selfReview) and not payload.selfReview.get("draft")
    if review:
        if not is_leader:
            sent = payload.model_fields_set
            touches_result = (
                ("overallScore" in sent and payload.overallScore)
                or ("rating" in sent and payload.rating.strip() != review.rating)
                or ("status" in sent and review_status(payload.status) not in {"Self-Submitted", review_status(review.status)})
            )
            if touches_result:
                raise AppError(
                    status.HTTP_403_FORBIDDEN,
                    "Employees cannot modify performance scores, ratings, or review status.",
                )
        else:
            # Only fields that were really sent are changed, so feedback alone never resets a score.
            sent = payload.model_fields_set
            if "overallScore" in sent:
                review.overall_score = review_score(payload.overallScore)
            if "rating" in sent and payload.rating.strip():
                review.rating = payload.rating.strip()
            _apply_feedback(review, payload, user, emp_name)
            if "status" in sent and payload.status.strip():
                review.status = review_status(payload.status)
            if {"overallScore", "rating"} & sent:
                review.reviewed_by = user.employee_id
        if payload.goals is not None:
            review.goals_json = json.dumps(payload.goals)
        if submitted and review_status(review.status) == "Pending":
            review.status = "Self-Submitted"
        if payload.selfReview is not None:
            review.self_review_json = json.dumps(payload.selfReview)
    else:
        review = PerformanceReview(
            id=f"PERF_{secrets.token_hex(4)}",
            employee_id=target_emp,
            employee_name=payload.employeeName or (emp.name if emp else target_emp),
            department=payload.department or (emp.department if emp else "Engineering"),
            cycle=payload.cycle.strip(),
            overall_score=review_score(payload.overallScore) if is_leader else 0.0,
            rating=payload.rating.strip() if is_leader and "rating" in payload.model_fields_set else "Pending",
            goals_json=json.dumps(payload.goals or []),
            feedback_json="[]",
            self_review_json=json.dumps(payload.selfReview or {}),
            status=review_status(payload.status) if is_leader else ("Self-Submitted" if submitted else "Pending"),
            reviewed_by=user.employee_id if is_leader else None,
        )
        db.add(review)
        if is_leader:
            _apply_feedback(review, payload, user, emp_name)
    db.commit()
    return {"success": True, "id": review.id, "data": _serialize_perf(review)}


class PeerFeedbackCreate(BaseModel):
    employeeId: str = Field(min_length=1)
    cycle: str = Field(min_length=1, max_length=40)
    type: str = Field(default="Appreciation", max_length=40)
    content: str = Field(min_length=1, max_length=2000)


@router.post("/peer-feedback", status_code=status.HTTP_201_CREATED)
def give_peer_feedback(
    payload: PeerFeedbackCreate,
    user: CurrentUser = Depends(authenticate),
    db: Session = Depends(get_db),
):
    """Any colleague may leave feedback. The colleague's review itself is never returned to the writer."""
    assert_permission(db, user, "Performance", "View Performance")
    tenant_id = require_verified_tenant_context(db, user)
    peer = db.get(Employee, payload.employeeId.strip())
    _, peer_tenant = resolve_employee_tenant_context(db, peer) if peer else (None, None)
    if not peer or not peer.is_active or not peer_tenant or peer_tenant.id != tenant_id:
        raise AppError(status.HTTP_404_NOT_FOUND, "Colleague not found.")
    if peer.id == user.employee_id:
        raise AppError(status.HTTP_400_BAD_REQUEST, "You cannot give feedback to yourself.")
    if not payload.content.strip():
        raise AppError(status.HTTP_400_BAD_REQUEST, "Write your feedback first.")

    cycle = payload.cycle.strip()
    review = db.scalars(
        select(PerformanceReview).where(PerformanceReview.employee_id == peer.id, PerformanceReview.cycle == cycle)
    ).first()
    if not review:
        review = PerformanceReview(
            id=f"PERF_{secrets.token_hex(4)}",
            employee_id=peer.id,
            employee_name=peer.name,
            department=peer.department or "",
            cycle=cycle,
            overall_score=0.0,
            rating="Pending",
            goals_json="[]",
            feedback_json="[]",
            self_review_json="{}",
            status="Pending",
        )
        db.add(review)
    writer = db.get(Employee, user.employee_id)
    name = _reviewer_name(db, user)
    entry = {
        "content": payload.content.strip(),
        "type": payload.type.strip(),
        "giver": name,
        "giverRole": writer.designation if writer else "",
    }
    _apply_feedback(review, PerformanceUpdate(addFeedback=entry), user, name)
    db.add(
        NotificationItem(
            id=f"NOTIF_{secrets.token_hex(4)}",
            employee_id=peer.id,
            category="performance",
            icon="message-square",
            title="New feedback",
            message=f"{name} left you feedback for {cycle}.",
            is_read=0,
            meta_json="{}",
        )
    )
    db.commit()
    return {"success": True, "message": "Feedback sent."}


@router.patch("/{review_id}")
def update_performance_review(
    review_id: str,
    payload: PerformanceUpdate,
    user: CurrentUser = Depends(authenticate),
    db: Session = Depends(get_db),
):
    review = db.get(PerformanceReview, review_id)
    if not review:
        raise AppError(status.HTTP_404_NOT_FOUND, "Performance review not found.")
    if review.employee_id not in _performance_employee_ids(db, user):
        raise AppError(status.HTTP_404_NOT_FOUND, "Performance review not found.")
    if review.employee_id != user.employee_id:
        assert_permission(db, user, "Performance", "Edit Review")
    else:
        assert_permission(db, user, "Performance", "View Performance")

    is_leader = (user.role or "").strip().upper() in LEADERSHIP_ROLES
    is_self_review = review.employee_id == user.employee_id
    if (not is_leader) or is_self_review:
        if (
            payload.overallScore is not None
            or payload.rating is not None
            or payload.status is not None
            or payload.feedback is not None
            or payload.addFeedback is not None
        ):
            raise AppError(
                status.HTTP_403_FORBIDDEN,
                "Users cannot modify scores, ratings, feedback, or review status on their own performance review."
                if is_self_review
                else "Employees cannot modify performance scores, ratings, feedback, or review status.",
            )
    else:
        if payload.overallScore is not None:
            review.overall_score = review_score(payload.overallScore)
        if payload.rating is not None:
            review.rating = payload.rating.strip()
        _apply_feedback(review, payload, user, _reviewer_name(db, user))
        if payload.status is not None:
            review.status = review_status(payload.status)
    if payload.goals is not None:
        review.goals_json = json.dumps(payload.goals)
    if payload.selfReview is not None:
        review.self_review_json = json.dumps(payload.selfReview)
    db.commit()
    return {"success": True, "data": _serialize_perf(review)}


@router.delete("/{review_id}")
def delete_performance_review(
    review_id: str,
    user: CurrentUser = Depends(authenticate),
    db: Session = Depends(get_db),
):
    if (user.role or "").strip().upper() not in LEADERSHIP_ROLES:
        raise AppError(status.HTTP_403_FORBIDDEN, "Only authorized leadership roles can delete performance reviews.")
    review = db.get(PerformanceReview, review_id)
    if not review:
        raise AppError(status.HTTP_404_NOT_FOUND, "Performance review not found.")
    if review.employee_id not in _performance_employee_ids(db, user):
        raise AppError(status.HTTP_404_NOT_FOUND, "Performance review not found.")
    assert_permission(db, user, "Performance", "Edit Review")
    db.delete(review)
    db.commit()
    return {"success": True, "id": review_id}
