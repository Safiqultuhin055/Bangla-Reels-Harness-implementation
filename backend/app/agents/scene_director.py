"""Agent 2 - Scene Director: story -> exactly 7 timed scenes."""

from __future__ import annotations

from dataclasses import dataclass

from app.agents import prompts
from app.agents.story_generator import StructuredLLM
from app.schemas.ai_outputs import SceneOutput, StoryboardOutput
from app.services.bangla import recommended_word_range
from app.services.llm.ollama_client import StructuredResult
from app.services.timing import SceneSlot


@dataclass
class TimedScene:
    """A validated scene with authoritative timing (timing is never taken from the LLM)."""

    scene: SceneOutput
    start_time: float
    duration: float

    def as_dict(self) -> dict:
        return {**self.scene.model_dump(), "start_time": self.start_time, "duration": self.duration}


class SceneDirectorAgent:
    name = "scene_director"

    def __init__(self, llm: StructuredLLM, temperature: float = 0.7):
        self.llm = llm
        self.temperature = temperature

    @staticmethod
    def timing_table(slots: list[SceneSlot]) -> str:
        rows = []
        for slot in slots:
            lo, hi = recommended_word_range(slot.duration)
            role = "hook" if slot.scene_number == 1 else ("ending" if slot.scene_number == len(slots) else "story")
            rows.append(
                f"Scene {slot.scene_number}: {slot.start_time:g}s-{slot.end_time:g}s "
                f"({slot.duration:g}s, {role}) -> narration {lo}-{hi} words"
            )
        return "\n".join(rows)

    def build_messages(self, story: dict, slots: list[SceneSlot], feedback: str | None = None) -> list[dict[str, str]]:
        feedback_block = prompts.SCENE_FEEDBACK_BLOCK.format(feedback=feedback.strip()[:3000]) if feedback else ""
        user = prompts.SCENE_USER.format(
            title=story.get("title", ""),
            hook=story.get("hook", ""),
            full_story=story.get("full_story", ""),
            climax=story.get("emotional_climax", ""),
            ending=story.get("ending", ""),
            moral=story.get("moral_message", ""),
            visual_style=story.get("visual_style", ""),
            timing_table=self.timing_table(slots),
            feedback_block=feedback_block,
        )
        return [{"role": "system", "content": prompts.SCENE_SYSTEM}, {"role": "user", "content": user}]

    def run(self, story: dict, slots: list[SceneSlot],
            feedback: str | None = None) -> tuple[list[TimedScene], StructuredResult]:
        result = self.llm.generate_structured(
            self.build_messages(story, slots, feedback),
            StoryboardOutput,
            temperature=self.temperature,
            max_tokens=8192,
            max_attempts=3,
        )
        board: StoryboardOutput = result.data
        timed = [
            TimedScene(scene=scene, start_time=slot.start_time, duration=slot.duration)
            for scene, slot in zip(board.scenes, slots, strict=True)
        ]
        return timed, result
