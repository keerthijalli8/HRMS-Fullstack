"""Read-only allowlisted HRMS queries. Select only fields needed by each answer."""
from collections import Counter
import math
from datetime import timedelta
from typing import Callable

from sqlalchemy import distinct, func, select

from app.core.security import IT_TICKET_ROLES, company_today, get_leave_accessible_employee_ids, get_leave_team_employee_ids
from app.models import core as m
from app.routers.v1.leaves import _calculate_balances, _leave_quotas
from app.routers.v1.payroll import RELEASED_RUN_STATUSES
from app.routers.v1.performance import _performance_employee_ids
from app.schemas.chatbot import ChatResponse, ChatTable, Source, Statistic, ToolChoice
from app.services.field_rules import (LEAVE_TYPE_NAMES, asset_status, load_json, pay_period_variants, payroll_status,
                                      profile_view, review_status, task_status, ticket_status)
from .access import Access, ORG
from .knowledge import get_guide


def count(db, model, *filters):
    return int(db.scalar(select(func.count()).select_from(model).where(*filters)) or 0)


def normalize(column):
    return func.lower(func.trim(column))


def period_bounds(period, default="all"):
    today = company_today()
    kind = default if period == "all" else period
    if kind == "today":
        return today, today
    if kind == "yesterday":
        previous = today - timedelta(days=1)
        return previous, previous
    if kind in {"this_month", "last_month"}:
        first = today.replace(day=1)
        if kind == "last_month":
            previous = first - timedelta(days=1)
            return previous.replace(day=1), previous
        following = (first.replace(day=28) + timedelta(days=4)).replace(day=1)
        return first, following - timedelta(days=1)
    return None, None


def result(answer, table_name, metrics=(), *, table=None, description="Live authorized HRMS records"):
    return ChatResponse(answer=answer, statistics=[Statistic(label=label, value=value) for label, value in metrics],
                        table=table, sources=[Source(label=table_name, description=description)])


def status_groups(db, model, status_column, filters, known, mapper=None):
    labels = {value.casefold(): value for value in known}
    values = Counter()
    for status, total in db.execute(select(status_column, func.count()).select_from(model)
                                    .where(*filters).group_by(status_column)):
        canonical = mapper(status) if mapper else str(status or "").strip()
        values[labels.get(canonical.casefold(), "Other")] += int(total)
    return values


def statuses(db, model, status_column, filters, known, label, scope, source, *, pending=None, mapper=None):
    values = status_groups(db, model, status_column, filters, known, mapper)
    total = sum(values.values())
    metrics = [("Total", total), *[(status, values.get(status, 0)) for status in known]]
    if values.get("Other"):
        metrics.append(("Other recorded statuses", values["Other"]))
    answer = f"There are {total} {label} in {scope}."
    if pending:
        answer += f" {sum(values.get(status, 0) for status in pending)} are pending or open."
    return result(answer, source, metrics)


def platform_overview(access, choice):
    db = access.db
    organizations = count(db, m.Organization)
    active = count(db, m.Organization, normalize(m.Organization.status) == "active")
    tenants = count(db, m.TenantRecord)
    active_tenants = count(db, m.TenantRecord, normalize(m.TenantRecord.status) == "active")
    registered = count(db, m.Employee, m.Employee.organization_id.is_not(None), m.Employee.is_active == 1,
                       normalize(m.Employee.role) != "super_admin")
    return result(f"The platform has {organizations} registered organizations, including {active} active organization records. The tenant dashboard separately has {tenants} tenants, {active_tenants} active.",
                  "Organizations, tenants and employee accounts", [("Organizations", organizations), ("Active organizations", active),
                  ("Other organization statuses", organizations - active), ("Tenants", tenants), ("Active tenants", active_tenants),
                  ("Inactive or other tenant statuses", tenants - active_tenants),
                  ("Active organization employees", registered),
                  ("All platform employee records", count(db, m.Employee))])


def subscriptions(access, choice):
    db = access.db
    plans = count(db, m.SubscriptionPlan, m.SubscriptionPlan.is_archived.is_(False))
    all_plans = count(db, m.SubscriptionPlan)
    subscriptions = count(db, m.OrganizationSubscription)
    active = count(db, m.OrganizationSubscription, normalize(m.OrganizationSubscription.status) == "active")
    pending = count(db, m.SubscriptionRequest, normalize(m.SubscriptionRequest.status) == "pending")
    return result(f"There are {subscriptions} subscription records, {active} active subscriptions and {pending} pending requests.",
                  "Subscription plans, subscriptions and requests", [("Available plan records", plans), ("All plan records", all_plans), ("Subscriptions", subscriptions),
                  ("Active subscriptions", active), ("Pending requests", pending)])


def expiries(access, choice):
    db = access.db
    today = company_today()
    end = today + timedelta(days=30)
    filters = (func.substr(m.OrganizationSubscription.expiry_date, 1, 10) >= today.isoformat(),
               func.substr(m.OrganizationSubscription.expiry_date, 1, 10) <= end.isoformat(), normalize(m.OrganizationSubscription.status) == "active")
    total = count(db, m.OrganizationSubscription, *filters)
    rows = db.execute(select(m.OrganizationSubscription.company, m.OrganizationSubscription.plan_name,
                            m.OrganizationSubscription.expiry_date).where(*filters)
                      .order_by(m.OrganizationSubscription.expiry_date, m.OrganizationSubscription.id).limit(25)).all()
    return result(f"{total} active subscriptions expire in the next 30 days ({today} to {end}). "
                  f"Showing up to {len(rows)} matching records.", "Organization subscriptions", [("Expiring subscriptions", total)],
                  table=ChatTable(columns=["Organization", "Plan", "Expiry date"], rows=[list(row) for row in rows]))


def licenses(access, choice):
    db, today = access.db, company_today().isoformat()
    rows = db.execute(select(m.CompanyLicense.status, m.CompanyLicense.expires_at)).all()
    states = Counter()
    for saved, expiry in rows:
        status = (saved or "Pending Activation").strip().title()
        if status not in {"Revoked", "Suspended", "Terminated"} and expiry and expiry[:10] < today:
            status = "Expired"
        states[status] += 1
    total = len(rows)
    expiring = sum((saved or "").strip().lower() == "active" and expiry
                   and today <= expiry[:10] <= (company_today() + timedelta(days=30)).isoformat()
                   for saved, expiry in rows if expiry)
    return result(f"As of {today}, of {total} license records, {states['Active']} are active and {states['Expired']} are expired. "
                  f"{expiring} active licenses expire within 30 days.",
                  "Company licenses", [("Licenses", total), ("Active", states["Active"]), ("Expired", states["Expired"]),
                  ("Other statuses", total - states["Active"] - states["Expired"]), ("Active licenses expiring soon", expiring)],
                  description="GET /platform/licenses; license manager display status and expiry")


def billing(access, choice):
    db = access.db
    response = statuses(db, m.SaInvoice, m.SaInvoice.status, (), ("Pending", "Paid", "Overdue", "Cancelled", "Partially Paid"),
                    "invoice records", "the platform", "Platform invoices and organization subscriptions",
                    pending=("Pending", "Overdue", "Partially Paid"))
    paid, outstanding = db.execute(select(func.coalesce(func.sum(m.SaInvoice.paid_amount), 0),
                                         func.coalesce(func.sum(m.SaInvoice.outstanding_amount), 0))).one()
    subscriptions = db.execute(select(m.OrganizationSubscription.status, m.OrganizationSubscription.payment_status,
                                      m.OrganizationSubscription.total_amount, m.OrganizationSubscription.billing_cycle,
                                      m.OrganizationSubscription.currency)).all()
    pending_payments = sum((row.payment_status or row.status) in {"Pending", "Overdue"} for row in subscriptions)
    revenue = Counter()
    for row in subscriptions:
        billing_cycle = (row.billing_cycle or "").replace("Yearly", "Annual")
        amount = row.total_amount
        if (row.status == "Active" and (row.payment_status or "Paid") == "Paid"
                and amount is not None and math.isfinite(amount) and amount >= 0 and billing_cycle in {"Monthly", "Annual"}):
            revenue[row.currency or "INR"] += amount / 12 if billing_cycle == "Annual" else amount
    response.statistics.extend([Statistic(label="Invoice payments recorded", value=round(float(paid), 2)),
                                Statistic(label="Invoice outstanding amount", value=round(float(outstanding), 2)),
                                Statistic(label="Pending or overdue subscription payments", value=pending_payments)])
    for currency in sorted(revenue or {"INR": 0}):
        response.statistics.append(Statistic(label=f"Monthly paid subscription revenue ({currency})", value=round(revenue[currency], 2)))
    response.answer += " Invoice balances and the dashboard's monthly paid subscription revenue are separate figures; annual subscriptions are divided by 12."
    return response

def employees(access, choice):
    db = access.db
    if access.role in {"MANAGER", "TEAM_LEAD"} and choice.scope != "self":
        ids = access.team_directory_ids()
        rows = db.scalars(select(m.Employee.role).where(m.Employee.id.in_(ids))).all()
        total = len(rows)
        hr_count = sum(role in {"HR", "HR_ADMIN"} for role in rows)
        lead_count = sum(role == "TEAM_LEAD" for role in rows)
        metrics = [("Employees", total), ("Active", total), ("HRs", hr_count),
                   ("Team Leads", lead_count), ("Staff", total - hr_count - lead_count)]
        answer = (f"Your managed team has {total} active employees "
                  f"({hr_count} HRs, {lead_count} team leads and {total - hr_count - lead_count} staff). "
                  "This matches the eligible team directory and excludes your own account and inactive employees.")
        if access.role == "MANAGER":
            dept_ids = access.department_headcount_ids()
            dept_total = count(db, m.Employee, m.Employee.id.in_(dept_ids))
            dept_active = count(db, m.Employee, m.Employee.id.in_(dept_ids), m.Employee.is_active == 1)
            own = count(db, m.Employee, m.Employee.id.in_(dept_ids), m.Employee.id == access.user.employee_id)
            metrics.extend([("Assigned department records", dept_total), ("Active department records", dept_active),
                            ("Manager included in department records", own)])
            answer += (f" Separately, your authorized assigned departments have {dept_total} employee records, "
                       f"including {dept_active} active records"
                       f"{' and your own manager record' if own else ''}. "
                       "Department records may include inactive staff; managed-team members can also report from other departments.")
        elif choice.scope == "department":
            answer += " Your permissions cover assigned team members; a full department-wide headcount is outside this team view."
        return result(answer, "Managed team directory and employee/department records", metrics,
                      description="Dashboard GET /employees?taskAssignees=true; verified assigned departments and effective permissions")

    ids, scope = access.employee_ids(choice.scope)
    total = count(db, m.Employee, m.Employee.id.in_(ids))
    active = count(db, m.Employee, m.Employee.id.in_(ids), m.Employee.is_active == 1)
    if access.dashboard in {"admin", "hr"}:
        overview = active
        if access.dashboard == "admin":
            rows = db.execute(select(m.Employee.is_active, m.Employee.profile_json).where(m.Employee.id.in_(ids))).all()
            overview = sum(row.is_active != 0 and profile_view(load_json(row.profile_json, {})).get("status") != "Inactive" for row in rows)
        answer = (f"The {access.dashboard.upper()} dashboard employee count is {overview} in {scope}. "
                  f"The full authorized directory has {total} records: {active} active and {total - active} inactive.")
        return result(answer, "Employee directory", [("Employees", overview), ("Active", active), ("Inactive", total - active),
                      ("All employee records", total)], description="GET /employees and includeInactive=true; dashboard active filters")
    return result(f"There are {total} employee records in {scope}, including {active} active employees and {total - active} inactive employees.",
                  "Employee directory", [("Employees", total), ("Active", active), ("Inactive", total - active)],
                  description="GET /employees?includeInactive=true; is_active")

def departments(access, choice):
    ids, scope = access.employee_ids(choice.scope)
    stmt = access.department_query().with_only_columns(m.Department.name, m.Department.status)
    if access.role == "MANAGER":
        stmt = stmt.where(func.lower(func.trim(m.Department.manager_id)) == access.user.employee_id.lower())
        if access.permissions["scope"] not in {"All Organization Data", "All Organization Workflows", "Assigned Department Only", "Assigned Department Workflows"}:
            names = select(normalize(m.Employee.department)).where(m.Employee.id.in_(ids))
            stmt = stmt.where(normalize(m.Department.name).in_(names))
        scope = "your authorized assigned departments"
    elif access.permissions["scope"] not in {"All Organization Data", "All Organization Workflows"} or choice.scope != "auto":
        names = select(normalize(m.Employee.department)).where(m.Employee.id.in_(ids))
        stmt = stmt.where(normalize(m.Department.name).in_(names))
    rows = access.db.execute(stmt.order_by(m.Department.name)).all()
    active = sum(str(row.status).strip().lower() == "active" for row in rows)
    return result(f"There are {len(rows)} department records in {scope}, including {active} active departments.", "Department directory",
                  [("Departments", len(rows)), ("Active departments", active)],
                  table=ChatTable(columns=["Department", "Status"], rows=[list(row) for row in rows[:25]]),
                  description="GET /departments; scoped to authorized department records")

def attendance(access, choice):
    ids, scope = access.employee_ids(choice.scope, own_only=access.role == "IT_ADMIN")
    team_view = access.role in {"MANAGER", "TEAM_LEAD"} and choice.scope != "self"
    if team_view:
        ids, scope = access.team_directory_ids(), "your active managed team (excluding yourself)"
    start, end = period_bounds(choice.period, "today")
    start_date, end_date = start.isoformat(), end.isoformat()
    db = access.db
    rows = db.execute(select(m.AttendanceRecord.employee_id, m.AttendanceRecord.work_date,
                            m.AttendanceRecord.check_in, m.AttendanceRecord.status)
                      .where(m.AttendanceRecord.employee_id.in_(ids),
                             m.AttendanceRecord.work_date >= start_date, m.AttendanceRecord.work_date <= end_date)).all()
    recorded = {(row.employee_id, row.work_date) for row in rows}
    checked_in = {(row.employee_id, row.work_date) for row in rows if row.check_in and row.check_in.strip()}
    recorded_present = {(row.employee_id, row.work_date) for row in rows
                        if (row.status or "").strip().lower() in {"present", "late", "half day", "half-day"}}
    leave_rows = db.execute(select(m.LeaveRequest.employee_id, m.LeaveRequest.start_date, m.LeaveRequest.end_date)
                            .where(m.LeaveRequest.employee_id.in_(ids), m.LeaveRequest.status == "Approved",
                                   m.LeaveRequest.start_date <= end_date, m.LeaveRequest.end_date >= start_date)).all()
    present = checked_in
    if team_view:
        # The manager and team-lead overview derives present from a recorded punch, with approved leave taking precedence.
        present = {key for key in checked_in if not any(row.employee_id == key[0] and row.start_date <= key[1] <= row.end_date
                                                       for row in leave_rows)}
    absent_days = {(row.employee_id, row.work_date) for row in rows if (row.status or "").strip().lower() == "absent"}
    present_count = len({employee_id for employee_id, _ in present})
    label = "Employees recorded present" if start == end else "Employees with a present record"
    metrics = [(label, present_count), ("Employees with attendance records", len({eid for eid, _ in recorded})),
               ("Recorded check-in days", len(checked_in)), ("Present-status days", len(recorded_present)),
               ("Recorded absent days", len(absent_days))]
    answer = f"From {start} to {end} (company date), {present_count} distinct employees in {scope} had a recorded check-in."
    if team_view:
        answer = f"From {start} to {end} (company date), {present_count} distinct employees in {scope} had a check-in without approved leave."
    if scope == "your own records":
        answer += f" You have {len(present)} recorded present days in this period."
        metrics.append(("Personal present days", len(present)))
    if start == end:
        employees_in_scope = set(db.scalars(ids))
        on_leave = {row.employee_id for row in leave_rows}
        not_punched = employees_in_scope - {eid for eid, _ in checked_in} - on_leave
        metrics.extend([("Employees on approved leave", len(on_leave)), ("Employees without a punch or approved leave", len(not_punched))])
        answer += " Employees without a punch or approved leave are reported separately; missing records alone do not establish an absence."
    else:
        metrics.append(("Present employee-days", len(present)))
        answer += " The employee-day count is separate from the distinct employee count."
    return result(answer, "Attendance and approved leave records", metrics,
                  description="GET /attendance with company date range; recorded check-ins and approved leave; distinct employee/date counts")

def leave_requests(access, choice):
    ids, scope = access.employee_ids(choice.scope, own_only=access.role == "IT_ADMIN")
    authorized = get_leave_team_employee_ids(access.db, access.user)
    ids = ids.where(m.Employee.id.in_(authorized))
    if access.role in {"MANAGER", "TEAM_LEAD"} and choice.scope == "team":
        ids = ids.where(m.Employee.id != access.user.employee_id)
        scope = "your authorized team leave records, excluding your own"
    filters = [m.LeaveRequest.employee_id.in_(ids)]
    start, end = period_bounds(choice.period)
    if start:
        filters.extend([m.LeaveRequest.start_date <= end.isoformat(), m.LeaveRequest.end_date >= start.isoformat()])
    response = statuses(access.db, m.LeaveRequest, m.LeaveRequest.status, filters,
        ("Pending", "Approved", "Rejected", "Cancelled", "Escalated", "Withdrawn"), "leave requests", scope,
        "Leave requests", pending=("Pending",))
    response.answer += f" Leave dates overlap {start} through {end}." if start else " All recorded leave periods are included."
    status_counts = {stat.label: stat.value for stat in response.statistics}
    pending_review = int(status_counts["Pending"]) + int(status_counts["Escalated"])
    response.statistics.append(Statistic(label="Pending or escalated", value=pending_review))
    response.answer += f" There are {pending_review} pending or escalated requests combined, corresponding to the pending-review tally where both statuses are included."
    return response

def approvals(access, choice):
    ids, scope = access.employee_ids(choice.scope)
    db = access.db
    authorized_leaves = get_leave_team_employee_ids(db, access.user)
    if access.role == "MANAGER":
        from app.routers.v1.leaves import _manager_scope_employee_ids
        authorized_leaves = _manager_scope_employee_ids(db, access.user)
    review_ids = ids.where(m.Employee.id != access.user.employee_id)
    if access.role in ORG:
        review_ids = ids
    leave_ids = review_ids.where(m.Employee.id.in_(authorized_leaves))
    start, end = period_bounds(choice.period)
    leave_filters = [m.LeaveRequest.employee_id.in_(leave_ids), m.LeaveRequest.status == "Pending"]
    regularization_filters = [m.AttendanceRegularization.employee_id.in_(review_ids),
                              normalize(m.AttendanceRegularization.status) == "pending"]
    swap_filters = [m.ShiftSwapRequest.employee_id.in_(review_ids), m.ShiftSwapRequest.tenant_id == access.tenant,
                    normalize(m.ShiftSwapRequest.status) == "pending"]
    if start:
        leave_filters += [m.LeaveRequest.start_date <= end.isoformat(), m.LeaveRequest.end_date >= start.isoformat()]
        regularization_filters += [m.AttendanceRegularization.work_date >= start.isoformat(),
                                   m.AttendanceRegularization.work_date <= end.isoformat()]
        swap_filters += [m.ShiftSwapRequest.target_date >= start.isoformat(), m.ShiftSwapRequest.target_date <= end.isoformat()]
    pending = count(db, m.LeaveRequest, *leave_filters)
    metrics = [("Pending leave requests", pending)]
    if access.permitted(("Attendance", "View Attendance")):
        regularizations = count(db, m.AttendanceRegularization, *regularization_filters)
        swaps = count(db, m.ShiftSwapRequest, *swap_filters)
        metrics += [("Pending attendance corrections", regularizations), ("Pending leave and attendance requests", pending + regularizations),
                    ("Pending shift swaps", swaps)]
    if access.allows("tasks") and start is None:
        metrics.append(("Tasks awaiting manager", count(db, m.TaskItem, m.TaskItem.assignee_id.in_(review_ids),
            (m.TaskItem.tenant_id == access.tenant) | m.TaskItem.tenant_id.is_(None), m.TaskItem.waiting_for_manager == 1)))
    period = f" overlapping {start} through {end}" if start else " across all recorded periods"
    reviewer_scope = "your authorized reporting relationships" if access.role in {"MANAGER", "TEAM_LEAD"} else scope
    answer = f"These are pending requests{period} in {reviewer_scope} for your permitted modules."
    if access.role in {"MANAGER", "TEAM_LEAD"}:
        answer += " Your own requests are excluded from the reviewer counts. The overview inbox may also show your personal requests; the reviewer counts are intentionally scoped to authorized staff."
    answer += " Shift swaps and task reviews are separate from leave and attendance corrections."
    return result(answer, "Leave reviewer queue, attendance corrections, shift swaps and tasks", metrics)

def leave_balance(access, choice):
    balances = _calculate_balances(access.db, access.user.employee_id)
    rows = [[LEAVE_TYPE_NAMES.get(bucket, bucket.title()), item.get("total"), item.get("used"), item.get("available")]
            for bucket, item in balances.items() if isinstance(item, dict)]
    available = float(balances["totalAvailable"])
    comp_off = float(balances.get("compoff", {}).get("available") or 0)
    dashboard_total = available + comp_off
    return result(f"Your overview Leave Balance is {dashboard_total:g} days, including {available:g} casual, sick and earned days plus {comp_off:g} comp-off days. "
                  "Pending requests count toward used leave. Comp-off and other leave types are listed separately.",
                  "Leave balance calculation", [("Overview leave balance", dashboard_total), ("Casual, sick and earned days", available),
                                                ("Comp-off days", comp_off)],
                  table=ChatTable(columns=["Leave type", "Quota", "Used or pending", "Available"], rows=rows),
                  description="Existing configured leave quota and balance service")


def leave_policy(access, choice):
    quotas = _leave_quotas(access.db, access.tenant)
    return result("These are the annual leave quotas used by the HRMS leave balance calculation. A blank quota means no fixed limit.",
                  "Leave configuration", table=ChatTable(columns=["Leave type", "Annual days"],
                  rows=[[LEAVE_TYPE_NAMES.get(bucket, bucket.title()), days] for bucket, days in quotas.items()]),
                  description="Existing active leave policies and application defaults")


def payroll(access, choice):
    start, _ = period_bounds(choice.period, "this_month")
    if start is None:
        start = company_today().replace(day=1)
    period = start.strftime("%B %Y")
    ids, _ = access.employee_ids()
    legacy_run_ids = select(m.PayslipRecord.payroll_run_id).where(
        m.PayslipRecord.employee_id.in_(ids),
        (m.PayslipRecord.tenant_id == access.tenant) | m.PayslipRecord.tenant_id.is_(None))
    # The payroll list includes older runs through authorized payslips. Only
    # legacy unscoped runs may use this fallback; explicit foreign ownership is never accepted.
    filters = ((m.PayrollRun.tenant_id == access.tenant) |
               (m.PayrollRun.tenant_id.is_(None) & m.PayrollRun.id.in_(legacy_run_ids)),
               (m.PayrollRun.organization_id == access.organization) | m.PayrollRun.organization_id.is_(None),
               normalize(m.PayrollRun.pay_period).in_(pay_period_variants(period)))
    return statuses(access.db, m.PayrollRun, m.PayrollRun.status, filters,
        ("Draft", "Calculated", "Pending Approval", "Approved", "Rejected", "Locked", "Paid"),
        f"payroll runs for {period}", "your organization", "Payroll runs", mapper=payroll_status)


def payslips(access, choice):
    filters = [m.PayslipRecord.employee_id == access.user.employee_id,
               (m.PayslipRecord.tenant_id == access.tenant) | m.PayslipRecord.tenant_id.is_(None),
               m.PayrollRun.status.in_(RELEASED_RUN_STATUSES),
               (m.PayrollRun.tenant_id == access.tenant) | m.PayrollRun.tenant_id.is_(None),
               (m.PayrollRun.organization_id == access.organization) | m.PayrollRun.organization_id.is_(None)]
    start, _ = period_bounds(choice.period)
    if start:
        filters.append(normalize(m.PayslipRecord.pay_period).in_(pay_period_variants(start.strftime("%B %Y"))))
    stmt = select(m.PayslipRecord.pay_period, m.PayrollRun.status).join(m.PayrollRun, m.PayrollRun.id == m.PayslipRecord.payroll_run_id).where(*filters)
    total = int(access.db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    rows = access.db.execute(stmt.order_by(m.PayslipRecord.created_at.desc()).limit(12)).all()
    return result(f"You have {total} released payslip records. Use your payslip page for the official document.", "Released personal payslips",
                  [("Released payslips", total)], table=ChatTable(columns=["Pay period", "Pay run status"], rows=[list(row) for row in rows]))


def tasks(access, choice):
    ids, scope = access.employee_ids(choice.scope)
    if access.role in {"MANAGER", "TEAM_LEAD"} and choice.scope == "team":
        ids = ids.where(m.Employee.id != access.user.employee_id)
        scope = "your authorized team, excluding your own assignments"
    filters = (m.TaskItem.assignee_id.in_(ids), (m.TaskItem.tenant_id == access.tenant) | m.TaskItem.tenant_id.is_(None))
    start, end = period_bounds(choice.period)
    if start:
        filters += (m.TaskItem.due_date >= start.isoformat(), m.TaskItem.due_date <= end.isoformat())
    rows = access.db.execute(select(m.TaskItem.title, m.TaskItem.status, m.TaskItem.due_date)
                             .where(*filters).order_by(m.TaskItem.due_date, m.TaskItem.id)).all()
    state = [(row.title, task_status(row.status), row.due_date) for row in rows]
    pending = [row for row in state if row[1] not in {"Done", "Cancelled"}]
    overdue = sum(row[2] is not None and str(row[2])[:10] < company_today().isoformat() for row in pending)
    dates = f" due from {start} through {end}" if start else " across all due dates"
    done = sum(row[1] == "Done" for row in state)
    cancelled = sum(row[1] == "Cancelled" for row in state)
    metrics = [("Assigned", len(rows)), ("Outstanding", len(pending)), ("Overdue outstanding", overdue),
               ("Done", done), ("Cancelled", cancelled)]
    answer = (f"There are {len(pending)} outstanding tasks out of {len(rows)} assigned tasks in {scope}{dates}. "
              "Completed and cancelled tasks are excluded from outstanding tasks.")
    if access.dashboard == "employee":
        metrics.append(("Overview pending-task count", len(rows) - done))
        answer += f" The Employee overview counts every task except Done ({len(rows) - done}), including cancelled records."
    if access.dashboard == "manager":
        overview_overdue = sum(row[1] != "Done" and row[2] is not None and str(row[2])[:10] < company_today().isoformat()
                               for row in state)
        metrics.append(("Overview-style overdue count", overview_overdue))
        answer += f" The Manager overview excludes Done when counting past-due tasks ({overview_overdue} within this scope), so cancelled records may differ."
    return result(answer, "Assigned tasks", metrics,
                  table=ChatTable(columns=["Task", "Status", "Due date"], rows=[list(row) for row in pending[:20]]),
                  description="GET /tasks; canonical task_status used by task API")

def performance(access, choice):
    ids, scope = access.employee_ids(choice.scope)
    if access.role in {"MANAGER", "TEAM_LEAD"} and choice.scope == "team":
        ids = access.team_directory_ids()
        scope = "your active managed team (excluding yourself)"
    authorized = _performance_employee_ids(access.db, access.user)
    filters = (m.PerformanceReview.employee_id.in_(ids), m.PerformanceReview.employee_id.in_(authorized),
               (m.PerformanceReview.tenant_id == access.tenant) | m.PerformanceReview.tenant_id.is_(None))
    start, end = period_bounds(choice.period)
    if start:
        filters += (func.substr(m.PerformanceReview.created_at, 1, 10) >= start.isoformat(),
                    func.substr(m.PerformanceReview.created_at, 1, 10) <= end.isoformat())
    response = statuses(access.db, m.PerformanceReview, m.PerformanceReview.status, filters,
                    ("Pending", "In Progress", "Completed", "Self-Submitted", "Approved", "Published"),
                    "performance reviews", scope, "Performance review records", mapper=review_status)
    response.answer += f" Reviews created from {start} through {end}." if start else " All recorded review cycles are included."
    if access.role == "EMPLOYEE" or choice.scope == "self":
        rows = access.db.execute(select(m.PerformanceReview.cycle, m.PerformanceReview.status, m.PerformanceReview.overall_score, m.PerformanceReview.rating)
            .where(*filters, m.PerformanceReview.employee_id == access.user.employee_id)
            .order_by(m.PerformanceReview.created_at.desc()).limit(12)).all()
        response.table = ChatTable(columns=["Cycle", "Status", "Score", "Rating"], rows=[[row[0], review_status(row[1]), row[2], row[3]] for row in rows])
    return response


def shifts(access, choice):
    ids, scope = access.employee_ids(choice.scope, own_only=access.role in {"IT_ADMIN", "TEAM_LEAD"})
    authorized = set(get_leave_accessible_employee_ids(access.db, access.user) or [])
    ids = ids.where(m.Employee.id.in_(authorized))
    _, end = period_bounds(choice.period, "today")
    as_of = min(end, company_today()).isoformat()
    recent = (select(m.ShiftAssignment.employee_id.label("employee_id"), func.max(m.ShiftAssignment.effective_date).label("date"))
              .where(m.ShiftAssignment.employee_id.in_(ids), m.ShiftAssignment.effective_date <= as_of)
              .group_by(m.ShiftAssignment.employee_id).subquery())
    rows = access.db.execute(select(m.Shift.name, func.count(distinct(m.ShiftAssignment.employee_id)))
        .join(m.ShiftAssignment, m.ShiftAssignment.shift_id == m.Shift.id)
        .join(recent, (recent.c.employee_id == m.ShiftAssignment.employee_id) & (recent.c.date == m.ShiftAssignment.effective_date))
        .where(m.Shift.tenant_id == access.tenant, m.Shift.is_active == 1).group_by(m.Shift.name).order_by(m.Shift.name)).all()
    return result(f"These are the current recorded shift assignments in {scope} as of {as_of}.", "Shift assignments and shifts",
                  table=ChatTable(columns=["Shift", "Employees assigned"], rows=[[name, int(n)] for name, n in rows[:25]]))


def holidays(access, choice):
    today = company_today().isoformat()
    department = (access.me.department or "").strip().lower()
    filters = [m.Holiday.tenant_id == access.tenant, m.Holiday.holiday_date >= today]
    if access.role not in ORG or access.permissions["scope"] not in {"All Organization Data", "All Organization Workflows"}:
        filters.append((m.Holiday.department.is_(None)) | normalize(m.Holiday.department).in_(("", "all", "all departments", department)))
    start, end = period_bounds(choice.period)
    label, period = "Upcoming holidays", f"upcoming holidays from {today} onward"
    if start:
        # Keep the calendar permission filters, replace the upcoming-date default.
        filters[1] = m.Holiday.holiday_date >= start.isoformat()
        filters.append(m.Holiday.holiday_date <= end.isoformat())
        label, period = "Holiday records", f"holidays from {start} through {end}"
    total = count(access.db, m.Holiday, *filters)
    rows = access.db.execute(select(m.Holiday.title, m.Holiday.holiday_date, m.Holiday.category).where(*filters)
                             .order_by(m.Holiday.holiday_date, m.Holiday.id).limit(12)).all()
    return result(f"There are {total} {period} within your permitted calendar scope.", "Company holiday calendar", [(label, total)],
                  table=ChatTable(columns=["Holiday", "Date", "Category"], rows=[list(row) for row in rows]))


def profile(access, choice):
    person = access.me
    return result("Here are the work profile fields available for your authenticated account.", "Your employee profile",
                  [("Name", person.name), ("Department", person.department), ("Designation", person.designation),
                   ("Work mode", person.work_mode), ("Role", access.role)])


def recruitment(access, choice):
    db = access.db
    jobs = count(db, m.JobPosting, m.JobPosting.tenant_id == access.tenant)
    open_filters = (m.JobPosting.tenant_id == access.tenant, normalize(m.JobPosting.status).in_(("open", "active", "published")))
    open_jobs = count(db, m.JobPosting, *open_filters)
    positions = db.scalar(select(func.coalesce(func.sum(m.JobPosting.openings), 0)).where(*open_filters))
    applicants = count(db, m.JobApplicant, m.JobApplicant.tenant_id == access.tenant)
    return result(f"There are {jobs} job postings, including {open_jobs} open or published postings with {positions} advertised positions, "
                  f"and {applicants} applicant records in your organization.",
                  "Recruitment jobs and applicants", [("Job postings", jobs), ("Open or published", open_jobs),
                  ("Advertised open positions", int(positions)), ("Applications", applicants)])


def onboarding(access, choice):
    return statuses(access.db, m.OnboardingCandidate, m.OnboardingCandidate.status,
                    (m.OnboardingCandidate.tenant_id == access.tenant,),
                    ("Pending", "In Progress", "Completed", "Hired", "Rejected", "Onboarding", "Offer Sent"),
                    "onboarding records", "your organization", "Onboarding candidates", pending=("Pending", "In Progress", "Onboarding"))


def offboarding(access, choice):
    ids, scope = access.employee_ids(choice.scope)
    return statuses(access.db, m.OffboardingRecord, m.OffboardingRecord.clearance_status,
                    (m.OffboardingRecord.employee_id.in_(ids), m.OffboardingRecord.tenant_id == access.tenant),
                    ("Pending Approval", "Pending", "In Progress", "Completed", "Cleared", "Exited", "Cancelled"), "offboarding records", scope,
                    "Offboarding records", pending=("Pending Approval", "Pending", "In Progress"))


def organization(access, choice):
    org = access.db.get(m.Organization, access.organization)
    return result("These are the current organization details associated with your authenticated account.", "Organization profile",
                  [("Organization", org.name), ("Status", org.status), ("Plan", org.plan_name)])


def permissions(access, choice):
    modules = access.permissions["modules"]
    actions = access.permissions["actions"]
    rows = [[name, sum(bool(allowed) for allowed in actions.get(name, {}).values())] for name, enabled in modules.items() if enabled]
    metrics = [("Enabled modules", len(rows))]
    if access.role in {"ADMIN", "IT_ADMIN"} and access.permitted(("Employees", "View Employees")):
        ids, _ = access.employee_ids(choice.scope)
        metrics.append(("Roles represented in permitted employee records", int(access.db.scalar(
            select(func.count(distinct(normalize(m.Employee.role)))).where(m.Employee.id.in_(ids))) or 0)))
    return result(f"Your effective permission scope is {access.permissions['scope']}. {len(rows)} modules are enabled for your account.",
                  "Effective role and user permissions", metrics,
                  table=ChatTable(columns=["Module", "Allowed actions"], rows=rows))


def workflows(access, choice):
    total = count(access.db, m.ApprovalWorkflow, m.ApprovalWorkflow.tenant_id == access.tenant, m.ApprovalWorkflow.kind == "workflows")
    return result(f"There are {total} configured approval workflow records for your organization.", "Approval workflow configuration", [("Workflow records", total)])


def assets(access, choice):
    return statuses(access.db, m.ItAsset, m.ItAsset.status, (m.ItAsset.tenant_id == access.tenant,),
                    ("In Stock", "Assigned", "In Repair", "Retired", "Lost"), "IT assets", "your organization", "IT asset inventory", mapper=asset_status)


def software(access, choice):
    db = access.db
    total, seats, used = db.execute(select(func.count(), func.coalesce(func.sum(m.ItSoftware.total_seats), 0),
        func.coalesce(func.sum(m.ItSoftware.used_seats), 0)).where(m.ItSoftware.tenant_id == access.tenant)).one()
    return result(f"There are currently {total} software records with {used} used seats out of {seats} configured seats in your organization.", "IT software inventory",
                  [("Software records", int(total)), ("Total seats", int(seats)), ("Used seats", int(used))])


def accounts(access, choice):
    ids, scope = access.employee_ids(choice.scope)
    db = access.db
    # The IT directory displays employee lifecycle status, even for records without a login account.
    employee_rows = db.scalars(select(m.Employee).where(m.Employee.id.in_(ids))).all()
    active = sum(bool(row.is_active) for row in employee_rows)
    suspended = sum(not row.is_active and profile_view(load_json(row.profile_json, {})).get("status") == "suspended"
                    for row in employee_rows)
    total = count(db, m.UserAccount, m.UserAccount.employee_id.in_(ids))
    locked = count(db, m.UserAccount, m.UserAccount.employee_id.in_(ids), m.UserAccount.is_locked == 1)
    return result(f"The employee account directory has {len(employee_rows)} records in {scope}, including {active} active records. "
                  f"Separately, {total} linked login accounts exist, of which {locked} are locked. Lock and lifecycle status are different.",
                  "Employee directory and login accounts", [("Directory records", len(employee_rows)), ("Active directory records", active),
                  ("Suspended directory records", suspended), ("Deactivated directory records", len(employee_rows) - active - suspended),
                  ("Accounts", total), ("Locked accounts", locked), ("Unlocked accounts", total - locked)],
                  description="GET /employees?includeInactive=true; linked UserAccount login lock state")

def tickets(access, choice):
    can_view_org = access.role in IT_TICKET_ROLES
    ids, scope = access.employee_ids(choice.scope, own_only=not can_view_org)
    filters = [m.SupportTicket.tenant_id == access.tenant]
    if not can_view_org or choice.scope != "auto" or access.permissions.get("scope") not in {"All Organization Data", "All Organization Workflows"}:
        filters.append(m.SupportTicket.employee_id.in_(ids))
    else:
        scope = "your organization's support queue"
    return statuses(access.db, m.SupportTicket, m.SupportTicket.status, filters,
                    ("Open", "Pending", "In Progress", "Resolved", "Closed", "Escalated"), "support tickets", scope,
                    "Support tickets", pending=("Open", "Pending", "In Progress", "Escalated"), mapper=ticket_status)

def integrations(access, choice):
    return statuses(access.db, m.OrgIntegration, m.OrgIntegration.connection_status, (m.OrgIntegration.tenant_id == access.tenant,),
                    ("Connected", "Disconnected", "Pending", "Error"), "integration records", "your organization", "Integration connection statuses")


def reports(access, choice):
    items = [name for name in ("employees", "attendance", "leave_requests", "performance", "tasks") if access.allows(name)]
    metrics = [("Available data categories", len(items))]
    ids, scope = access.employee_ids(choice.scope)
    if access.allows("employees"):
        report_ids = ids.where(m.Employee.id.in_(get_leave_accessible_employee_ids(access.db, access.user) or []))
        metrics.append(("Employee records", count(access.db, m.Employee, m.Employee.id.in_(report_ids))))
    return result("Your authorized reports and statistics cover the enabled categories below. Open Reports for the existing reporting interface.",
                  "Effective report permissions and employee directory", metrics,
                  table=ChatTable(columns=["Available category"], rows=[[name.replace("_", " ").title()] for name in items]))


def guidance(access, intent):
    guide = get_guide(intent, access.dashboard)
    return result(guide.answer, "Verified application guidance", description=guide.source)


def add_employee_help(access, choice):
    return guidance(access, "add_employee_help")


def leave_help(access, choice):
    return guidance(access, "leave_help")


def payslip_help(access, choice):
    return guidance(access, "payslip_help")


HANDLERS: dict[str, Callable[[Access, ToolChoice], ChatResponse]] = {
    handler.__name__: handler for handler in (platform_overview, subscriptions, expiries, licenses, billing,
        employees, departments, attendance, leave_requests, approvals, leave_balance, leave_policy, payroll, payslips, tasks,
        performance, shifts, holidays, profile, recruitment, onboarding, offboarding, reports, organization, permissions,
        workflows, assets, software, accounts, tickets, integrations, add_employee_help, leave_help, payslip_help)
}
