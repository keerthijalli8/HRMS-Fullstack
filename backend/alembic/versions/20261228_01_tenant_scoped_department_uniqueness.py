"""Tenant-scoped unique constraints for core.departments (SEC-04).

DRAFT MIGRATION — DO NOT RUN AGAINST SHARED hrms_db WITHOUT DBA APPROVAL.
"""
from __future__ import annotations

from alembic import op

revision = "20261228_01"
down_revision = "20261223_02"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("ALTER TABLE core.departments DROP CONSTRAINT IF EXISTS departments_name_key;")
        op.execute("ALTER TABLE core.departments DROP CONSTRAINT IF EXISTS departments_code_key;")
        op.create_unique_constraint("uq_departments_tenant_name", "departments", ["tenant_id", "name"], schema="core")
        op.create_unique_constraint("uq_departments_tenant_code", "departments", ["tenant_id", "code"], schema="core")
    else:
        with op.batch_alter_table("departments") as batch_op:
            batch_op.create_unique_constraint("uq_departments_tenant_name", ["tenant_id", "name"])
            batch_op.create_unique_constraint("uq_departments_tenant_code", ["tenant_id", "code"])


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.drop_constraint("uq_departments_tenant_name", "departments", schema="core", type_="unique")
        op.drop_constraint("uq_departments_tenant_code", "departments", schema="core", type_="unique")
        op.create_unique_constraint("departments_name_key", "departments", ["name"], schema="core")
        op.create_unique_constraint("departments_code_key", "departments", ["code"], schema="core")
    else:
        with op.batch_alter_table("departments") as batch_op:
            batch_op.drop_constraint("uq_departments_tenant_name", type_="unique")
            batch_op.drop_constraint("uq_departments_tenant_code", type_="unique")
