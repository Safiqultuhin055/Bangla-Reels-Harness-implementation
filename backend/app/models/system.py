"""Workflow run index + application settings."""

from __future__ import annotations

import uuid

from sqlalchemy import CheckConstraint, ForeignKey, Index, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.models.enums import WorkflowStatus, check_in


class WorkflowCheckpoint(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Application-level index of LangGraph threads.

    The full graph state is persisted by LangGraph's PostgresSaver in the ``langgraph`` schema
    (tables checkpoints / checkpoint_blobs / checkpoint_writes / checkpoint_migrations).
    This table records which thread belongs to which project and where it currently is, so the
    UI and the startup-recovery routine can reason about workflows without unpickling state.
    """

    __tablename__ = "workflow_checkpoints"
    __table_args__ = (
        CheckConstraint(check_in("status", WorkflowStatus), name="status_valid"),
        Index("ix_workflow_checkpoints_project", "project_id"),
        Index("ix_workflow_checkpoints_status", "status"),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    thread_id: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default=WorkflowStatus.RUNNING.value)
    current_node: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    last_error: Mapped[str | None] = mapped_column(Text)
    details: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)


class ApplicationSetting(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Non-secret runtime overrides (key -> JSON value). Secrets are never stored here."""

    __tablename__ = "application_settings"

    key: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    value: Mapped[dict | list | str | int | float | bool | None] = mapped_column(JSONB)
    updated_by_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
