from __future__ import annotations

import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine, pool

import app.models  # noqa: F401  (registers all tables on Base.metadata)
from app.core.config import get_settings
from app.database.base import Base

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata

# LangGraph manages its own checkpoint tables (schema "langgraph"); never autogenerate them.
LANGGRAPH_SCHEMA = "langgraph"


def _database_url() -> str:
    x_args = context.get_x_argument(as_dictionary=True)
    url = x_args.get("url") or os.environ.get("ALEMBIC_DATABASE_URL") or get_settings().database_url
    if not url or "CHANGE_ME" in url:
        raise RuntimeError("DATABASE_URL is not configured (backend/.env). Run scripts/setup-database.ps1 first.")
    return url


def include_object(obj, name, type_, reflected, compare_to):  # noqa: ANN001
    if type_ == "table" and getattr(obj, "schema", None) == LANGGRAPH_SCHEMA:
        return False
    return True


def run_migrations_offline() -> None:
    context.configure(
        url=_database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        compare_type=True,
        include_object=include_object,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = create_engine(_database_url(), poolclass=pool.NullPool)
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
            include_object=include_object,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
