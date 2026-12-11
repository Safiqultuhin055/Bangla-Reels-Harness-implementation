"""Pydantic models that every LLM response must satisfy before it touches the database."""

from __future__ import annotations

import re
import unicodedata
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.services.bangla import bengali_ratio, normalize, split_sentences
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


SOCIAL_TITLE_MAX = 80
SOCIAL_CAPTION_MAX = 600
SOCIAL_CAPTION_LINES = (2, 5)
SOCIAL_HASHTAGS = (5, 12)
SOCIAL_HASHTAG_MAX = 40  # characters after the "#"


def clean_hashtag(raw: str) -> str:
    """'# মায়ের ভালোবাসা!' -> '#মায়েরভালোবাসা'. Keeps letters, combining marks (Bangla vowel signs), digits, '_'
    and ZWNJ/ZWJ; spaces and punctuation are dropped because they end a Facebook hashtag. '' if nothing is left."""
    body = "".join(ch for ch in unicodedata.normalize("NFC", raw or "")
                   if ch in "_‌‍" or unicodedata.category(ch)[0] in "LMN")
    return f"#{body}" if body else ""


class SocialCopyOutput(_Lenient):
    """Facebook post copy for an approved Reel.

    Content problems are rejected (and fed back to the model): a non-Bangla or too long title / caption, hashtags
    in the caption, fewer than 2 or more than 5 caption lines, fewer than 5 distinct hashtags, no Bangla or no
    English hashtag, a hashtag longer than 40 characters. Cosmetic hashtag problems are normalised instead: a
    missing '#' is added, spaces and punctuation inside a tag are removed, case-insensitive duplicates are dropped
    (the first spelling is kept) and tags beyond the 12th are cut off.
    """

    title: str
    caption: str
    hashtags: list[str]

    @field_validator("title")
    @classmethod
    def _title(cls, v: str) -> str:
        v = _require_bangla(v, "title")
        if "#" in v:
            raise ValueError("title must not contain hashtags")
        if len(v) > SOCIAL_TITLE_MAX:
            raise ValueError(f"title must be at most {SOCIAL_TITLE_MAX} characters, got {len(v)}")
        return v

    @field_validator("caption")
    @classmethod
    def _caption(cls, v: str) -> str:
        lines = [line for line in (normalize(x) for x in v.splitlines()) if line]
        if len(lines) == 1:  # one paragraph: one line per sentence
            lines = split_sentences(lines[0])
        text = "\n".join(lines)
        if "#" in text:
            raise ValueError("caption must not contain hashtags; put them only in the hashtags list")
        lo, hi = SOCIAL_CAPTION_LINES
        if not lo <= len(lines) <= hi:
            raise ValueError(f"caption must have {lo}-{hi} short lines separated by \\n, got {len(lines)}")
        _require_bangla(text, "caption", threshold=0.7)
        if len(text) > SOCIAL_CAPTION_MAX:
            raise ValueError(f"caption must be at most {SOCIAL_CAPTION_MAX} characters, got {len(text)}")
        return text

    @field_validator("hashtags", mode="before")
    @classmethod
    def _hashtag_list(cls, v: object) -> object:
        if isinstance(v, str):  # "#a #b #c" or "a, b, c" instead of a list
            v = [p for p in re.split(r"#|,|\n", v) if p.strip()]
        return v

    @field_validator("hashtags")
    @classmethod
    def _hashtags(cls, v: list[str]) -> list[str]:
        tags: list[str] = []
        seen: set[str] = set()
        for raw in v:
            tag = clean_hashtag(raw)
            if not tag or tag.casefold() in seen:
                continue
            if len(tag) - 1 > SOCIAL_HASHTAG_MAX:
                raise ValueError(f"hashtag {tag[:30]}... is too long; use one short word or joined phrase "
                                 f"(max {SOCIAL_HASHTAG_MAX} characters)")
            seen.add(tag.casefold())
            tags.append(tag)
        lo, hi = SOCIAL_HASHTAGS
        if len(tags) < lo:
            raise ValueError(f"give {lo}-{hi} distinct hashtags, got {len(tags)} after removing duplicates")
        tags = tags[:hi]
        if not any(bengali_ratio(t) >= 0.5 for t in tags):
            raise ValueError("include at least one Bangla hashtag in Bengali script, e.g. #মায়েরভালোবাসা")
        if not any(t[1:].isascii() and any(c.isalpha() for c in t) for t in tags):
            raise ValueError("include at least one English hashtag, e.g. #BanglaStory")
        return tags
