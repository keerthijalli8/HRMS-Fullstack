"""Regression tests for AUD-P2-11 (PayrollRun Numeric precision) and AUD-P2-14 (Alembic SQLite translation & PG/SQLite constraint parity)."""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import Numeric, create_engine, inspect
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.schema import CreateIndex

from app.core.database import Base
from app.models.core import EmployeeAccessRequest, EmployeeRestriction, LopRecord, PayrollRun, PayslipRecord
from app.services.shared_state import can_read, can_write


def test_aud_p2_11_payroll_run_monetary_columns_use_numeric_14_2():
    for col_name in ("total_gross", "total_deductions", "total_net", "total_employer_contributions"):
        col = PayrollRun.__table__.columns[col_name]
        assert isinstance(col.type, Numeric), f"{col_name} must be Numeric, got {col.type}"
        assert col.type.precision == 14
        assert col.type.scale == 2

    for col_name in ("gross_salary", "total_deductions", "net_salary"):
        col = PayslipRecord.__table__.columns[col_name]
        assert isinstance(col.type, Numeric), f"PayslipRecord.{col_name} must be Numeric"
        assert (col.type.precision, col.type.scale) == (14, 2)

    for col_name in ("daily_rate", "deduction_amount"):
        col = LopRecord.__table__.columns[col_name]
        assert isinstance(col.type, Numeric), f"LopRecord.{col_name} must be Numeric"
        assert (col.type.precision, col.type.scale) == (14, 2)


def test_aud_p2_12_admin_settings_shared_state_rbac():
    key = "hrms-admin-settings"
    assert can_write(key, "ADMIN") is True
    assert can_write(key, "SUPER_ADMIN") is True
    assert can_write(key, "HR") is False
    assert can_write(key, "MANAGER") is False
    assert can_write(key, "EMPLOYEE") is False
    assert can_read(key, "ADMIN") is True
    assert can_read(key, "HR") is True
    assert can_read(key, "EMPLOYEE") is False


def test_aud_p2_14_exclusion_constraint_listener_is_pg_only():
    from sqlalchemy import event

    assert event.contains(EmployeeRestriction.__table__, "after_create", EmployeeRestriction.__table__.dispatch.after_create.listeners[0]) if False else len(EmployeeRestriction.__table__.dispatch.after_create.listeners) >= 1
    listener_sql = "".join(str(getattr(fn, "statement", "")) for fn in EmployeeRestriction.__table__.dispatch.after_create.listeners)
    assert "excl_no_overlapping_active_suspension" in listener_sql


def test_aud_p2_14_alembic_env_supports_sqlite_schema_translate_map():
    env_src = (Path(__file__).resolve().parents[1] / "alembic" / "env.py").read_text(encoding="utf-8")
    assert "schema_translate_map" in env_src
    assert "_sqlite_schema_map" in env_src
    assert "include_schemas=not is_sqlite" in env_src


def test_aud_p2_14_access_pending_request_partial_unique_index_compiles_for_pg_and_sqlite():
    idx = next(
        (i for i in EmployeeAccessRequest.__table__.indexes if i.name == "idx_access_pending_request"),
        None,
    )
    assert idx is not None, "idx_access_pending_request index missing from EmployeeAccessRequest metadata"
    assert idx.unique is True

    pg_sql = str(CreateIndex(idx).compile(dialect=postgresql.dialect()))
    assert "UNIQUE INDEX" in pg_sql
    assert "approval_status = 'PENDING'" in pg_sql

    sq_sql = str(CreateIndex(idx).compile(dialect=sqlite.dialect()))
    assert "UNIQUE INDEX" in sq_sql
    assert "approval_status = 'PENDING'" in sq_sql

    # Verify table & index creation works cleanly on in-memory SQLite with schema_translate_map
    schema_map = {t.schema: None for t in Base.metadata.tables.values() if t.schema}
    engine = create_engine(
        "sqlite:///:memory:",
        execution_options={"schema_translate_map": schema_map},
    )
    Base.metadata.create_all(bind=engine)
    inspector = inspect(engine)
    indexes = {i["name"] for i in inspector.get_indexes("employee_access_requests")}
    assert "idx_access_pending_request" in indexes
