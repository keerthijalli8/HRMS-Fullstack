"""Add nullable tenant_id columns and indexes for multi-tenant isolation.

Revision ID: 20261223_01
Revises: 20261221_01_leave_reviewed_at
Create Date: 2026-12-23
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20261223_01"
down_revision = "20261221_01_leave_reviewed_at"
branch_labels = None
depends_on = None


_TENANT_TABLES: list[tuple[str | None, str]] = [
    ("core", "departments"),
    ("core", "role_permissions"),
    ("workforce", "announcements"),
    ("workforce", "holidays"),
    ("workforce", "shifts"),
    ("workforce", "shift_swap_requests"),
    ("payroll", "benefit_configs"),
    ("payroll", "lop_records"),
    ("talent", "job_postings"),
    ("talent", "job_applicants"),
    ("talent", "offboarding_records"),
    ("talent", "onboarding_candidates"),
    ("talent", "performance_reviews"),
    ("it_assets", "it_assets"),
    ("it_assets", "it_software"),
    ("operations", "dashboard_state"),
    ("platform", "organization_integrations"),
    ("operations", "support_tickets"),
    ("operations", "workspace_projects"),
    ("operations", "workspace_meetings"),
    ("operations", "timesheet_entries"),
    ("operations", "tasks"),
    ("operations", "employee_documents"),
]


def upgrade() -> None:
    for schema, table in _TENANT_TABLES:
        op.add_column(table, sa.Column("tenant_id", sa.Text(), nullable=True), schema=schema)
        op.create_index(f"idx_{table}_tenant_id", table, ["tenant_id"], unique=False, schema=schema)


def downgrade() -> None:
    for schema, table in reversed(_TENANT_TABLES):
        op.drop_index(f"idx_{table}_tenant_id", table_name=table, schema=schema)
        op.drop_column(table, "tenant_id", schema=schema)
