"""Agent 1 - Story Generator."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Protocol

from app.agents import prompts
from app.schemas.ai_outputs import StoryOutput
from app.services.bangla import NARRATION_WPS_MAX
from app.services.llm.ollama_client import StructuredResult


class StructuredLLM(Protocol):
    def generate_structured(self, messages, schema, *, temperature=0.7, max_tokens=6000, max_attempts=3) -> StructuredResult: ...  # noqa: ANN001,E501


@dataclass
class StoryBrief:
    title: str
    topic: str
    category: str
    target_audience: str
    emotional_tone: str
    moral_message: str
    duration_seconds: int = 60
    avoid_titles: list[str] = field(default_factory=list)


class StoryGeneratorAgent:
    name = "story_generator"

    def __init__(self, llm: StructuredLLM, temperature: float = 0.8):
        self.llm = llm
        self.temperature = temperature

    def build_messages(
        self, brief: StoryBrief, *, feedback: str | None = None, previous: dict | None = None
    ) -> list[dict[str, str]]:
        min_words = int(brief.duration_seconds * 1.6)
        max_words = int(brief.duration_seconds * NARRATION_WPS_MAX * 0.85)
        system = prompts.STORY_SYSTEM.format(duration=brief.duration_seconds, min_words=min_words, max_words=max_words)
        avoid_block = ""
        if brief.avoid_titles:
            titles = "\n".join(f"- {t}" for t in brief.avoid_titles[:15])
            avoid_block = prompts.STORY_AVOID_BLOCK.format(titles=titles)
        revision_block = ""
        if feedback:
            revision_block = prompts.STORY_REVISION_BLOCK.format(
                previous=json.dumps(previous or {}, ensure_ascii=False, indent=1)[:6000],
                feedback=feedback.strip()[:3000],
            )
        user = prompts.STORY_USER.format(
            title=brief.title,
            topic=brief.topic,
            category=brief.category or "family",
            target_audience=brief.target_audience or "Bangla-speaking Facebook users",
            emotional_tone=brief.emotional_tone or "heart-touching",
            moral_message=brief.moral_message or "(choose a fitting, positive message)",
            duration=brief.duration_seconds,
            avoid_block=avoid_block,
            revision_block=revision_block,
        )
        return [{"role": "system", "content": system}, {"role": "user", "content": user}]

    def run(self, brief: StoryBrief, *, feedback: str | None = None, previous: dict | None = None) -> StructuredResult:
        messages = self.build_messages(brief, feedback=feedback, previous=previous)
        return self.llm.generate_structured(
            messages, StoryOutput, temperature=self.temperature, max_tokens=4096, max_attempts=3
        )
