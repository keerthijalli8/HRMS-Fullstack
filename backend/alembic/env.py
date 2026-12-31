"""Alembic environment configuration using backend app settings and metadata."""

from __future__ import annotations

from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

from app.core.config import settings
from app.core.database import Base
import app.models.core  # noqa: F401

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

config.set_main_option("sqlalchemy.url", settings.sqlalchemy_database_url)
target_metadata = Base.metadata


def _sqlite_schema_map() -> dict[str, None]:
    return {t.schema: None for t in target_metadata.tables.values() if t.schema}


def run_migrations_offline() -> None:
    url = config.get_main_option("sqlalchemy.url") or ""
    kwargs = {}
    if url.startswith("sqlite"):
        kwargs["schema_translate_map"] = _sqlite_schema_map()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        include_schemas=not url.startswith("sqlite"),
        dialect_opts={"paramstyle": "named"},
        **kwargs,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        is_sqlite = connection.dialect.name == "sqlite"
        if is_sqlite:
            connection = connection.execution_options(
                schema_translate_map=_sqlite_schema_map()
            )
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            include_schemas=not is_sqlite,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
