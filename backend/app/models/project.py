from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.models.enums import ProjectStatus, check_in

if TYPE_CHECKING:
    from app.models.story import StoryDraft
    from app.models.user import User


class Project(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "projects"
    __table_args__ = (
        CheckConstraint(check_in("status", ProjectStatus), name="status_valid"),
        CheckConstraint("duration_seconds BETWEEN 30 AND 90", name="duration_range"),
        CheckConstraint("progress BETWEEN 0 AND 100", name="progress_range"),
        Index("ix_projects_owner_created", "owner_id", "created_at"),
        Index("ix_projects_status", "status"),
    )

    owner_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    topic: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(String(100), nullable=False, default="family")
    target_audience: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    emotional_tone: Mapped[str] = mapped_column(String(100), nullable=False, default="heart-touching")
    moral_message: Mapped[str] = mapped_column(Text, nullable=False, default="")
    language: Mapped[str] = mapped_column(String(10), nullable=False, default="bn")
    duration_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=60)

    status: Mapped[str] = mapped_column(String(32), nullable=False, default=ProjectStatus.DRAFT.value)
    status_message: Mapped[str] = mapped_column(Text, nullable=False, default="")
    progress: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    workflow_thread_id: Mapped[str | None] = mapped_column(String(100), unique=True)
    current_story_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("story_drafts.id", ondelete="SET NULL", use_alter=True),
    )
    duplicated_from_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="SET NULL")
    )

    owner: Mapped[User] = relationship(lazy="joined")
    current_story: Mapped[StoryDraft | None] = relationship(
        foreign_keys=[current_story_id], post_update=True, lazy="select"
    )
