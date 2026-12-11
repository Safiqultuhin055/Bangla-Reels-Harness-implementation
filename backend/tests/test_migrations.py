"""Alembic migrations: full downgrade/upgrade cycle and model/schema parity."""

from __future__ import annotations

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import inspect

import app.models  # noqa: F401
from app.database.base import Base
from app.database.session import get_engine
from app.workflows import checkpointer
from tests.conftest import alembic_config


def include_object(obj, name, type_, reflected, compare_to):  # mirrors migrations/env.py
    return not (type_ == "table" and getattr(obj, "schema", None) == "langgraph")


def test_upgrade_downgrade_cycle():
    cfg = alembic_config()
    checkpointer.close()  # release LangGraph pool before its schema is dropped
    command.downgrade(cfg, "base")
    assert "projects" not in inspect(get_engine()).get_table_names()
    command.upgrade(cfg, "head")
    tables = set(inspect(get_engine()).get_table_names())
    expected = {"users", "projects", "story_drafts", "scenes", "ai_generation_logs", "approvals", "media_assets",
                "voice_assets", "video_renders", "workflow_checkpoints", "application_settings", "audit_logs"}
    assert expected <= tables
    assert "langgraph" in inspect(get_engine()).get_schema_names()


def test_models_match_migrations():
    with get_engine().connect() as conn:
        ctx = MigrationContext.configure(conn, opts={"include_object": include_object, "compare_type": True})
        diff = compare_metadata(ctx, Base.metadata)
    assert diff == [], diff


def test_circular_story_fk_exists():
    fks = inspect(get_engine()).get_foreign_keys("projects")
    assert any(fk["referred_table"] == "story_drafts" and fk["constrained_columns"] == ["current_story_id"]
               for fk in fks)
