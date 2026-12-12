"""Media metadata. Binary files live on disk under MEDIA_ROOT; only relative paths are stored."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.models.enums import AssetStatus, AssetType, RenderQuality, RenderStatus, check_in


class MediaAsset(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "media_assets"
    __table_args__ = (
        CheckConstraint(check_in("asset_type", AssetType), name="asset_type_valid"),
        CheckConstraint(check_in("status", AssetStatus), name="status_valid"),
        Index("ix_media_assets_project", "project_id"),
        # Only one active asset of a type per scene (e.g. one active image for scene 3).
        Index(
            "uq_media_assets_active_scene_type",
            "scene_id",
            "asset_type",
            unique=True,
            postgresql_where=text("is_active AND scene_id IS NOT NULL"),
        ),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    scene_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("scenes.id", ondelete="CASCADE"))
    asset_type: Mapped[str] = mapped_column(String(20), nullable=False)
    provider: Mapped[str] = mapped_column(String(50), nullable=False)  # placeholder | comfyui | upload | generated
    status: Mapped[str] = mapped_column(String(20), nullable=False, default=AssetStatus.PENDING.value)
    relative_path: Mapped[str | None] = mapped_column(String(500))
    mime_type: Mapped[str | None] = mapped_column(String(100))
    size_bytes: Mapped[int | None] = mapped_column(BigInteger)
    width: Mapped[int | None] = mapped_column(Integer)
    height: Mapped[int | None] = mapped_column(Integer)
    duration_seconds: Mapped[float | None] = mapped_column(Float)
    checksum_sha256: Mapped[str | None] = mapped_column(String(64))
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    error: Mapped[str | None] = mapped_column(Text)
    details: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)


class VoiceAsset(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "voice_assets"
    __table_args__ = (
        CheckConstraint(check_in("status", AssetStatus), name="status_valid"),
        Index("ix_voice_assets_project", "project_id"),
        Index(
            "uq_voice_assets_active_scene",
            "scene_id",
            unique=True,
            postgresql_where=text("is_active"),
        ),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    scene_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("scenes.id", ondelete="CASCADE"), nullable=False
    )
    engine: Mapped[str] = mapped_column(String(50), nullable=False)
    voice: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    speed: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default=AssetStatus.PENDING.value)
    relative_path: Mapped[str | None] = mapped_column(String(500))
    duration_seconds: Mapped[float | None] = mapped_column(Float)
    sample_rate: Mapped[int | None] = mapped_column(Integer)
    text_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    error: Mapped[str | None] = mapped_column(Text)


class VideoRender(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "video_renders"
    __table_args__ = (
        CheckConstraint(check_in("status", RenderStatus), name="status_valid"),
        CheckConstraint(check_in("quality", RenderQuality), name="quality_valid"),
        CheckConstraint("progress BETWEEN 0 AND 100", name="progress_range"),
        Index("ix_video_renders_project_created", "project_id", "created_at"),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    story_draft_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("story_drafts.id", ondelete="SET NULL")
    )
    quality: Mapped[str] = mapped_column(String(20), nullable=False, default=RenderQuality.FINAL.value)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default=RenderStatus.QUEUED.value)
    progress: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    relative_path: Mapped[str | None] = mapped_column(String(500))
    width: Mapped[int | None] = mapped_column(Integer)
    height: Mapped[int | None] = mapped_column(Integer)
    duration_seconds: Mapped[float | None] = mapped_column(Float)
    file_size_bytes: Mapped[int | None] = mapped_column(BigInteger)
    video_codec: Mapped[str | None] = mapped_column(String(50))
    audio_codec: Mapped[str | None] = mapped_column(String(50))
    has_audio: Mapped[bool | None] = mapped_column(Boolean)
    has_subtitles: Mapped[bool | None] = mapped_column(Boolean)
    validation_passed: Mapped[bool | None] = mapped_column(Boolean)
    validation_report: Mapped[dict | None] = mapped_column(JSONB)
    render_manifest: Mapped[dict | None] = mapped_column(JSONB)
    error: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
