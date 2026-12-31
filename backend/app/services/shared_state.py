"""Which browser-saved settings the company shares through /api/state, and who may read and change them.

Everything not listed here stays in the browser that wrote it. Copies of server data, sign-in
tokens and personal records must never be added: whatever is listed is sent to other people.
frontend/src/services/pgStateSync.js holds the same key names.
"""

from __future__ import annotations

HR_TEAM = {"ADMIN", "HR", "HR_ADMIN"}
IT_TEAM = {"ADMIN", "IT_ADMIN"}
PLATFORM_TEAM = {"SUPER_ADMIN"}
EVERYONE: set[str] = set()  # any signed-in member of the company

# key -> (who may read, who may change)
SHARED_KEYS: dict[str, tuple[set[str], set[str]]] = {
    "hrms-leave-policies": (EVERYONE, HR_TEAM),
    "hrms-hr-configuration": (EVERYONE, HR_TEAM),
    "hrms-attendance-settings": (EVERYONE, HR_TEAM),
    "hrms_work_mode_settings_v1": (EVERYONE, HR_TEAM),
    "hrms_company_config_v1": (HR_TEAM, HR_TEAM),
    "hrms-admin-settings": (HR_TEAM, {"SUPER_ADMIN", "ADMIN"}),
    "hrms_statutory_filed_v1": (HR_TEAM, HR_TEAM),
    "hrms_registered_users": (HR_TEAM, HR_TEAM),
    "nexora_candidates": (HR_TEAM, HR_TEAM),
    "nexora_jobs": (HR_TEAM, HR_TEAM),
    "nexora_offer_letters": (HR_TEAM, HR_TEAM),
    "nexora_offer_signatory": (HR_TEAM, HR_TEAM),
    "hrms-integration-metadata": (IT_TEAM, IT_TEAM),
    "hrms-integration-logs": (IT_TEAM, IT_TEAM),
    "hrms-integration-webhooks": (IT_TEAM, IT_TEAM),
    **{
        f"technomold_it_admin_v2_{name}": (IT_TEAM, IT_TEAM)
        for name in (
            "role_profiles", "custody_history", "access_matrix", "access_requests", "mfa_policies",
            "maintenance_schedules", "lost_stolen_assets", "ticket_feedback", "scheduled_reports",
        )
    },
    **{
        key: (PLATFORM_TEAM, PLATFORM_TEAM)
        for key in (
            "hrms.superadmin.billing.invoices.v1", "hrms.superadmin.billing.credits.v1",
            "hrms.superadmin.billing.history.v1", "hrms.superadmin.modules.v2",
            "hrms.superadmin.module.history.v2", "hrms.superadmin.plans.history.v1",
            "hrms.superadmin.activation.history.v1", "superAdminBillingActivity",
            "superAdminModuleActivity", "superAdminPlanActivity", "superAdminTenantActivationActivity",
        )
    },
}

# One copy per person, visible only to them.
PERSONAL_KEYS = {
    "hrms_employee_settings",
    "hrms_settings",
    "technomold_teamlead_settings",
    "hrms-admin-notification-state",
}


def _allowed(roles: set[str], role: str | None) -> bool:
    return roles is EVERYONE or (role or "").strip().upper() in roles


def _is_personal_key(key: str) -> bool:
    return key in PERSONAL_KEYS or key.startswith("hrms_emp_theme_")


def can_read(key: str, role: str | None) -> bool:
    return _is_personal_key(key) or (key in SHARED_KEYS and _allowed(SHARED_KEYS[key][0], role))


def can_write(key: str, role: str | None) -> bool:
    return _is_personal_key(key) or (key in SHARED_KEYS and _allowed(SHARED_KEYS[key][1], role))


def storage_key(tenant_id: str, key: str, employee_id: str) -> str:
    return f"{tenant_id}::u:{employee_id}::{key}" if _is_personal_key(key) else f"{tenant_id}::{key}"
