"""Pydantic models that every LLM response must satisfy before it touches the database."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.services.bangla import bengali_ratio, normalize
from app.services.timing import SCENE_COUNT


def _require_bangla(value: str, field_name: str, threshold: float = 0.6) -> str:
    value = normalize(value)
    if not value:
        raise ValueError(f"{field_name} must not be empty")
    ratio = bengali_ratio(value)
    if ratio < threshold:
        raise ValueError(
            f"{field_name} must be written in Bangla (Bengali script); only {ratio:.0%} of letters are Bengali"
        )
    return value


class _Lenient(BaseModel):
    # Models sometimes add extra keys; ignore them instead of failing the whole generation.
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)


class StoryOutput(_Lenient):
    title: str = Field(min_length=2, max_length=300)
    category: str = Field(min_length=1, max_length=100)
    target_audience: str = Field(min_length=1, max_length=200)
    hook: str
    summary: str
    full_story: str
    emotional_climax: str
    ending: str
    moral_message: str
    visual_style: str = Field(
        default="cinematic, warm natural light, realistic South Asian characters, soft film grain",
        max_length=600,
        description="English art-direction note shared by every scene (keeps visuals consistent).",
    )

    @field_validator("title", "hook", "summary", "emotional_climax", "ending", "moral_message")
    @classmethod
    def _bangla_fields(cls, v: str, info) -> str:  # noqa: ANN001
        return _require_bangla(v, info.field_name)

    @field_validator("full_story")
    @classmethod
    def _story_body(cls, v: str) -> str:
        v = _require_bangla(v, "full_story", threshold=0.75)
        if len(v) < 200:
            raise ValueError("full_story is too short; write a complete story (at least ~120 Bangla words)")
        return v


class SceneOutput(_Lenient):
    scene_number: int = Field(ge=1, le=SCENE_COUNT)
    description: str = Field(min_length=5)
    visual_prompt: str = Field(min_length=15, description="English text-to-image prompt")
    character_description: str = Field(min_length=3)
    camera_direction: str = Field(min_length=3)
    lighting: str = Field(min_length=3)
    mood: str = Field(min_length=2, max_length=200)
    narration: str
    subtitle_text: str
    transition: str = Field(default="fade", max_length=200)

    @field_validator("narration")
    @classmethod
    def _narration(cls, v: str) -> str:
        return _require_bangla(v, "narration", threshold=0.8)

    @field_validator("subtitle_text")
    @classmethod
    def _subtitle(cls, v: str) -> str:
        v = _require_bangla(v, "subtitle_text", threshold=0.7)
        if len(v) > 80:
            raise ValueError("subtitle_text must be a short on-screen line (max 80 characters)")
        return v


class StoryboardOutput(_Lenient):
    scenes: list[SceneOutput]

    @model_validator(mode="after")
    def _exactly_seven(self) -> StoryboardOutput:
        if len(self.scenes) != SCENE_COUNT:
            raise ValueError(f"Exactly {SCENE_COUNT} scenes are required, got {len(self.scenes)}")
        numbers = sorted(s.scene_number for s in self.scenes)
        if numbers != list(range(1, SCENE_COUNT + 1)):
            raise ValueError(f"scene_number values must be 1..{SCENE_COUNT} without gaps or duplicates, got {numbers}")
        self.scenes.sort(key=lambda s: s.scene_number)
        return self


class NarrationFix(_Lenient):
    scene_number: int = Field(ge=1, le=SCENE_COUNT)
    narration: str

    @field_validator("narration")
    @classmethod
    def _narration(cls, v: str) -> str:
        return _require_bangla(v, "narration", threshold=0.8)


class NarrationFixOutput(_Lenient):
    """Narration fitter reply: shortened lines for the requested scenes (word limits are checked in code)."""

    scenes: list[NarrationFix] = Field(min_length=1)


class QAIssue(_Lenient):
    severity: Literal["critical", "major", "minor"]
    category: str = Field(max_length=60)
    scene_number: int | None = Field(default=None, ge=1, le=SCENE_COUNT)
    description: str
    suggestion: str = ""


class QAReviewOutput(_Lenient):
    """LLM part of the QA report (deterministic checks are added by the QA agent)."""

    emotional_quality: int = Field(ge=0, le=10)
    story_consistency: int = Field(ge=0, le=10)
    bangla_grammar: int = Field(ge=0, le=10)
    scene_continuity: int = Field(ge=0, le=10)
    narration_quality: int = Field(ge=0, le=10)
    is_safe: bool = Field(description="False if the content is hateful, sexual, violent-graphic, or otherwise unsafe")
    safety_notes: str = ""
    issues: list[QAIssue] = Field(default_factory=list)
    summary: str = ""
