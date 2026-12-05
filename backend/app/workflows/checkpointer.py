"""Durable LangGraph checkpointing in PostgreSQL.

LangGraph's PostgresSaver tables are kept in a dedicated ``langgraph`` schema (via search_path) so
they never collide with - or get touched by - the application's Alembic migrations.
"""

from __future__ import annotations

import atexit
import logging
import threading

from langgraph.checkpoint.postgres import PostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from sqlalchemy.engine import make_url

from app.core.config import get_settings
from app.core.errors import ServiceUnavailableError

logger = logging.getLogger(__name__)

LANGGRAPH_SCHEMA = "langgraph"

_lock = threading.Lock()
_pool: ConnectionPool | None = None
_graph = None


def libpq_conninfo(sqlalchemy_url: str) -> str:
    return make_url(sqlalchemy_url).set(drivername="postgresql").render_as_string(hide_password=False)


def create_postgres_saver(sqlalchemy_url: str, max_size: int = 5) -> tuple[PostgresSaver, ConnectionPool]:
    pool = ConnectionPool(
        libpq_conninfo(sqlalchemy_url),
        min_size=1,
        max_size=max_size,
        kwargs={
            "autocommit": True,
            "prepare_threshold": 0,
            "row_factory": dict_row,
            "options": f"-c search_path={LANGGRAPH_SCHEMA}",
        },
        open=True,
    )
    with pool.connection() as conn:
        conn.execute(f"CREATE SCHEMA IF NOT EXISTS {LANGGRAPH_SCHEMA}")
    saver = PostgresSaver(pool)
    saver.setup()  # idempotent: creates/migrates LangGraph checkpoint tables
    return saver, pool


def get_graph():  # noqa: ANN201
    """Compiled workflow graph backed by PostgresSaver (lazy singleton)."""
    global _graph, _pool
    if _graph is not None:
        return _graph
    with _lock:
        if _graph is None:
            from app.workflows.reel_graph import build_graph

            settings = get_settings()
            if not settings.database_configured:
                raise ServiceUnavailableError("Database is not configured; workflows need PostgreSQL",
                                              code="database_not_configured")
            saver, _pool = create_postgres_saver(settings.database_url)
            atexit.register(close)  # close pool threads before interpreter shutdown (CLI/scripts)
            _graph = build_graph(saver)
            logger.info("LangGraph workflow ready (PostgresSaver, schema=%s)", LANGGRAPH_SCHEMA)
    return _graph


def set_graph(graph) -> None:  # noqa: ANN001 - tests inject a graph with another checkpointer
    global _graph
    _graph = graph


def close() -> None:
    global _graph, _pool
    with _lock:
        if _pool is not None:
            _pool.close()
        _pool = None
        _graph = None
