"""Ensure excl_no_overlapping_active_suspension exists on core.employee_restrictions (AUD-P2-14).

DRAFT MIGRATION — DO NOT RUN AGAINST SHARED hrms_db WITHOUT DBA APPROVAL.

Revision ID: 20261231_02
Revises: 20261231_01
Create Date: 2026-12-31
"""

from __future__ import annotations

from alembic import op

revision = "20261231_02"
down_revision = "20261231_01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")
        op.execute(
            """
            DO $$
            BEGIN
                IF NOT EXISTS (
                    SELECT 1 FROM pg_constraint WHERE conname = 'excl_no_overlapping_active_suspension'
                ) THEN
                    ALTER TABLE core.employee_restrictions
                    ADD CONSTRAINT excl_no_overlapping_active_suspension
                    EXCLUDE USING gist (
                        employee_id WITH =,
                        daterange(start_date, end_date, '[]') WITH &&
                    )
                    WHERE (status = 'ACTIVE' AND type = 'SUSPENSION');
                END IF;
            END $$;
            """
        )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute(
            "ALTER TABLE core.employee_restrictions DROP CONSTRAINT IF EXISTS excl_no_overlapping_active_suspension"
        )
