"""HR reports built from live PostgreSQL data (employee, attendance, leave, payroll,
performance, onboarding/exit, tasks). Each report returns {kpis, charts, table} in the
shape the HR Reports screen renders. Data is limited to the employees the caller may see."""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import (AppError, CurrentUser, get_leave_accessible_employee_ids, require_roles,
                               require_verified_tenant_context)
from app.models.core import (AttendanceRecord, Employee, LeaveRequest, OffboardingRecord, OnboardingCandidate,
                             PayrollRun, PayrollRunItem, PerformanceReview, TaskItem)
from app.services.field_rules import profile_view

router = APIRouter(tags=["Reports"])
REPORT_ROLES = ("SUPER_ADMIN", "ADMIN", "HR", "HR_ADMIN", "MANAGER", "TEAM_LEAD")


def _profile(e: Employee) -> dict[str, Any]:
    try:
        return profile_view(json.loads(e.profile_json or "{}"))
    except (TypeError, ValueError):
        return {}


def _range(start: str | None, end: str | None) -> tuple[str, str]:
    today = date.today()
    s = start or today.replace(day=1).isoformat()
    return s, end or today.isoformat()


def _hours(ci: str | None, co: str | None, brk: int = 0) -> float:
    if not ci or not co:
        return 0.0
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M", "%H:%M:%S", "%H:%M"):
        try:
            a, b = datetime.strptime(ci[:19], fmt), datetime.strptime(co[:19], fmt)
            return max(0.0, round(((b - a).total_seconds() / 60 - (brk or 0)) / 60, 2))
        except ValueError:
            continue
    return 0.0


def _time(v: str | None) -> str:
    if not v:
        return "--"
    return v[11:16] if "T" in v else v[:5]


def _kpi(label: str, value: Any, trend: str, icon: str) -> dict[str, Any]:
    return {"label": label, "value": value, "trend": trend, "icon": icon}


def _month_label(iso: str) -> str:
    try:
        return datetime.strptime(iso[:7], "%Y-%m").strftime("%b")
    except ValueError:
        return iso[:7]


@router.get("/reports/{category}")
def report(
    category: str,
    startDate: str | None = Query(default=None),
    endDate: str | None = Query(default=None),
    dept: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    search: str | None = Query(default=None),
    user: CurrentUser = Depends(require_roles(*REPORT_ROLES)),
    db: Session = Depends(get_db),
):
    require_verified_tenant_context(db, user)
    ids = set(get_leave_accessible_employee_ids(db, user) or [])
    emps = [
        e for e in db.scalars(select(Employee).where(Employee.id.in_(ids or [""]))).all()
        if (e.role or "").strip().upper() != "SUPER_ADMIN"
    ]
    if dept and dept != "All":
        emps = [e for e in emps if (e.department or "") == dept]
    if search:
        q = search.strip().lower()
        emps = [e for e in emps if q in (e.name or "").lower() or q in e.id.lower() or q in (e.designation or "").lower()]
    by_id = {e.id: e for e in emps}
    start, end = _range(startDate, endDate)
    builder = {
        "employee": _employees, "attendance": _attendance, "leave": _leave, "payroll": _payroll,
        "performance": _performance, "onboarding_exit": _onboarding_exit, "tasks": _tasks,
    }.get(category)
    if builder is None:
        raise AppError(status.HTTP_404_NOT_FOUND, "Unknown report.")
    data = builder(db, user, by_id, start, end)
    if status_filter and status_filter != "All":
        data["table"] = [r for r in data["table"] if str(r.get("status")) == status_filter]
    return {"success": True, "data": data, "period": {"startDate": start, "endDate": end}}


def _employees(db: Session, user: CurrentUser, emps: dict[str, Employee], start: str, end: str) -> dict:
    rows = []
    for e in sorted(emps.values(), key=lambda x: x.name or ""):
        p = _profile(e)
        st = "Inactive" if not e.is_active else ("Exited" if (e.employment_status or "").upper() in {"TERMINATED", "EXITED"}
                                                 else "Active")
        rows.append({"id": e.id, "name": e.name, "dept": e.department, "role": e.designation,
                     "gender": p.get("gender") or "Not specified", "status": st, "joined": e.joining_date or "",
                     "type": p.get("type") or p.get("employmentType") or "Full-time", "location": p.get("location") or ""})
    today = date.today().isoformat()
    on_leave = {l.employee_id for l in db.scalars(select(LeaveRequest).where(
        LeaveRequest.employee_id.in_(list(emps) or [""]), LeaveRequest.status == "Approved",
        LeaveRequest.start_date <= today, LeaveRequest.end_date >= today)).all()}
    six_months = (date.today() - timedelta(days=183)).isoformat()
    joiners_by_m, exits_by_m = Counter(), Counter()
    for e in emps.values():
        if e.joining_date and e.joining_date >= six_months:
            joiners_by_m[e.joining_date[:7]] += 1
        if e.last_working_date and str(e.last_working_date) >= six_months:
            exits_by_m[str(e.last_working_date)[:7]] += 1
    _t = date.today()
    months = []
    for i in range(5, -1, -1):
        _m = _t.month - i
        _y = _t.year
        while _m <= 0:
            _m += 12
            _y -= 1
        months.append(f"{_y:04d}-{_m:02d}")
    exits = sum(exits_by_m.values())
    active = sum(1 for r in rows if r["status"] == "Active")
    return {
        "kpis": [
            _kpi("Total Workforce", len(rows), f"{len(rows)} headcount", "users"),
            _kpi("Active Employees", active, f"{round(active * 100 / (len(rows) or 1))}% of total", "user-check"),
            _kpi("On Leave Today", len(on_leave), f"{len(on_leave)} employee(s)", "clock"),
            _kpi("Attrition (6M)", f"{round(exits * 100 / (len(rows) or 1), 1)}%", f"{exits} exit(s)", "trending-up"),
        ],
        "charts": {
            "department": [{"name": k, "count": v} for k, v in Counter(r["dept"] for r in rows).items()],
            "gender": [{"name": k, "value": v} for k, v in Counter(r["gender"] for r in rows).items()],
            "attrition": [{"month": _month_label(m), "joiners": joiners_by_m.get(m, 0), "exits": exits_by_m.get(m, 0)}
                          for m in months],
        },
        "table": rows,
    }


def _attendance(db: Session, user: CurrentUser, emps: dict[str, Employee], start: str, end: str) -> dict:
    recs = db.scalars(select(AttendanceRecord).where(AttendanceRecord.employee_id.in_(list(emps) or [""]),
                                                     AttendanceRecord.work_date >= start,
                                                     AttendanceRecord.work_date <= end)
                      .order_by(AttendanceRecord.work_date.desc())).all()
    rows, hours, present = [], [], 0
    by_month: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    by_dept: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    modes = Counter()
    for r in recs:
        e = emps.get(r.employee_id)
        h = _hours(r.check_in, r.check_out, r.break_minutes or 0)
        is_present = bool(r.check_in) and (r.status or "").lower() not in {"absent"}
        present += is_present
        hours.append(h) if h else None
        by_month[str(r.work_date)[:7]][0] += is_present
        by_month[str(r.work_date)[:7]][1] += 1
        d = e.department if e else "Unknown"
        by_dept[d][0] += is_present
        by_dept[d][1] += 1
        modes[(r.work_mode or "office").title()] += 1
        rows.append({"id": f"{r.employee_id}-{r.work_date}", "name": e.name if e else r.employee_id,
                     "dept": d, "date": str(r.work_date), "checkIn": _time(r.check_in), "checkOut": _time(r.check_out),
                     "hours": f"{h:.1f}h" if h else "--", "mode": (r.work_mode or "office").title(),
                     "status": r.day_status or r.status or ("Present" if is_present else "Absent")})
    late = sum(1 for r in recs if (r.status or "").lower() == "late" or (r.day_status or "").lower() == "late")
    rate = round(present * 100 / (len(recs) or 1), 1)
    return {
        "kpis": [
            _kpi("Attendance Rate", f"{rate}%", f"{len(recs)} records", "user-check"),
            _kpi("Present Days", present, f"{start} to {end}", "calendar"),
            _kpi("Average Hours", f"{(sum(hours) / len(hours)) if hours else 0:.1f}h", "per working day", "clock"),
            _kpi("Late Arrivals", late, "in period", "alert-triangle"),
        ],
        "charts": {
            "monthly": [{"month": _month_label(m), "attendance": round(v[0] * 100 / (v[1] or 1), 1)}
                        for m, v in sorted(by_month.items())],
            "verificationMode": [{"name": k, "value": v} for k, v in modes.items()],
            "department": [{"dept": k, "attendanceRate": round(v[0] * 100 / (v[1] or 1), 1)} for k, v in by_dept.items()],
        },
        "table": rows,
    }


def _leave(db: Session, user: CurrentUser, emps: dict[str, Employee], start: str, end: str) -> dict:
    leaves = db.scalars(select(LeaveRequest).where(LeaveRequest.employee_id.in_(list(emps) or [""]),
                                                   LeaveRequest.start_date <= end, LeaveRequest.end_date >= start)
                        .order_by(LeaveRequest.start_date.desc())).all()
    rows = []
    by_dept: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0])
    by_month: Counter = Counter()
    for l in leaves:
        e = emps.get(l.employee_id)
        days = float(l.days or 0)
        d = e.department if e else "Unknown"
        if l.status == "Approved":
            by_dept[d][0] += days
            by_month[str(l.start_date)[:7]] += days
        elif l.status == "Pending":
            by_dept[d][1] += days
        rows.append({"id": l.id, "empId": l.employee_id, "name": e.name if e else l.employee_id, "dept": d,
                     "type": l.leave_type, "days": days, "dates": f"{l.start_date} to {l.end_date}",
                     "balance": "--", "status": l.status})
    approved = sum(1 for l in leaves if l.status == "Approved")
    pending = sum(1 for l in leaves if l.status == "Pending")
    return {
        "kpis": [
            _kpi("Leave Requests", len(leaves), f"{start} to {end}", "calendar"),
            _kpi("Approved", approved, f"{sum(float(l.days or 0) for l in leaves if l.status == 'Approved'):.1f} days", "check-circle"),
            _kpi("Pending", pending, "awaiting approval", "clock"),
            _kpi("Rejected", sum(1 for l in leaves if l.status == "Rejected"), "in period", "x-circle"),
        ],
        "charts": {
            "typeDistribution": [{"name": k, "value": v} for k, v in Counter(l.leave_type for l in leaves).items()],
            "deptBreakdown": [{"dept": k, "approvedDays": v[0], "pendingDays": v[1]} for k, v in by_dept.items()],
            "monthlyTrend": [{"month": _month_label(m), "days": v} for m, v in sorted(by_month.items())],
        },
        "table": rows,
    }


def _payroll(db: Session, user: CurrentUser, emps: dict[str, Employee], start: str, end: str) -> dict:
    if (user.role or "").upper() in {"MANAGER", "TEAM_LEAD"}:
        raise AppError(status.HTTP_403_FORBIDDEN, "Payroll reports are available to HR and Admin only.")
    tenant_id = require_verified_tenant_context(db, user)
    runs = db.scalars(select(PayrollRun).where(PayrollRun.tenant_id == tenant_id)).all()
    runs = sorted(runs, key=lambda r: r.created_at or "")
    latest = runs[-1] if runs else None
    items = db.scalars(select(PayrollRunItem).where(PayrollRunItem.payroll_run_id == latest.id)).all() if latest else []
    items = [it for it in items if it.employee_id in emps]
    rows = [{"id": it.employee_id, "name": it.employee_name or it.employee_id, "dept": it.department,
             "gross": float(it.gross_salary), "pf": float(it.employee_pf), "tds": float(it.tds),
             "deductions": float(it.total_deductions), "net": float(it.net_salary), "status": it.status} for it in items]
    by_dept: Counter = Counter()
    for it in items:
        by_dept[it.department or "Unknown"] += float(it.gross_salary)
    s = lambda attr: round(sum(float(getattr(it, attr)) for it in items), 2)  # noqa: E731
    return {
        "kpis": [
            _kpi("Gross Payroll", s("gross_salary"), latest.pay_period if latest else "No pay run yet", "wallet"),
            _kpi("Net Payout", s("net_salary"), f"{len(items)} employee(s)", "credit-card"),
            _kpi("Total Deductions", s("total_deductions"), "PF, PT, TDS and others", "minus-circle"),
            _kpi("Employer Cost", round(s("gross_salary") + s("employer_contributions"), 2), "gross + employer share", "briefcase"),
        ],
        "charts": {
            "department": [{"dept": k, "amount": round(v, 2)} for k, v in by_dept.items()],
            "deductions": [{"name": n, "value": s(a)} for n, a in (("PF", "employee_pf"), ("Professional Tax", "professional_tax"),
                                                                   ("TDS", "tds"), ("Other", "other_deductions")) if s(a)],
            "monthly": [{"month": r.pay_period, "gross": round(float(r.total_gross or 0), 2), "net": round(float(r.total_net or 0), 2),
                         "deductions": round(float(r.total_deductions or 0), 2)} for r in runs[-6:]],
        },
        "table": rows,
    }


def _performance(db: Session, user: CurrentUser, emps: dict[str, Employee], start: str, end: str) -> dict:
    reviews = [r for r in db.scalars(select(PerformanceReview).where(PerformanceReview.employee_id.in_(list(emps) or [""]))).all()]
    rows, by_dept, by_cycle = [], defaultdict(list), defaultdict(list)
    for r in reviews:
        score = float(r.overall_score) if r.overall_score is not None else None
        d = r.department or (emps[r.employee_id].department if r.employee_id in emps else "Unknown")
        if score is not None:
            by_dept[d].append(score)
            by_cycle[r.cycle or "Current"].append(score)
        rows.append({"id": r.employee_id, "name": r.employee_name or r.employee_id, "dept": d, "score": score,
                     "band": r.rating or "--", "kpiRate": "--", "status": r.status})
    scores = [x for v in by_dept.values() for x in v]
    return {
        "kpis": [
            _kpi("Reviews", len(reviews), "all cycles", "clipboard"),
            _kpi("Average Score", round(sum(scores) / len(scores), 1) if scores else 0, "out of 100", "star"),
            _kpi("Completed", sum(1 for r in reviews if (r.status or "").lower() in {"completed", "closed"}), "reviews", "check-circle"),
            _kpi("Pending", sum(1 for r in reviews if (r.status or "").lower() not in {"completed", "closed"}), "reviews", "clock"),
        ],
        "charts": {
            "ratingDistribution": [{"name": k, "count": v} for k, v in Counter(r.rating or "Unrated" for r in reviews).items()],
            "deptScores": [{"dept": k, "avgScore": round(sum(v) / len(v), 1)} for k, v in by_dept.items()],
            "quarterlyTrend": [{"quarter": k, "score": round(sum(v) / len(v), 1)} for k, v in by_cycle.items()],
        },
        "table": rows,
    }


def _onboarding_exit(db: Session, user: CurrentUser, emps: dict[str, Employee], start: str, end: str) -> dict:
    tenant_id = require_verified_tenant_context(db, user)
    cands = db.scalars(select(OnboardingCandidate).where(OnboardingCandidate.tenant_id == tenant_id)).all()
    exits = db.scalars(select(OffboardingRecord).where(OffboardingRecord.tenant_id == tenant_id)).all()
    rows = []
    for c in cands:
        try:
            raw_docs = json.loads(c.documents_json or "[]")
        except (TypeError, ValueError):
            raw_docs = []
        docs = list(raw_docs.values()) if isinstance(raw_docs, dict) else (raw_docs if isinstance(raw_docs, list) else [])
        verified = sum(1 for d in docs if isinstance(d, dict) and str(d.get("status", "")).lower() in {"verified", "approved"})
        rows.append({"id": c.id, "name": c.name, "type": "Onboarding", "stage": c.status, "docsVerified": f"{verified}/{len(docs)}",
                     "targetDate": c.joining_date or "--", "status": c.status})
    for x in exits:
        rows.append({"id": x.id, "name": x.employee_name or x.employee_id, "type": "Exit", "stage": x.clearance_status,
                     "docsVerified": "--", "targetDate": x.last_working_day or "--", "status": x.clearance_status})
    return {
        "kpis": [
            _kpi("Onboarding", len(cands), "candidates", "user-plus"),
            _kpi("Joined", sum(1 for c in cands if (c.status or "").lower() in {"joined", "completed"}), "candidates", "user-check"),
            _kpi("Exits", len(exits), "employees", "user-minus"),
            _kpi("Clearance Pending", sum(1 for x in exits if (x.clearance_status or "").lower() not in {"completed", "cleared"}), "exits", "clock"),
        ],
        "charts": {
            "pipeline": [{"stage": k, "candidates": v} for k, v in Counter(c.status for c in cands).items()],
            "exitReasons": [{"name": k, "value": v} for k, v in Counter(x.exit_type or "Other" for x in exits).items()],
        },
        "table": rows,
    }


def _tasks(db: Session, user: CurrentUser, emps: dict[str, Employee], start: str, end: str) -> dict:
    tasks = db.scalars(select(TaskItem).where(TaskItem.assignee_id.in_(list(emps) or [""]))).all()
    rows, weekly_c, weekly_d = [], Counter(), Counter()
    for t in tasks:
        e = emps.get(t.assignee_id)
        rows.append({"id": t.id, "title": t.title, "assignee": t.assignee_name or (e.name if e else t.assignee_id),
                     "dept": e.department if e else "", "priority": t.priority, "dueDate": t.due_date or "--",
                     "progress": float(t.progress or 0), "status": t.status})
        wk = (t.created_at or "")[:10]
        if wk:
            try:
                label = datetime.strptime(wk, "%Y-%m-%d").strftime("W%V")
                weekly_c[label] += 1
                if (t.status or "").lower() in {"done", "completed"}:
                    weekly_d[label] += 1
            except ValueError:
                pass
    done = sum(1 for t in tasks if (t.status or "").lower() in {"done", "completed"})
    today = date.today().isoformat()
    overdue = sum(1 for t in tasks if t.due_date and t.due_date < today and (t.status or "").lower() not in {"done", "completed"})
    return {
        "kpis": [
            _kpi("Total Tasks", len(tasks), "assigned", "list"),
            _kpi("Completed", done, f"{round(done * 100 / (len(tasks) or 1))}% done", "check-circle"),
            _kpi("In Progress", len(tasks) - done, "open", "clock"),
            _kpi("Overdue", overdue, "past due date", "alert-triangle"),
        ],
        "charts": {
            "weeklyTrend": [{"week": w, "created": weekly_c[w], "completed": weekly_d.get(w, 0)} for w in sorted(weekly_c)[-8:]],
            "priority": [{"name": k or "Normal", "value": v} for k, v in Counter(t.priority for t in tasks).items()],
        },
        "table": rows,
    }
