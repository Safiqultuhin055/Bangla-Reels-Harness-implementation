"""Request/response schemas for the REST API. Internal file paths and secrets never appear here."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, computed_field, field_validator

from app.services import bangla
from app.services.timing import MAX_DURATION, MIN_DURATION


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# --------------------------------------------------------------------------- auth / users
class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=200)


class UserOut(ORM):
    id: uuid.UUID
    email: str
    full_name: str
    role: str
    is_active: bool


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserOut


class UserCreate(BaseModel):
    email: EmailStr
    full_name: str = Field(default="", max_length=200)
    password: str = Field(min_length=10, max_length=72)
    role: Literal["admin", "editor", "viewer"] = "editor"


# --------------------------------------------------------------------------- projects
class ProjectCreate(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    topic: str = Field(min_length=5, max_length=2000)
    category: str = Field(default="পারিবারিক", max_length=100)
    target_audience: str = Field(default="", max_length=200)
    emotional_tone: str = Field(default="heart-touching", max_length=100)
    moral_message: str = Field(default="", max_length=1000)
    language: Literal["bn"] = "bn"
    duration_seconds: int = Field(default=60, ge=MIN_DURATION, le=MAX_DURATION)

    @field_validator("title", "topic", "category", "target_audience", "emotional_tone", "moral_message")
    @classmethod
    def _strip(cls, v: str) -> str:
        return v.strip()


class ProjectUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=2, max_length=200)
    topic: str | None = Field(default=None, min_length=5, max_length=2000)
    category: str | None = Field(default=None, max_length=100)
    target_audience: str | None = Field(default=None, max_length=200)
    emotional_tone: str | None = Field(default=None, max_length=100)
    moral_message: str | None = Field(default=None, max_length=1000)
    duration_seconds: int | None = Field(default=None, ge=MIN_DURATION, le=MAX_DURATION)


class ProjectSummary(ORM):
    id: uuid.UUID
    title: str
    topic: str
    category: str
    status: str
    status_message: str
    progress: int
    duration_seconds: int
    language: str
    created_at: datetime
    updated_at: datetime
    owner_email: str | None = None
    story_title: str | None = None
    duplicated_from_id: uuid.UUID | None = None


class ProjectList(BaseModel):
    items: list[ProjectSummary]
    total: int
    page: int
    page_size: int


class SceneOut(ORM):
    id: uuid.UUID
    scene_number: int
    start_time: float
    duration: float
    description: str
    visual_prompt: str
    character_description: str
    camera_direction: str
    lighting: str
    mood: str
    narration: str
    subtitle_text: str
    transition: str
    image_url: str | None = None
    image_provider: str | None = None
    voice_url: str | None = None
    voice_duration: float | None = None

    # Narration word budget, derived from narration + duration on every construction path so the scene editor
    # shows exactly the numbers Story QA uses (the UI never re-derives the formula).
    @computed_field  # type: ignore[prop-decorator]
    @property
    def word_count(self) -> int:
        return bangla.word_count(self.narration)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def word_hard_limit(self) -> int:
        """Above this Story QA fails the scene and the voice cannot fit its slot."""
        return bangla.narration_hard_limit(self.duration)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def word_budget_max(self) -> int:
        # Capped at the hard limit: for very short scenes (reels under ~34 s) the recommended range exceeds it.
        return min(bangla.recommended_word_range(self.duration)[1], self.word_hard_limit)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def word_budget_min(self) -> int:
        return min(bangla.recommended_word_range(self.duration)[0], self.word_budget_max)


class SocialCopyOut(BaseModel):
    """Facebook post copy of the story version (story_drafts.social_copy), see project_service.social_copy_out.

    `pending` is true while a generation job is queued or running (the previous copy, if any, is still shown).
    After a failed attempt `error` is set: an earlier copy is kept with it (`generated_at` still dates that copy);
    with no earlier copy only `error` and `generated_at` (the time of the failure) are set."""

    title: str | None = None
    caption: str | None = None
    hashtags: list[str] = []
    generated_at: datetime | None = None
    model: str | None = None
    error: str | None = None
    pending: bool = False


class StoryOut(ORM):
    id: uuid.UUID
    version: int
    source: str
    title: str
    category: str
    target_audience: str
    hook: str
    summary: str
    full_story: str
    emotional_climax: str
    ending: str
    moral_message: str
    visual_style: str
    revision_feedback: str | None
    qa_report: dict | None
    qa_passed: bool | None
    qa_stale: bool
    social_copy: SocialCopyOut | None = None
    created_at: datetime
    scenes: list[SceneOut] = []


class ApprovalOut(ORM):
    id: uuid.UUID
    story_draft_id: uuid.UUID | None
    story_version: int | None = None
    decision: str
    feedback: str
    decided_by_email: str | None = None
    created_at: datetime


class RenderOut(ORM):
    id: uuid.UUID
    quality: str
    status: str
    progress: int
    width: int | None
    height: int | None
    duration_seconds: float | None
    file_size_bytes: int | None
    video_codec: str | None
    audio_codec: str | None
    has_audio: bool | None
    has_subtitles: bool | None
    validation_passed: bool | None
    validation_report: dict | None
    placeholder_images: int | None = None
    error: str | None
    created_at: datetime
    finished_at: datetime | None
    video_url: str | None = None
    download_url: str | None = None
    srt_url: str | None = None


class MediaProgress(BaseModel):
    scenes_total: int
    images_ready: int
    voices_ready: int
    subtitles_ready: bool
    music_attached: bool
    music_name: str | None = None
    placeholder_images: int


class ProjectDetail(ProjectSummary):
    target_audience: str
    emotional_tone: str
    moral_message: str
    workflow_thread_id: str | None
    workflow_status: str | None = None
    workflow_node: str | None = None
    story: StoryOut | None = None
    approvals: list[ApprovalOut] = []
    renders: list[RenderOut] = []
    media: MediaProgress | None = None
    approved: bool = False
    available_actions: list[str] = []


class ProjectStatusOut(BaseModel):
    id: uuid.UUID
    status: str
    status_message: str
    progress: int
    workflow_status: str | None
    workflow_node: str | None
    media: MediaProgress | None
    latest_render: RenderOut | None
    available_actions: list[str]
    social_copy_pending: bool = False  # a Facebook post copy job is queued/running (project status is unaffected)
    updated_at: datetime


class JobAccepted(BaseModel):
    project_id: uuid.UUID
    status: str
    message: str


# --------------------------------------------------------------------------- edits / actions
class StoryUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=2, max_length=300)
    hook: str | None = Field(default=None, max_length=2000)
    summary: str | None = Field(default=None, max_length=4000)
    full_story: str | None = Field(default=None, max_length=12000)
    emotional_climax: str | None = Field(default=None, max_length=2000)
    ending: str | None = Field(default=None, max_length=2000)
    moral_message: str | None = Field(default=None, max_length=2000)
    visual_style: str | None = Field(default=None, max_length=600)


class SceneUpdate(BaseModel):
    description: str | None = Field(default=None, max_length=2000)
    visual_prompt: str | None = Field(default=None, max_length=3000)
    character_description: str | None = Field(default=None, max_length=2000)
    camera_direction: str | None = Field(default=None, max_length=300)
    lighting: str | None = Field(default=None, max_length=300)
    mood: str | None = Field(default=None, max_length=200)
    narration: str | None = Field(default=None, min_length=1, max_length=2000)
    subtitle_text: str | None = Field(default=None, max_length=80)
    transition: str | None = Field(default=None, max_length=200)


class DecisionRequest(BaseModel):
    feedback: str = Field(default="", max_length=4000)


class RevisionRequest(BaseModel):
    feedback: str = Field(min_length=3, max_length=4000)
    target: Literal["story", "scenes"] = "story"


class StoryboardRequest(BaseModel):
    feedback: str | None = Field(default=None, max_length=4000)


class MediaRequest(BaseModel):
    regenerate_images: bool = False
    regenerate_voice: bool = False
    render_after: bool = True
    quality: Literal["preview", "final"] | None = None


class RenderRequest(BaseModel):
    quality: Literal["preview", "final"] | None = None


# --------------------------------------------------------------------------- history / dashboard
class GenerationLogOut(ORM):
    id: uuid.UUID
    agent: str
    model: str
    status: str
    attempts: int
    prompt_tokens: int | None
    completion_tokens: int | None
    latency_ms: int | None
    error_message: str | None
    created_at: datetime


class AuditOut(ORM):
    id: uuid.UUID
    project_id: uuid.UUID | None
    action: str
    message: str
    actor_email: str | None = None
    created_at: datetime
    project_title: str | None = None
    duration_s: float | None = None  # wall-clock seconds of the pipeline step this entry records


class StepTiming(BaseModel):
    step: str
    label: str
    duration_s: float
    at: datetime
    details: dict[str, Any]  # the step's audit details; sub-timings (seconds) under "timings"


class ProjectTimings(BaseModel):
    steps: list[StepTiming]  # most recent timed run of each step, in pipeline order
    total_s: float


class ProjectHistory(BaseModel):
    generation_logs: list[GenerationLogOut]
    audit: list[AuditOut]
    approvals: list[ApprovalOut]
    story_versions: list[dict[str, Any]]


class DashboardSummary(BaseModel):
    total_projects: int
    draft_projects: int
    pending_approvals: int
    in_progress: int
    completed_reels: int
    failed_jobs: int
    recent_activity: list[AuditOut]
    system: dict[str, Any]


# --------------------------------------------------------------------------- settings
class SettingsOut(BaseModel):
    runtime: dict[str, Any]
    environment: dict[str, Any]
    ollama_api_key_configured: bool
    llm_providers: dict[str, dict[str, Any]] = {}
    tts_engines: list[dict[str, Any]]
    ffmpeg: dict[str, Any]
    storage: dict[str, Any]


class SettingsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    llm_provider: Literal["ollama", "gemini"] | None = None
    ollama_model: str | None = Field(default=None, max_length=200)
    gemini_model: str | None = Field(default=None, max_length=200)
    llm_temperature: float | None = None
    max_qa_auto_revisions: int | None = None
    tts_engine: Literal["mms", "espeak", "piper", "gemini"] | None = None
    tts_speed: float | None = None
    tts_voice: str | None = Field(default=None, max_length=500)
    image_provider: Literal["placeholder", "comfyui"] | None = None
    default_render_quality: Literal["preview", "final"] | None = None
    subtitle_font: str | None = Field(default=None, max_length=100)
    subtitle_font_size: int | None = None
    show_onscreen_text: bool | None = None
    transition_seconds: float | None = None
    music_volume: float | None = None
    duration_tolerance_seconds: float | None = None


class TTSPreviewRequest(BaseModel):
    text: str = Field(min_length=2, max_length=500)
    engine: Literal["mms", "espeak", "piper", "gemini"] | None = None
    speed: float | None = Field(default=None, ge=0.7, le=1.3)
