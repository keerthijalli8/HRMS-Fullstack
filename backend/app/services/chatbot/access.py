"""Server-owned capabilities, dashboard authorization and conservative employee scope."""
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.security import (
    AppError, CurrentUser, _canonical_role, _direct_report_ids, active_task_assignee_filters, assigned_department_filters, ensure_tenant_access, get_employee_access_status, get_task_team_employee_ids,
    require_platform_admin, require_verified_tenant_context, resolve_employee_tenant_context,
)
from app.models.core import Department, Employee, Organization, TenantRecord, UserAccount
from app.services.permissions_service import get_effective_permissions

PLATFORM = frozenset({"SUPER_ADMIN"})
ORG = frozenset({"ADMIN", "HR"})
LEADERS = ORG | {"MANAGER", "TEAM_LEAD"}
TENANT_ROLES = LEADERS | {"IT_ADMIN", "EMPLOYEE"}
DASHBOARDS = {
    "super-admin": PLATFORM, "admin": frozenset({"ADMIN"}), "hr": ORG,
    "it-admin": frozenset({"IT_ADMIN"}), "manager": frozenset({"MANAGER"}),
    "team-lead": frozenset({"TEAM_LEAD"}), "employee": frozenset({"EMPLOYEE"}),
}
NAMES = {"super-admin": "Platform", "admin": "Organization Admin", "hr": "HR",
         "it-admin": "IT Administration", "manager": "Manager", "team-lead": "Team Lead", "employee": "Employee"}
FULL_SCOPES = {"All Organization Data", "All Organization Workflows"}
DEPARTMENT_SCOPES = {"Assigned Department Only", "Assigned Department Workflows"}
TEAM_SCOPES = {"Assigned Team Only", "Assigned Team Workflows"}
OWN_SCOPES = {"Own Records Only", "Only Assigned Approval Requests"}
CUSTOM_SCOPES = {"Custom Scope", "Custom Department Scope"}


@dataclass(frozen=True)
class Capability:
    roles: frozenset[str]
    prompt: str
    permission: tuple[str, str] | None = None
    organization_wide: bool = False


CAPABILITIES = {
    "platform_overview": Capability(PLATFORM, "How many active organizations are registered?"),
    "subscriptions": Capability(PLATFORM, "What subscriptions and pending requests exist?"),
    "expiries": Capability(PLATFORM, "Which organizations have expiring subscriptions?"),
    "licenses": Capability(PLATFORM, "How many licenses are active or expired?"),
    "billing": Capability(PLATFORM, "What is the platform billing status?"),
    "employees": Capability(LEADERS | {"IT_ADMIN"}, "How many employees are in my permitted scope?", ("Employees", "View Employees")),
    "departments": Capability(ORG | {"MANAGER"}, "How many departments are there?", ("Departments", "View Departments")),
    "attendance": Capability(TENANT_ROLES, "How many employees are present today?", ("Attendance", "View Attendance")),
    "leave_requests": Capability(TENANT_ROLES, "How many leave requests are pending?", ("Leaves", "View Leave Requests")),
    "leave_balance": Capability(TENANT_ROLES, "What is my remaining leave balance?", ("Leaves", "View Leave Requests")),
    "leave_policy": Capability(TENANT_ROLES, "What are my leave policies?", ("Leaves", "View Leave Requests")),
    "payroll": Capability(ORG, "What is the status of this month's payroll?", ("Payroll", "View Payroll"), True),
    "payslips": Capability(TENANT_ROLES, "Are my payslips available?", ("Payroll", "View Payroll")),
    "approvals": Capability(LEADERS, "What approvals are pending?", ("Leaves", "View Leave Requests")),
    "tasks": Capability(LEADERS | {"EMPLOYEE"}, "What tasks are pending?", ("Dashboard", "View Dashboard")),
    "performance": Capability(LEADERS | {"EMPLOYEE"}, "What is my performance review status?", ("Performance", "View Performance")),
    "shifts": Capability(TENANT_ROLES, "What shift assignments are available?", ("Attendance", "View Attendance")),
    "holidays": Capability(TENANT_ROLES, "What holidays are coming up?", ("Attendance", "View Attendance")),
    "profile": Capability(TENANT_ROLES, "Show my work profile", ("Dashboard", "View Dashboard")),
    "recruitment": Capability(ORG, "How many job openings and applicants are there?", ("Employees", "View Employees"), True),
    "onboarding": Capability(ORG, "What is the onboarding status?", ("Employees", "View Employees"), True),
    "offboarding": Capability(ORG, "What offboarding cases are pending?", ("Employees", "View Employees")),
    "reports": Capability(LEADERS, "Show my available reports", ("Reports & Audits", "View Reports")),
    "organization": Capability(ORG, "Show organization settings and status", ("Organization Profile", "View Organization Profile"), True),
    "permissions": Capability(TENANT_ROLES, "What access permissions do I have?", ("Settings", "View Settings")),
    "workflows": Capability(frozenset({"ADMIN"}), "How many approval workflows are configured?", ("Workflow Management", "View Approval Workflows"), True),
    "assets": Capability(frozenset({"IT_ADMIN"}), "How many IT assets are assigned?", ("Employees", "View Employees"), True),
    "software": Capability(frozenset({"IT_ADMIN"}), "What is the software license utilization?", ("Integrations", "View Integrations"), True),
    "accounts": Capability(frozenset({"IT_ADMIN", "ADMIN"}), "How many employee accounts are locked?", ("Employees", "View Employees")),
    "tickets": Capability(TENANT_ROLES, "How many support tickets are pending?", ("Dashboard", "View Dashboard")),
    "integrations": Capability(frozenset({"IT_ADMIN", "ADMIN"}), "What integrations are connected?", ("Integrations", "View Integrations"), True),
    "add_employee_help": Capability(ORG | {"IT_ADMIN"}, "How do I add a new employee?", ("Employees", "Add Employee"), True),
    "leave_help": Capability(TENANT_ROLES, "How do I apply for leave?", ("Leaves", "Apply for Leave")),
    "payslip_help": Capability(TENANT_ROLES, "How do I find my payslips?", ("Payroll", "View Payroll")),
}

PREFERRED = {
    "super-admin": ("platform_overview", "expiries", "subscriptions", "billing"),
    "admin": ("employees", "departments", "attendance", "leave_requests", "workflows"),
    "hr": ("attendance", "leave_requests", "recruitment", "onboarding", "payroll", "add_employee_help"),
    "it-admin": ("assets", "accounts", "tickets", "software", "integrations"),
    "manager": ("employees", "attendance", "leave_requests", "approvals", "tasks", "performance"),
    "team-lead": ("tasks", "attendance", "leave_requests", "employees", "performance"),
    "employee": ("leave_balance", "attendance", "payslips", "tasks", "holidays"),
}

ROLE_PROMPTS = {
    "employee": {"attendance": "What is my attendance today?", "leave_requests": "What is my leave request status?", "tasks": "What tasks are assigned to me?"},
    "it-admin": {"attendance": "What is my attendance today?", "leave_requests": "What is my leave request status?"},
    "manager": {"employees": "How many employees are in my managed team?", "tasks": "What tasks are pending for my team?"},
    "team-lead": {"employees": "How many team members can I view?", "tasks": "What tasks are pending for my team?"},
}

# Fixed application routes verified against each module router; no model-supplied URLs.
ROUTES = {
    "super-admin": {"platform_overview": "tenants", "subscriptions": "subscriptions", "expiries": "subscriptions", "licenses": "subscriptions", "billing": "billing"},
    "admin": {"employees": "employees", "departments": "departments", "attendance": "attendance", "leave_requests": "leaves", "approvals": "leaves", "leave_balance": "leaves", "leave_policy": "hr-configuration", "payroll": "payroll", "payslips": "payroll", "performance": "performance", "shifts": "shifts", "holidays": "calendar", "profile": "my-space", "reports": "reports", "organization": "organization", "permissions": "permissions", "workflows": "workflows", "accounts": "users", "tickets": "help-support", "integrations": "integrations", "add_employee_help": "employees", "leave_help": "leaves", "payslip_help": "payroll"},
    "hr": {"employees": "employee-management", "departments": "teams", "attendance": "attendance", "leave_requests": "leave", "approvals": "approvals", "leave_balance": "leave", "leave_policy": "hr-settings", "payroll": "payroll", "payslips": "payroll", "tasks": "my-tasks", "performance": "performance", "shifts": "shifts-roster", "holidays": "leave", "profile": "my-space", "recruitment": "recruitment", "onboarding": "onboarding", "offboarding": "offboarding", "reports": "reports", "organization": "hr-settings", "permissions": "hr-settings", "tickets": "support", "add_employee_help": "employee-management", "leave_help": "leave", "payslip_help": "payroll"},
    "it-admin": {"employees": "accounts", "attendance": "my-space", "leave_requests": "my-space", "leave_balance": "my-space", "leave_policy": "my-space", "assets": "inventory", "software": "inventory", "accounts": "accounts", "permissions": "access", "tickets": "desk", "reports": "reports", "integrations": "settings", "profile": "my-space", "holidays": "calendar", "add_employee_help": "accounts", "leave_help": "my-space"},
    "manager": {"employees": "team", "departments": "team", "attendance": "attendance", "leave_requests": "leave", "approvals": "leave", "leave_balance": "myleave", "leave_policy": "myleave", "tasks": "tasks", "performance": "performance", "shifts": "shifts", "holidays": "holidays", "profile": "profile", "reports": "reports", "permissions": "settings", "tickets": "support", "payslips": "payslips", "leave_help": "myleave", "payslip_help": "payslips"},
    "team-lead": {"employees": "team", "attendance": "team-attendance", "leave_requests": "leave", "approvals": "approvals", "leave_balance": "my-leave", "leave_policy": "my-leave", "tasks": "tasks", "performance": "performance", "holidays": "calendar", "profile": "my-space", "reports": "team-reports", "permissions": "settings", "tickets": "support", "leave_help": "my-leave", "payslips": "my-payslip", "payslip_help": "my-payslip"},
    "employee": {"attendance": "attendance", "leave_requests": "leave", "leave_balance": "leave", "leave_policy": "leave", "tasks": "tasks", "payslips": "finance/payroll", "performance": "performance", "shifts": "shifts", "holidays": "holidays", "profile": "profile", "permissions": "settings", "tickets": "support", "leave_help": "leave", "payslip_help": "finance/payroll"},
}


def role_of(user: CurrentUser) -> str:
    role = str(user.role).strip().upper()
    return "HR" if role == "HR_ADMIN" else role


class Access:
    def __init__(self, db: Session, user: CurrentUser, dashboard: str):
        self.db, self.user, self.dashboard = db, user, dashboard
        self.role = role_of(user)
        if self.role not in DASHBOARDS.get(dashboard, frozenset()):
            raise AppError(403, "You are not authorized for this dashboard.", code="CHATBOT_DASHBOARD_DENIED")
        if user.account_status != "ACTIVE" or not user.can_login:
            raise AppError(403, "Your account is currently restricted.", code="CHATBOT_ACCOUNT_RESTRICTED")
        self.me = db.get(Employee, user.employee_id)
        if not self.me or not user.id:
            raise AppError(403, "Employee identity could not be verified.", code="CHATBOT_IDENTITY_REQUIRED")
        self.token_version = self.me.token_version
        self.verify_identity()
        if self.role == "SUPER_ADMIN":
            require_platform_admin(user)
            self.tenant = None
            self.organization = None
            self.permissions = {}
        else:
            self.tenant = require_verified_tenant_context(db, user)
            self.organization = user.organization_id
            self.refresh_permissions()

    def verify_identity(self):
        current = self.db.execute(select(Employee.role, Employee.token_version, Employee.is_active, Employee.organization_id,
            UserAccount.id, UserAccount.role.label("account_role"), UserAccount.is_locked).join(
            UserAccount, UserAccount.employee_id == Employee.id).where(Employee.id == self.user.employee_id)).one_or_none()
        if (not current or current.id != self.user.id or current.is_locked or not current.is_active
                or _canonical_role(current.role) != _canonical_role(self.user.role)
                or _canonical_role(current.account_role) != _canonical_role(current.role)
                or current.token_version != self.token_version or current.organization_id != self.user.organization_id):
            raise AppError(403, "Your authenticated account has changed. Please sign in again.", code="CHATBOT_IDENTITY_REQUIRED")

    def refresh_permissions(self):
        self.permissions = get_effective_permissions(self.db, self.user.employee_id, self.user.role, self.me.designation)
        if not self.permitted(("Dashboard", "View Dashboard")):
            raise AppError(403, "Dashboard permission is required.", code="CHATBOT_PERMISSION_DENIED")

    def permitted(self, permission):
        if permission is None:
            return self.role == "SUPER_ADMIN"
        module, action = permission
        return bool(self.permissions.get("modules", {}).get(module) and self.permissions.get("actions", {}).get(module, {}).get(action))

    def allows(self, intent: str) -> bool:
        capability = CAPABILITIES.get(intent)
        if not capability or self.role not in capability.roles or not self.permitted(capability.permission):
            return False
        return not capability.organization_wide or self.permissions.get("scope") in FULL_SCOPES

    def assert_allowed(self, intent: str):
        # Called before each retrieval, including after an external provider returns.
        self.db.expire_all()
        self.verify_identity()
        if get_employee_access_status(self.db, self.user.employee_id)["status"] != "ACTIVE":
            raise AppError(403, "Your account is currently restricted.", code="CHATBOT_ACCOUNT_RESTRICTED")
        if self.role != "SUPER_ADMIN":
            require_verified_tenant_context(self.db, self.user)
            organization, tenant = resolve_employee_tenant_context(self.db, self.me)
            ensure_tenant_access(self.user.role, organization, tenant, self.db)
            verified = self.db.scalar(select(func.count()).select_from(Organization).join(TenantRecord, Organization.tenant_id == TenantRecord.id).where(
                Organization.id == self.organization, Organization.tenant_id == self.tenant,
                func.lower(func.trim(Organization.status)) == "active", func.lower(func.trim(TenantRecord.status)) == "active"))
            org_count = self.db.scalar(select(func.count()).select_from(Organization).where(Organization.tenant_id == self.tenant))
            if verified != 1 or org_count != 1:
                raise AppError(403, "Organization access has changed.", code="CHATBOT_PERMISSION_DENIED")
            self.refresh_permissions()
        if not self.allows(intent):
            raise AppError(403, "This information is outside your authorized HRMS scope.", code="CHATBOT_PERMISSION_DENIED")

    def suggestions(self):
        ordered = list(dict.fromkeys((*PREFERRED[self.dashboard], *CAPABILITIES)))
        return [ROLE_PROMPTS.get(self.dashboard, {}).get(name, CAPABILITIES[name].prompt) for name in ordered if self.allows(name)][:5]

    def department_query(self):
        return select(Department).where(Department.tenant_id == self.tenant,
            (Department.organization_id == self.organization) | Department.organization_id.is_(None))

    def assigned_departments(self):
        stmt = select(Department).where(*assigned_department_filters(self.user, self.tenant))
        return [str(row.name).strip().lower() for row in self.db.scalars(stmt)]

    def team_directory_ids(self):
        allowed, _ = self.employee_ids()
        ids = get_task_team_employee_ids(self.db, self.user)
        stmt = allowed.where(Employee.id.in_(ids), Employee.id != self.user.employee_id,
                             *active_task_assignee_filters())
        if self.role == "TEAM_LEAD":
            # Team Lead's live directory excludes higher-level system roles after loading task assignees.
            stmt = stmt.where(func.lower(func.replace(func.replace(func.trim(Employee.role), "_", " "), "-", " "))
                              .in_(("employee", "staff", "team member", "associate", "intern")))
        return stmt

    def department_headcount_ids(self):
        allowed, _ = self.employee_ids()
        names = self.assigned_departments()
        return allowed.where(func.lower(func.trim(Employee.department)).in_(names))

    def employee_ids(self, requested_scope="auto", *, own_only=False):
        stmt = select(Employee.id).where(Employee.organization_id == self.organization,
            func.upper(func.trim(Employee.role)).notin_(("SUPER_ADMIN", "SUPER ADMIN", "SUPERADMIN", "SUPER_ADMINISTRATOR")))
        policy = self.permissions.get("scope")
        if own_only or requested_scope == "self" or self.role == "EMPLOYEE" or policy in OWN_SCOPES:
            return stmt.where(Employee.id == self.user.employee_id), "your own records"
        department = func.lower(func.trim(Employee.department))
        if self.role in {"MANAGER", "TEAM_LEAD"} or policy in TEAM_SCOPES:
            direct = _direct_report_ids(self.db, self.user, self.tenant)
            departments = self.assigned_departments()
            stmt = stmt.where(Employee.id.in_(direct | {self.user.employee_id}) | department.in_(departments))
            label = "your authorized assigned departments and reporting relationships (including your own records)"
        elif requested_scope in {"department", "team"} or policy in DEPARTMENT_SCOPES:
            stmt = stmt.where(department == (self.me.department or "").strip().lower())
            label = "your department"
        else:
            label = "your organization"
        if policy in CUSTOM_SCOPES:
            custom = {str(value).strip().lower() for value in self.permissions.get("customDepartments", [])}
            names = [row.name.strip().lower() for row in self.db.scalars(self.department_query())
                     if row.id.strip().lower() in custom or row.name.strip().lower() in custom]
            stmt = stmt.where(department.in_(names))
            label = "your permitted departments"
        elif policy not in FULL_SCOPES | DEPARTMENT_SCOPES | TEAM_SCOPES | OWN_SCOPES:
            stmt = stmt.where(Employee.id == self.user.employee_id)
            label = "your own records"
        return stmt, label
