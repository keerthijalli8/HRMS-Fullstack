"""Replace global unique constraint on it_assets.asset_tag with tenant-scoped uniqueness (AUD-P0-03).

DRAFT MIGRATION — DO NOT RUN AGAINST SHARED hrms_db WITHOUT DBA APPROVAL.

Revision ID: 20261231_01
Revises: 20261228_02
Create Date: 2026-12-31
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20261231_01"
down_revision = "20261228_02"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        # Drop default single-column unique constraint if present, then add tenant-scoped constraint.
        op.execute(
            """
            DO $$
            DECLARE
                con_name text;
            BEGIN
                SELECT c.conname INTO con_name
                FROM pg_constraint c
                JOIN pg_class t ON c.conrelid = t.oid
                JOIN pg_namespace n ON t.relnamespace = n.oid
                WHERE n.nspname = 'it_assets'
                  AND t.relname = 'it_assets'
                  AND c.contype = 'u'
                  AND pg_get_constraintdef(c.oid) = 'UNIQUE (asset_tag)';
                IF con_name IS NOT NULL THEN
                    EXECUTE format('ALTER TABLE it_assets.it_assets DROP CONSTRAINT %I', con_name);
                END IF;
            END $$;
            """
        )
        op.create_unique_constraint(
            "uq_it_assets_tenant_tag",
            "it_assets",
            ["tenant_id", "asset_tag"],
            schema="it_assets",
        )
    else:
        inspector = sa.inspect(bind)
        if "it_assets" in inspector.get_table_names():
            uniques = {u["name"] for u in inspector.get_unique_constraints("it_assets")}
            if "uq_it_assets_tenant_tag" not in uniques:
                with op.batch_alter_table("it_assets") as batch_op:
                    batch_op.create_unique_constraint(
                        "uq_it_assets_tenant_tag",
                        ["tenant_id", "asset_tag"],
                    )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.drop_constraint(
            "uq_it_assets_tenant_tag",
            "it_assets",
            schema="it_assets",
            type_="unique",
        )
        op.create_unique_constraint(
            "it_assets_asset_tag_key",
            "it_assets",
            ["asset_tag"],
            schema="it_assets",
        )
    else:
        inspector = sa.inspect(bind)
        if "it_assets" in inspector.get_table_names():
            uniques = {u["name"] for u in inspector.get_unique_constraints("it_assets")}
            if "uq_it_assets_tenant_tag" in uniques:
                with op.batch_alter_table("it_assets") as batch_op:
                    batch_op.drop_constraint("uq_it_assets_tenant_tag", type_="unique")
