"""Import every model so Base.metadata is complete (Alembic autogenerate + create_all)."""

from app.models.activity import AIGenerationLog, Approval, AuditLog
from app.models.media import MediaAsset, VideoRender, VoiceAsset
from app.models.project import Project
from app.models.story import Scene, StoryDraft
from app.models.system import ApplicationSetting, WorkflowCheckpoint
from app.models.user import User

__all__ = [
    "AIGenerationLog",
    "ApplicationSetting",
    "Approval",
    "AuditLog",
    "MediaAsset",
    "Project",
    "Scene",
    "StoryDraft",
    "User",
    "VideoRender",
    "VoiceAsset",
    "WorkflowCheckpoint",
]
