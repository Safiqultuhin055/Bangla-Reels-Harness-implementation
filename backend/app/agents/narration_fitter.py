"""Narration fitter - shortens ONLY the scenes whose narration cannot be spoken within the scene's time slot.

Small models (and sometimes large ones) ignore the per-scene word budget. Before this agent existed, that
caused a failed Story QA, then a full storyboard rewrite (about 9 minutes on a local CPU), and, if the
story was approved anyway, a video longer than its target. This agent is a targeted, cheap fix: one short
request that rewrites a few narration lines, checked deterministically by counting words.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.agents.scene_director import TimedScene
from app.agents.story_generator import StructuredLLM
from app.schemas.ai_outputs import NarrationFixOutput
from app.services.bangla import recommended_word_range, word_count
from app.services.llm.ollama_client import StructuredResult

SYSTEM = """You are an expert Bangla script editor for emotional short vertical videos.
Some narration lines are too long to be spoken naturally within their scene's time slot.
Rewrite ONLY the lines you are asked to shorten so that each has AT MOST the given number of words.

Rules:
- Keep the meaning, the emotion, the characters and the continuity with the neighbouring scenes.
- Natural spoken Bangla in Bengali script only. No English words, no new facts, no emojis.
- Count words carefully: words are separated by spaces. Fewer words is fine; more is not.
- Reply with ONLY one JSON object: {"scenes": [{"scene_number": <n>, "narration": "<shortened Bangla line>"}]}"""


@dataclass
class FitReport:
    fixed: dict[int, tuple[int, int]] = field(default_factory=dict)  # scene -> (words before, words after)
    still_too_long: list[int] = field(default_factory=list)
    results: list[StructuredResult] = field(default_factory=list)

    def summary(self) -> str:
        parts = [f"scene {n}: {a}→{b} words" for n, (a, b) in sorted(self.fixed.items())]
        text = "Narration shortened to fit scene timing (" + ", ".join(parts) + ")" if parts else ""
        if self.still_too_long:
            text += ("; " if text else "") + "still too long: scene " + ", ".join(map(str, self.still_too_long))
        return text


class NarrationFitterAgent:
    name = "narration_fitter"
    MAX_ROUNDS = 2

    def __init__(self, llm: StructuredLLM, temperature: float = 0.4):
        self.llm = llm
        self.temperature = temperature

    @staticmethod
    def word_limit(duration: float) -> int:
        """Upper end of the Scene Director's own budget (also safely below the Story QA hard limit)."""
        return recommended_word_range(duration)[1]

    @classmethod
    def overlong(cls, scenes: list[TimedScene]) -> dict[int, int]:
        """scene_number -> word limit, for every scene whose narration exceeds its limit."""
        return {ts.scene.scene_number: cls.word_limit(ts.duration) for ts in scenes
                if word_count(ts.scene.narration) > cls.word_limit(ts.duration)}

    @staticmethod
    def build_messages(story: dict, scenes: dict[int, TimedScene], targets: dict[int, int]) -> list[dict[str, str]]:
        lines = []
        for n, ts in sorted(scenes.items()):
            words = word_count(ts.scene.narration)
            task = (f"SHORTEN to at most {targets[n]} words (now {words})" if n in targets
                    else "keep as is (context only)")
            lines.append(f"Scene {n} ({ts.duration:g}s) - {task}:\n{ts.scene.narration}")
        user = (f"Story title: {story.get('title', '')}\nHook: {story.get('hook', '')}\n\n"
                + "\n\n".join(lines)
                + f"\n\nReturn JSON for scenes {', '.join(map(str, sorted(targets)))} only.")
        return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}]

    def run(self, story: dict, scenes: list[TimedScene]) -> tuple[list[TimedScene], FitReport]:
        by_number = {ts.scene.scene_number: ts for ts in scenes}
        before = {n: word_count(ts.scene.narration) for n, ts in by_number.items()}
        targets = self.overlong(scenes)
        report = FitReport()
        for _ in range(self.MAX_ROUNDS):
            if not targets:
                break
            result = self.llm.generate_structured(self.build_messages(story, by_number, targets), NarrationFixOutput,
                                                  temperature=self.temperature, max_tokens=2048, max_attempts=2)
            report.results.append(result)
            for fix in result.data.scenes:
                n = fix.scene_number
                if n in targets and 2 <= word_count(fix.narration) <= targets[n]:
                    old = by_number[n]
                    by_number[n] = TimedScene(scene=old.scene.model_copy(update={"narration": fix.narration}),
                                              start_time=old.start_time, duration=old.duration)
                    report.fixed[n] = (before[n], word_count(fix.narration))
            targets = {n: limit for n, limit in targets.items() if word_count(by_number[n].scene.narration) > limit}
        report.still_too_long = sorted(targets)
        return [by_number[n] for n in sorted(by_number)], report
