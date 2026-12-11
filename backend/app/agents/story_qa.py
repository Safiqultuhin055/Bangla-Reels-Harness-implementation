"""Agent 3 - Story Quality Assurance.

Combines deterministic checks (scene count, timing, Bangla script, narration length, duplicates)
with an LLM editorial review (emotion, grammar, continuity, safety) into one structured report.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from difflib import SequenceMatcher

from app.agents import prompts
from app.agents.story_generator import StructuredLLM
from app.schemas.ai_outputs import QAReviewOutput
from app.services.bangla import (
    NARRATION_WPS_MIN,
    bengali_ratio,
    narration_hard_limit,
    narration_usable_seconds,
    normalize,
    word_count,
)
from app.services.llm.ollama_client import LLMError, StructuredResult
from app.services.timing import SCENE_COUNT, validate_timeline

logger = logging.getLogger(__name__)

SCORE_KEYS = ("emotional_quality", "story_consistency", "bangla_grammar", "scene_continuity", "narration_quality")
PASS_AVERAGE = 6.0
PASS_MIN_SCORE = 4
SCENE_LEVEL_CATEGORIES = {"timing", "narration_length", "duplicate", "subtitle", "scene_count", "bangla_script"}


def deterministic_checks(story: dict, scenes: list[dict], duration: int) -> tuple[list[dict], list[dict]]:
    checks: list[dict] = []
    issues: list[dict] = []

    def check(name: str, passed: bool, detail: str) -> None:
        checks.append({"name": name, "passed": passed, "detail": detail})

    # 1. scene count
    check("scene_count", len(scenes) == SCENE_COUNT, f"{len(scenes)} scenes (expected {SCENE_COUNT})")
    if len(scenes) != SCENE_COUNT:
        issues.append(
            _issue("critical", "scene_count", None, f"Storyboard has {len(scenes)} scenes, expected {SCENE_COUNT}")
        )

    # 2. timing
    ordered = sorted(scenes, key=lambda s: s.get("scene_number", 0))
    problems = validate_timeline([(s["start_time"], s["duration"]) for s in ordered], duration)
    check("timing", not problems, "; ".join(problems) or f"Contiguous timeline totalling {duration}s")
    for p in problems:
        issues.append(_issue("critical", "timing", None, p))

    # 3. Bangla script in viewer-facing text
    story_ratio = bengali_ratio(story.get("full_story", ""))
    bad_script = [s["scene_number"] for s in ordered if bengali_ratio(s.get("narration", "")) < 0.8]
    check(
        "bangla_script",
        story_ratio >= 0.75 and not bad_script,
        f"story {story_ratio:.0%} Bengali; scenes with non-Bangla narration: {bad_script or 'none'}",
    )
    for n in bad_script:
        issues.append(_issue("critical", "bangla_script", n, "Narration is not written in Bangla script"))

    # 4. narration length vs. scene duration
    pacing: list[str] = []
    for s in ordered:
        words = word_count(s.get("narration", ""))
        usable = narration_usable_seconds(s["duration"])
        hard_limit = narration_hard_limit(s["duration"])  # words > hard_limit  <=>  words / usable > WPS max
        if words > hard_limit:
            pacing.append(f"scene {s['scene_number']}: {words} words in {s['duration']:g}s (too long)")
            issues.append(
                _issue(
                    "major",
                    "narration_length",
                    s["scene_number"],
                    f"Narration has {words} words for {s['duration']:g}s; it will not fit naturally",
                    f"Shorten to at most {hard_limit} words",
                )
            )
        elif words / usable < NARRATION_WPS_MIN * 0.6:
            pacing.append(f"scene {s['scene_number']}: only {words} words (too sparse)")
            issues.append(
                _issue("minor", "narration_length", s["scene_number"], f"Narration is very short ({words} words)")
            )
    check("narration_length", not any("too long" in p for p in pacing),
          "; ".join(pacing) or "All scenes fit their time budget")

    # 5. duplicates between scenes
    dups: list[str] = []
    for i, a in enumerate(ordered):
        for b in ordered[i + 1 :]:
            for fld in ("narration", "visual_prompt"):
                ta, tb = normalize(a.get(fld, "")), normalize(b.get(fld, ""))
                if ta and tb and SequenceMatcher(None, ta, tb).ratio() > 0.85:
                    dups.append(f"{fld} of scenes {a['scene_number']} and {b['scene_number']}")
                    issues.append(
                        _issue("major", "duplicate", b["scene_number"],
                               f"{fld} nearly duplicates scene {a['scene_number']}")
                    )
    check("duplicates", not dups, ", ".join(dups) or "No duplicated scene content")

    # 6. on-screen text length
    long_subs = [s["scene_number"] for s in ordered if len(s.get("subtitle_text", "")) > 60]
    check("subtitle_length", not long_subs, f"Too long on-screen text in scenes {long_subs}" if long_subs else "OK")
    for n in long_subs:
        issues.append(_issue("minor", "subtitle", n, "On-screen text is long for a vertical video"))

    return checks, issues


def _issue(severity: str, category: str, scene_number: int | None, description: str, suggestion: str = "") -> dict:
    return {
        "severity": severity,
        "category": category,
        "scene_number": scene_number,
        "description": description,
        "suggestion": suggestion,
        "source": "rule",
    }


def _scenes_block(scenes: list[dict]) -> str:
    lines = []
    for s in sorted(scenes, key=lambda x: x["scene_number"]):
        lines.append(
            f"[Scene {s['scene_number']} | {s['start_time']:g}s +{s['duration']:g}s | "
            f"{word_count(s.get('narration', ''))} words]\n"
            f"Narration: {s.get('narration', '')}\n"
            f"On-screen text: {s.get('subtitle_text', '')}\n"
            f"Visual prompt: {s.get('visual_prompt', '')}\n"
            f"Characters: {s.get('character_description', '')}\n"
            f"Camera: {s.get('camera_direction', '')} | Mood: {s.get('mood', '')} | "
            f"Transition: {s.get('transition', '')}"
        )
    return "\n\n".join(lines)


class StoryQAAgent:
    name = "story_qa"

    def __init__(self, llm: StructuredLLM | None, temperature: float = 0.2):
        self.llm = llm
        self.temperature = temperature

    def build_messages(self, story: dict, scenes: list[dict], duration: int) -> list[dict[str, str]]:
        user = prompts.QA_USER.format(
            title=story.get("title", ""),
            hook=story.get("hook", ""),
            full_story=story.get("full_story", ""),
            ending=story.get("ending", ""),
            moral=story.get("moral_message", ""),
            duration=duration,
            scenes_block=_scenes_block(scenes),
        )
        return [{"role": "system", "content": prompts.QA_SYSTEM}, {"role": "user", "content": user}]

    def run(self, story: dict, scenes: list[dict], duration: int) -> tuple[dict, StructuredResult | None, str | None]:
        """Returns (report, llm_result_or_None, llm_error_message_or_None)."""
        checks, issues = deterministic_checks(story, scenes, duration)
        review: QAReviewOutput | None = None
        llm_result: StructuredResult | None = None
        llm_error: str | None = None
        if self.llm is not None:
            try:
                llm_result = self.llm.generate_structured(
                    self.build_messages(story, scenes, duration),
                    QAReviewOutput,
                    temperature=self.temperature,
                    max_tokens=3000,
                    max_attempts=2,
                )
                review = llm_result.data
            except LLMError as exc:
                llm_error = exc.message
                logger.warning("LLM QA review failed: %s", exc.message)
        else:
            llm_error = "LLM review not available"

        scores: dict[str, int] = {}
        is_safe = True
        summary = ""
        if review is not None:
            scores = {k: getattr(review, k) for k in SCORE_KEYS}
            is_safe = review.is_safe
            summary = review.summary
            for iss in review.issues:
                issues.append({**iss.model_dump(), "source": "llm"})
            if not review.is_safe:
                issues.append(_issue("critical", "safety", None, review.safety_notes or "Content flagged as unsafe"))
            checks.append(
                {
                    "name": "llm_review",
                    "passed": True,
                    "detail": f"Average score {sum(scores.values()) / len(scores):.1f}/10",
                }
            )
        else:
            checks.append({"name": "llm_review", "passed": False, "detail": llm_error or "unavailable"})

        overall = round(sum(scores.values()) / len(scores), 2) if scores else None
        has_critical = any(i["severity"] == "critical" for i in issues)
        # Rule-based findings are objective (timing, pacing, duplicates) -> "major" also blocks.
        has_major_rule = any(i["severity"] == "major" and i.get("source") == "rule" for i in issues)
        passed = (
            review is not None
            and is_safe
            and not has_critical
            and not has_major_rule
            and overall is not None
            and overall >= PASS_AVERAGE
            and min(scores.values()) >= PASS_MIN_SCORE
        )

        blocking = [i for i in issues if i["severity"] in ("critical", "major")]
        if passed or not blocking:
            revision_target = "none" if passed else "story"
        elif all(i.get("scene_number") or i["category"] in SCENE_LEVEL_CATEGORIES for i in blocking):
            revision_target = "scenes"
        else:
            revision_target = "story"

        report = {
            "passed": passed,
            "overall_score": overall,
            "scores": scores,
            "is_safe": is_safe,
            "checks": checks,
            "issues": issues,
            "revision_target": revision_target,
            "summary": summary or ("All checks passed." if passed else "Quality checks found problems."),
            "llm_review_available": review is not None,
            "llm_error": llm_error,
            "model": llm_result.model if llm_result else None,
            "generated_at": datetime.now(UTC).isoformat(),
        }
        return report, llm_result, llm_error


def feedback_from_report(report: dict) -> str:
    """Turn a failed QA report into revision instructions for the generator agents."""
    lines = []
    for i in report.get("issues", []):
        if i["severity"] not in ("critical", "major"):
            continue
        where = f"Scene {i['scene_number']}: " if i.get("scene_number") else ""
        tip = f" -> {i['suggestion']}" if i.get("suggestion") else ""
        lines.append(f"- [{i['severity']}] {where}{i['description']}{tip}")
    if not lines:
        lines.append(f"- Improve overall quality: {report.get('summary', '')}")
    return "Automatic QA found these problems:\n" + "\n".join(lines[:20])
