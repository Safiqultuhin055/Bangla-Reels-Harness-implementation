from __future__ import annotations

import uuid

from sqlalchemy import Boolean, CheckConstraint, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class StoryDraft(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One version of the story for a project. Revisions create a new version."""

    __tablename__ = "story_drafts"
    __table_args__ = (
        UniqueConstraint("project_id", "version", name="uq_story_drafts_project_version"),
        CheckConstraint("source IN ('ai', 'manual')", name="source_valid"),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    source: Mapped[str] = mapped_column(String(10), nullable=False, default="ai")

    title: Mapped[str] = mapped_column(String(300), nullable=False)
    category: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    target_audience: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    hook: Mapped[str] = mapped_column(Text, nullable=False, default="")
    summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    full_story: Mapped[str] = mapped_column(Text, nullable=False, default="")
    emotional_climax: Mapped[str] = mapped_column(Text, nullable=False, default="")
    ending: Mapped[str] = mapped_column(Text, nullable=False, default="")
    moral_message: Mapped[str] = mapped_column(Text, nullable=False, default="")
    visual_style: Mapped[str] = mapped_column(Text, nullable=False, default="")

    revision_feedback: Mapped[str | None] = mapped_column(Text)
    qa_report: Mapped[dict | None] = mapped_column(JSONB)
    qa_passed: Mapped[bool | None] = mapped_column(Boolean)
    qa_stale: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Facebook post copy for this (approved) version: {title, caption, hashtags, generated_at, model} or
    # {error, generated_at}; "pending_since" is present while a generation job is queued or running.
    social_copy: Mapped[dict | None] = mapped_column(JSONB)
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )

    scenes: Mapped[list[Scene]] = relationship(
        back_populates="story_draft",
        order_by="Scene.scene_number",
        cascade="all, delete-orphan",
        lazy="selectin",
    )


class Scene(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "scenes"
    __table_args__ = (
        UniqueConstraint("story_draft_id", "scene_number", name="uq_scenes_draft_number"),
        CheckConstraint("scene_number >= 1", name="scene_number_positive"),
        CheckConstraint("duration > 0 AND start_time >= 0", name="timing_valid"),
        Index("ix_scenes_draft", "story_draft_id"),
    )

    story_draft_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("story_drafts.id", ondelete="CASCADE"), nullable=False
    )
    scene_number: Mapped[int] = mapped_column(Integer, nullable=False)
    start_time: Mapped[float] = mapped_column(Float, nullable=False)
    duration: Mapped[float] = mapped_column(Float, nullable=False)

    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    visual_prompt: Mapped[str] = mapped_column(Text, nullable=False, default="")
    character_description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    camera_direction: Mapped[str] = mapped_column(Text, nullable=False, default="")
    lighting: Mapped[str] = mapped_column(Text, nullable=False, default="")
    mood: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    narration: Mapped[str] = mapped_column(Text, nullable=False, default="")
    subtitle_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    transition: Mapped[str] = mapped_column(String(200), nullable=False, default="fade")

    story_draft: Mapped[StoryDraft] = relationship(back_populates="scenes")
