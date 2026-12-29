"""Read-only allowlisted HRMS queries. Select only fields needed by each answer."""
from collections import Counter
from datetime import timedelta
from typing import Callable

from sqlalchemy import distinct, func, select

from app.core.security import company_today, get_leave_accessible_employee_ids
from app.models import core as m
from app.routers.v1.leaves import _calculate_balances, _leave_quotas
from app.routers.v1.payroll import RELEASED_RUN_STATUSES
from app.routers.v1.performance import _performance_employee_ids
from app.schemas.chatbot import ChatResponse, ChatTable, Source, Statistic, ToolChoice
from app.services.field_rules import LEAVE_TYPE_NAMES, pay_period_variants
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


def status_groups(db, model, status_column, filters, known):
    labels = {value.casefold(): value for value in known}
    values = Counter()
    for status, total in db.execute(select(normalize(status_column), func.count()).select_from(model)
                                    .where(*filters).group_by(normalize(status_column))):
        values[labels.get(status or "", "Other")] += int(total)
    return values


def statuses(db, model, status_column, filters, known, label, scope, source, *, pending=None):
    values = status_groups(db, model, status_column, filters, known)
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
    return result(f"The platform has {organizations} registered organizations, including {active} active organizations.",
                  "Organizations, tenants and employee accounts", [("Organizations", organizations), ("Active organizations", active),
                  ("Other organization statuses", organizations - active), ("Tenants", tenants), ("Active tenants", active_tenants),
                  ("Active organization employees", registered)])


def subscriptions(access, choice):
    db = access.db
    plans = count(db, m.SubscriptionPlan, m.SubscriptionPlan.is_archived.is_(False))
    subscriptions = count(db, m.OrganizationSubscription)
    active = count(db, m.OrganizationSubscription, normalize(m.OrganizationSubscription.status) == "active")
    pending = count(db, m.SubscriptionRequest, normalize(m.SubscriptionRequest.status) == "pending")
    return result(f"There are {subscriptions} subscription records, {active} active subscriptions and {pending} pending requests.",
                  "Subscription plans, subscriptions and requests", [("Available plan records", plans), ("Subscriptions", subscriptions),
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
    total = count(db, m.CompanyLicense)
    active = count(db, m.CompanyLicense, normalize(m.CompanyLicense.status) == "active",
                   (m.CompanyLicense.expires_at.is_(None)) | (func.trim(m.CompanyLicense.expires_at) == "") | (func.substr(m.CompanyLicense.expires_at, 1, 10) >= today))
    overdue = count(db, m.CompanyLicense, (normalize(m.CompanyLicense.status) == "expired") |
                    ((normalize(m.CompanyLicense.status) == "active") & (func.trim(m.CompanyLicense.expires_at) != "") & (func.substr(m.CompanyLicense.expires_at, 1, 10) < today)))
    return result(f"Of {total} license records, {active} are active and {overdue} are expired.", "Company licenses",
                  [("Licenses", total), ("Active", active), ("Expired", overdue), ("Other statuses", total - active - overdue)])


def billing(access, choice):
    return statuses(access.db, m.SaInvoice, m.SaInvoice.status, (), ("Pending", "Paid", "Overdue", "Cancelled", "Partially Paid"),
                    "invoice records", "the platform", "Platform invoices", pending=("Pending", "Overdue", "Partially Paid"))


def employees(access, choice):
    ids, scope = access.employee_ids(choice.scope)
    total = count(access.db, m.Employee, m.Employee.id.in_(ids))
    active = count(access.db, m.Employee, m.Employee.id.in_(ids), m.Employee.is_active == 1)
    return result(f"There are {total} employee records in {scope}, including {active} active employees.", "Employee directory",
                  [("Employees", total), ("Active", active), ("Inactive", total - active)])


def departments(access, choice):
    ids, scope = access.employee_ids(choice.scope)
    stmt = access.department_query().with_only_columns(m.Department.name, m.Department.status)
    if access.role == "MANAGER" or access.permissions["scope"] not in {"All Organization Data", "All Organization Workflows"} or choice.scope != "auto":
        names = select(normalize(m.Employee.department)).where(m.Employee.id.in_(ids))
        stmt = stmt.where(normalize(m.Department.name).in_(names))
    rows = access.db.execute(stmt).all()
    active = sum(str(row.status).strip().lower() == "active" for row in rows)
    return result(f"There are {len(rows)} department records in {scope}.", "Department directory",
                  [("Departments", len(rows)), ("Active departments", active)],
                  table=ChatTable(columns=["Department", "Status"], rows=[list(row) for row in rows[:25]]))


def attendance(access, choice):
    ids, scope = access.employee_ids(choice.scope, own_only=access.role == "IT_ADMIN")
    start, end = period_bounds(choice.period, "today")
    filters = (m.AttendanceRecord.employee_id.in_(ids), m.AttendanceRecord.work_date >= start.isoformat(),
               m.AttendanceRecord.work_date <= end.isoformat())
    recorded = int(access.db.scalar(select(func.count(distinct(m.AttendanceRecord.employee_id))).where(*filters)) or 0)
    present = int(access.db.scalar(select(func.count(distinct(m.AttendanceRecord.employee_id))).where(
        *filters, normalize(m.AttendanceRecord.status).in_(("present", "late", "half day", "half-day")))) or 0)
    present_label = "Employees recorded present" if start == end else "Employees with a present record"
    return result(f"From {start} to {end}, {present} distinct employees in {scope} have a recorded present attendance status. "
                  "Missing attendance rows are not counted as absences.", "Attendance records",
                  [(present_label, present), ("Employees with attendance records", recorded)], description="Recorded attendance status; distinct employee count")


def leave_requests(access, choice):
    ids, scope = access.employee_ids(choice.scope, own_only=access.role == "IT_ADMIN")
    filters = [m.LeaveRequest.employee_id.in_(ids)]
    start, end = period_bounds(choice.period)
    if start:
        filters.extend([m.LeaveRequest.start_date <= end.isoformat(), m.LeaveRequest.end_date >= start.isoformat()])
    return statuses(access.db, m.LeaveRequest, m.LeaveRequest.status, filters,
        ("Pending", "Approved", "Rejected", "Cancelled", "Escalated"), "leave requests", scope,
        "Leave requests", pending=("Pending", "Escalated"))


def approvals(access, choice):
    ids, scope = access.employee_ids(choice.scope)
    db = access.db
    pending = count(db, m.LeaveRequest, m.LeaveRequest.employee_id.in_(ids), normalize(m.LeaveRequest.status) == "pending")
    metrics = [("Pending leave requests", pending)]
    if access.permitted(("Attendance", "View Attendance")):
        regularizations = count(db, m.AttendanceRegularization, m.AttendanceRegularization.employee_id.in_(ids),
                                normalize(m.AttendanceRegularization.status) == "pending")
        swaps = count(db, m.ShiftSwapRequest, m.ShiftSwapRequest.employee_id.in_(ids), m.ShiftSwapRequest.tenant_id == access.tenant,
                      normalize(m.ShiftSwapRequest.status) == "pending")
        metrics += [("Pending attendance corrections", regularizations), ("Pending shift swaps", swaps)]
    if access.allows("tasks"):
        metrics.append(("Tasks awaiting manager", count(db, m.TaskItem, m.TaskItem.assignee_id.in_(ids),
            (m.TaskItem.tenant_id == access.tenant) | m.TaskItem.tenant_id.is_(None), m.TaskItem.waiting_for_manager == 1)))
    return result(f"These are the recorded pending approvals in {scope} for your permitted modules. Review them through the existing dashboard.",
                  "Leave requests, attendance corrections, shift swaps and tasks", metrics)


def leave_balance(access, choice):
    balances = _calculate_balances(access.db, access.user.employee_id)
    rows = [[LEAVE_TYPE_NAMES.get(bucket, bucket.title()), item.get("total"), item.get("used"), item.get("available")]
            for bucket, item in balances.items() if isinstance(item, dict)]
    available = float(balances["totalAvailable"])
    return result(f"Your recorded casual, sick and earned leave balance is {available:g} days. Pending requests count toward used leave. Comp-off and other leave types are listed separately.",
                  "Leave balance calculation", [("Casual, sick and earned days", available)],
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
    filters = (m.PayrollRun.tenant_id == access.tenant,
               (m.PayrollRun.organization_id == access.organization) | m.PayrollRun.organization_id.is_(None),
               normalize(m.PayrollRun.pay_period).in_(pay_period_variants(period)))
    return statuses(access.db, m.PayrollRun, m.PayrollRun.status, filters,
        ("Draft", "Submitted", "Pending Approval", "Approved", "Rejected", "Locked", "Paid"),
        f"payroll runs for {period}", "your organization", "Payroll runs")


def payslips(access, choice):
    filters = [m.PayslipRecord.employee_id == access.user.employee_id,
               (m.PayslipRecord.tenant_id == access.tenant) | m.PayslipRecord.tenant_id.is_(None),
               m.PayrollRun.status.in_(RELEASED_RUN_STATUSES), m.PayrollRun.tenant_id == access.tenant,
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
    filters = (m.TaskItem.assignee_id.in_(ids), (m.TaskItem.tenant_id == access.tenant) | m.TaskItem.tenant_id.is_(None))
    total = count(access.db, m.TaskItem, *filters)
    pending_filters = (*filters, normalize(m.TaskItem.status).notin_(("completed", "done", "cancelled")))
    remaining = count(access.db, m.TaskItem, *pending_filters)
    rows = access.db.execute(select(m.TaskItem.title, m.TaskItem.status, m.TaskItem.due_date).where(*pending_filters)
                             .order_by(m.TaskItem.due_date, m.TaskItem.id).limit(20)).all()
    return result(f"There are {remaining} outstanding tasks out of {total} assigned tasks in {scope}.", "Assigned tasks",
                  [("Assigned", total), ("Outstanding", remaining)],
                  table=ChatTable(columns=["Task", "Status", "Due date"], rows=[list(row) for row in rows]))


def performance(access, choice):
    ids, scope = access.employee_ids(choice.scope)
    authorized = _performance_employee_ids(access.db, access.user)
    filters = (m.PerformanceReview.employee_id.in_(ids), m.PerformanceReview.employee_id.in_(authorized),
               (m.PerformanceReview.tenant_id == access.tenant) | m.PerformanceReview.tenant_id.is_(None))
    response = statuses(access.db, m.PerformanceReview, m.PerformanceReview.status, filters,
                    ("Draft", "Pending", "Submitted", "In Progress", "Completed", "Approved", "Published"),
                    "performance reviews", scope, "Performance review records")
    if access.role == "EMPLOYEE" or choice.scope == "self":
        rows = access.db.execute(select(m.PerformanceReview.cycle, m.PerformanceReview.status, m.PerformanceReview.overall_score, m.PerformanceReview.rating)
            .where(*filters, m.PerformanceReview.employee_id == access.user.employee_id)
            .order_by(m.PerformanceReview.created_at.desc()).limit(12)).all()
        response.table = ChatTable(columns=["Cycle", "Status", "Score", "Rating"], rows=[list(row) for row in rows])
    return response


def shifts(access, choice):
    ids, scope = access.employee_ids(choice.scope, own_only=access.role in {"IT_ADMIN", "TEAM_LEAD"})
    authorized = set(get_leave_accessible_employee_ids(access.db, access.user) or [])
    ids = ids.where(m.Employee.id.in_(authorized))
    today = company_today().isoformat()
    recent = (select(m.ShiftAssignment.employee_id.label("employee_id"), func.max(m.ShiftAssignment.effective_date).label("date"))
              .where(m.ShiftAssignment.employee_id.in_(ids), m.ShiftAssignment.effective_date <= today)
              .group_by(m.ShiftAssignment.employee_id).subquery())
    rows = access.db.execute(select(m.Shift.name, func.count(distinct(m.ShiftAssignment.employee_id)))
        .join(m.ShiftAssignment, m.ShiftAssignment.shift_id == m.Shift.id)
        .join(recent, (recent.c.employee_id == m.ShiftAssignment.employee_id) & (recent.c.date == m.ShiftAssignment.effective_date))
        .where(m.Shift.tenant_id == access.tenant, m.Shift.is_active == 1).group_by(m.Shift.name).order_by(m.Shift.name)).all()
    return result(f"These are the current recorded shift assignments in {scope} as of {today}.", "Shift assignments and shifts",
                  table=ChatTable(columns=["Shift", "Employees assigned"], rows=[[name, int(n)] for name, n in rows[:25]]))


def holidays(access, choice):
    today = company_today().isoformat()
    department = (access.me.department or "").strip().lower()
    filters = [m.Holiday.tenant_id == access.tenant, m.Holiday.holiday_date >= today]
    if access.role not in ORG or access.permissions["scope"] not in {"All Organization Data", "All Organization Workflows"}:
        filters.append((m.Holiday.department.is_(None)) | normalize(m.Holiday.department).in_(("", "all", "all departments", department)))
    total = count(access.db, m.Holiday, *filters)
    rows = access.db.execute(select(m.Holiday.title, m.Holiday.holiday_date, m.Holiday.category).where(*filters)
                             .order_by(m.Holiday.holiday_date, m.Holiday.id).limit(12)).all()
    return result(f"There are {total} upcoming holiday records available to you.", "Company holiday calendar", [("Upcoming holidays", total)],
                  table=ChatTable(columns=["Holiday", "Date", "Category"], rows=[list(row) for row in rows]))


def profile(access, choice):
    person = access.me
    return result("Here are the work profile fields available for your authenticated account.", "Your employee profile",
                  [("Name", person.name), ("Department", person.department), ("Designation", person.designation),
                   ("Work mode", person.work_mode), ("Role", access.role)])


def recruitment(access, choice):
    db = access.db
    jobs = count(db, m.JobPosting, m.JobPosting.tenant_id == access.tenant)
    open_jobs = count(db, m.JobPosting, m.JobPosting.tenant_id == access.tenant,
                      normalize(m.JobPosting.status).in_(("open", "active", "published")))
    applicants = count(db, m.JobApplicant, m.JobApplicant.tenant_id == access.tenant)
    return result(f"There are {jobs} job postings, {open_jobs} open or published postings and {applicants} applicant records in your organization.",
                  "Recruitment jobs and applicants", [("Job postings", jobs), ("Open or published", open_jobs), ("Applications", applicants)])


def onboarding(access, choice):
    return statuses(access.db, m.OnboardingCandidate, m.OnboardingCandidate.status,
                    (m.OnboardingCandidate.tenant_id == access.tenant,),
                    ("Pending", "In Progress", "Completed", "Hired", "Rejected", "Onboarding", "Offer Sent"),
                    "onboarding records", "your organization", "Onboarding candidates", pending=("Pending", "In Progress", "Onboarding"))


def offboarding(access, choice):
    ids, scope = access.employee_ids(choice.scope)
    return statuses(access.db, m.OffboardingRecord, m.OffboardingRecord.clearance_status,
                    (m.OffboardingRecord.employee_id.in_(ids), m.OffboardingRecord.tenant_id == access.tenant),
                    ("Pending", "In Progress", "Completed", "Cancelled"), "offboarding records", scope,
                    "Offboarding records", pending=("Pending", "In Progress"))


def organization(access, choice):
    org = access.db.get(m.Organization, access.organization)
    return result("These are the organization details associated with your authenticated account.", "Organization profile",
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
                    ("In Stock", "Assigned", "In Use", "Maintenance", "Retired", "Available"), "IT assets", "your organization", "IT asset inventory")


def software(access, choice):
    db = access.db
    total, seats, used = db.execute(select(func.count(), func.coalesce(func.sum(m.ItSoftware.total_seats), 0),
        func.coalesce(func.sum(m.ItSoftware.used_seats), 0)).where(m.ItSoftware.tenant_id == access.tenant)).one()
    return result(f"There are {total} software records with {used} used seats out of {seats} configured seats.", "IT software inventory",
                  [("Software records", int(total)), ("Total seats", int(seats)), ("Used seats", int(used))])


def accounts(access, choice):
    ids, scope = access.employee_ids(choice.scope)
    total = count(access.db, m.UserAccount, m.UserAccount.employee_id.in_(ids))
    locked = count(access.db, m.UserAccount, m.UserAccount.employee_id.in_(ids), m.UserAccount.is_locked == 1)
    return result(f"There are {total} user accounts in {scope}. {locked} are locked.", "Employee user accounts",
                  [("Accounts", total), ("Locked accounts", locked), ("Unlocked accounts", total - locked)])


def tickets(access, choice):
    ids, scope = access.employee_ids(choice.scope, own_only=access.role in {"EMPLOYEE", "TEAM_LEAD"})
    return statuses(access.db, m.SupportTicket, m.SupportTicket.status,
                    (m.SupportTicket.tenant_id == access.tenant, m.SupportTicket.employee_id.in_(ids)),
                    ("Open", "Pending", "In Progress", "Resolved", "Closed", "Escalated"), "support tickets", scope,
                    "Support tickets", pending=("Open", "Pending", "In Progress", "Escalated"))


def integrations(access, choice):
    return statuses(access.db, m.OrgIntegration, m.OrgIntegration.connection_status, (m.OrgIntegration.tenant_id == access.tenant,),
                    ("Connected", "Disconnected", "Pending", "Error"), "integration records", "your organization", "Integration connection statuses")


def reports(access, choice):
    items = [name for name in ("employees", "attendance", "leave_requests", "performance", "tasks") if access.allows(name)]
    metrics = [("Available data categories", len(items))]
    ids, scope = access.employee_ids(choice.scope)
    if access.allows("employees"):
        metrics.append(("Employee records", count(access.db, m.Employee, m.Employee.id.in_(ids))))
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
