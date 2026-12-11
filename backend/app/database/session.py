"""Engine / session management with connection pooling.

The engine is created lazily so the API can still start (and report a clear health status)
when DATABASE_URL has not been configured yet.
"""

from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.core.errors import ServiceUnavailableError

_lock = threading.Lock()
_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None


def configure_engine(url: str | None = None, **kwargs: Any) -> Engine:
    """(Re)create the global engine. Tests call this with TEST_DATABASE_URL."""
    global _engine, _session_factory
    settings = get_settings()
    url = url or settings.database_url
    if not url or "CHANGE_ME" in url:
        raise ServiceUnavailableError(
            "Database is not configured. Run scripts/setup-database.ps1 or set DATABASE_URL in backend/.env.",
            code="database_not_configured",
        )
    with _lock:
        if _engine is not None:
            _engine.dispose()
        _engine = create_engine(
            url,
            pool_pre_ping=True,
            pool_size=kwargs.pop("pool_size", settings.db_pool_size),
            max_overflow=kwargs.pop("max_overflow", settings.db_max_overflow),
            pool_recycle=1800,
            future=True,
            **kwargs,
        )
        _session_factory = sessionmaker(bind=_engine, autoflush=False, expire_on_commit=False)
    return _engine


def get_engine() -> Engine:
    if _engine is None:
        configure_engine()
    assert _engine is not None
    return _engine


def get_session_factory() -> sessionmaker[Session]:
    if _session_factory is None:
        configure_engine()
    assert _session_factory is not None
    return _session_factory


def get_db() -> Iterator[Session]:
    """FastAPI dependency. Commits are explicit inside services/routes."""
    session = get_session_factory()()
    try:
        yield session
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


@contextmanager
def session_scope() -> Iterator[Session]:
    """Transactional scope for background jobs / workflow nodes."""
    session = get_session_factory()()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def check_database() -> tuple[bool, str]:
    try:
        with get_engine().connect() as conn:
            version = conn.execute(text("SHOW server_version")).scalar_one()
        return True, f"PostgreSQL {version}"
    except ServiceUnavailableError as exc:
        return False, exc.message
    except Exception as exc:  # noqa: BLE001 - report, never raise from a health check
        return False, f"Connection failed: {type(exc).__name__}"


def dispose_engine() -> None:
    global _engine, _session_factory
    with _lock:
        if _engine is not None:
            _engine.dispose()
        _engine = None
        _session_factory = None
