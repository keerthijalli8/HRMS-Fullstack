"""Add nullable location column to core.departments (SEC-03).

DRAFT MIGRATION — DO NOT RUN AGAINST SHARED hrms_db WITHOUT DBA APPROVAL.
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20261228_02"
down_revision = "20261228_01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("ALTER TABLE core.departments ADD COLUMN IF NOT EXISTS location TEXT;")
    else:
        inspector = sa.inspect(bind)
        cols = {c["name"] for c in inspector.get_columns("departments")}
        if "location" not in cols:
            op.add_column("departments", sa.Column("location", sa.Text(), nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("ALTER TABLE core.departments DROP COLUMN IF EXISTS location;")
    else:
        inspector = sa.inspect(bind)
        cols = {c["name"] for c in inspector.get_columns("departments")}
        if "location" in cols:
            with op.batch_alter_table("departments") as batch_op:
                batch_op.drop_column("location")
