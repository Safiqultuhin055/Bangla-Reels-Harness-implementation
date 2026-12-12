from __future__ import annotations

from enum import StrEnum


class UserRole(StrEnum):
    ADMIN = "admin"
    EDITOR = "editor"
    VIEWER = "viewer"


class ProjectStatus(StrEnum):
    DRAFT = "draft"
    GENERATING_STORY = "generating_story"
    AWAITING_APPROVAL = "awaiting_approval"
    REVISING = "revising"
    APPROVED = "approved"
    GENERATING_MEDIA = "generating_media"
    MEDIA_READY = "media_ready"
    RENDERING = "rendering"
    COMPLETED = "completed"
    REJECTED = "rejected"
    FAILED = "failed"


# States in which a background job is running (or, for APPROVED, about to resume) for the project.
RUNNING_STATUSES = frozenset(
    {
        ProjectStatus.APPROVED,
        ProjectStatus.GENERATING_STORY,
        ProjectStatus.REVISING,
        ProjectStatus.GENERATING_MEDIA,
        ProjectStatus.RENDERING,
    }
)


class ApprovalDecision(StrEnum):
    APPROVED = "approved"
    REJECTED = "rejected"
    REVISION_REQUESTED = "revision_requested"


class AssetType(StrEnum):
    IMAGE = "image"
    MUSIC = "music"
    SUBTITLE_SRT = "subtitle_srt"
    SUBTITLE_ASS = "subtitle_ass"


class AssetStatus(StrEnum):
    PENDING = "pending"
    READY = "ready"
    FAILED = "failed"


class RenderStatus(StrEnum):
    QUEUED = "queued"
    RENDERING = "rendering"
    VALIDATING = "validating"
    COMPLETED = "completed"
    FAILED = "failed"


class RenderQuality(StrEnum):
    PREVIEW = "preview"
    FINAL = "final"


class WorkflowStatus(StrEnum):
    RUNNING = "running"
    AWAITING_APPROVAL = "awaiting_approval"
    COMPLETED = "completed"
    FAILED = "failed"
    INTERRUPTED = "interrupted"  # server restarted while running
    CANCELLED = "cancelled"


def check_in(column: str, enum_cls: type[StrEnum]) -> str:
    values = ", ".join(f"'{v.value}'" for v in enum_cls)
    return f"{column} IN ({values})"
