"""Pure unit tests: timing, Bangla helpers, JSON extraction, AI output validation, QA rules, subtitles."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.agents.story_qa import StoryQAAgent, deterministic_checks, feedback_from_report
from app.schemas.ai_outputs import QAReviewOutput, StoryboardOutput, StoryOutput
from app.services.bangla import (
    NARRATION_WPS_MAX,
    bengali_ratio,
    narration_hard_limit,
    narration_usable_seconds,
    recommended_word_range,
    split_caption_chunks,
    split_sentences,
    word_count,
)
from app.services.llm.json_utils import JSONExtractionError, extract_json_object
from app.services.subtitles import SceneTimeline, build_cues, write_ass, write_srt
from app.services.timing import build_timing, validate_timeline
from tests.fakes import GOOD_QA, STORY, FakeLLM, storyboard


# --------------------------------------------------------------------------- timing
def test_default_timing_matches_spec():
    slots = build_timing(60)
    assert [(s.scene_number, s.start_time, s.duration) for s in slots] == [
        (1, 0, 5), (2, 5, 10), (3, 15, 10), (4, 25, 10), (5, 35, 10), (6, 45, 10), (7, 55, 5)]
    assert sum(s.duration for s in slots) == 60


@pytest.mark.parametrize("total", [30, 45, 75, 90])
def test_timing_scales_and_stays_contiguous(total):
    slots = build_timing(total)
    assert len(slots) == 7
    assert not validate_timeline([(s.start_time, s.duration) for s in slots], total)
    assert slots[1].duration == pytest.approx(2 * slots[0].duration, abs=0.01)


def test_timing_rejects_out_of_range():
    with pytest.raises(ValueError):
        build_timing(20)


def test_validate_timeline_detects_gaps():
    problems = validate_timeline([(0, 5), (6, 10)], 16)
    assert any("gap" in p for p in problems)


# --------------------------------------------------------------------------- bangla helpers
def test_bengali_ratio_and_words():
    assert bengali_ratio("আমার সোনার বাংলা") == 1.0
    assert bengali_ratio("Hello world") == 0.0
    assert word_count("আমি তোমাকে ভালোবাসি।") == 3


def test_sentence_and_caption_split():
    text = "মা প্রতিদিন ভোরে উঠে রান্না করতেন। কেউ জানত না তিনি নিজে কী খেতেন, কেমন থাকতেন, কী ভাবতেন।"
    assert len(split_sentences(text)) == 2
    chunks = split_caption_chunks(text, max_chars=30)
    assert all(len(c) <= 30 for c in chunks)
    assert "".join(chunks).replace(" ", "") == text.replace(" ", "")


@pytest.mark.parametrize(("duration", "budget", "hard"), [(5, (6, 11), 12), (10, (13, 23), 26)])
def test_narration_word_budget_and_hard_limit(duration, budget, hard):
    assert recommended_word_range(duration) == budget
    assert narration_hard_limit(duration) == hard


def test_hard_limit_matches_story_qa_rule():
    for duration in [x / 100 for x in range(100, 1500, 7)] + [3.1, 23.1, 45.6]:
        usable = narration_usable_seconds(duration)
        limit = narration_hard_limit(duration)
        assert limit / usable <= NARRATION_WPS_MAX < (limit + 1) / usable, duration
    scenes = _timed_scenes()
    scenes[0]["narration"] = " ".join(["মা"] * narration_hard_limit(scenes[0]["duration"]))
    _checks, issues = deterministic_checks(STORY, scenes, 60)
    assert not [i for i in issues if i["category"] == "narration_length" and i["severity"] == "major"]
    scenes[0]["narration"] += " মা"
    _checks, issues = deterministic_checks(STORY, scenes, 60)
    too_long = [i for i in issues if i["category"] == "narration_length" and i["severity"] == "major"]
    assert len(too_long) == 1 and too_long[0]["scene_number"] == 1
    assert too_long[0]["suggestion"] == "Shorten to at most 12 words"


# --------------------------------------------------------------------------- JSON extraction
@pytest.mark.parametrize("raw", [
    '{"a": 1}',
    '```json\n{"a": 1}\n```',
    '<think>reasoning {not json}</think>{"a": 1}',
    'Sure! Here it is: {"a": 1} hope that helps',
    '{"a": 1,}',
])
def test_extract_json_variants(raw):
    assert extract_json_object(raw) == {"a": 1}


@pytest.mark.parametrize("raw", ["", "no json here", "{broken"])
def test_extract_json_failures(raw):
    with pytest.raises(JSONExtractionError):
        extract_json_object(raw)


# --------------------------------------------------------------------------- AI output schemas
def test_story_output_accepts_bangla():
    assert StoryOutput.model_validate(STORY).title == STORY["title"]


def test_story_output_rejects_english():
    bad = {**STORY, "full_story": "This story is written in English and must be rejected by the validator. " * 5}
    with pytest.raises(ValidationError) as exc:
        StoryOutput.model_validate(bad)
    assert "Bangla" in str(exc.value)


def test_storyboard_requires_exactly_seven_scenes():
    board = storyboard()
    assert len(StoryboardOutput.model_validate(board).scenes) == 7
    six = {"scenes": board["scenes"][:6]}
    with pytest.raises(ValidationError, match="Exactly 7"):
        StoryboardOutput.model_validate(six)


def test_storyboard_rejects_duplicate_numbers_and_sorts():
    board = storyboard()
    board["scenes"][1]["scene_number"] = 1
    with pytest.raises(ValidationError, match="without gaps or duplicates"):
        StoryboardOutput.model_validate(board)
    shuffled = storyboard()
    shuffled["scenes"].reverse()
    assert [s.scene_number for s in StoryboardOutput.model_validate(shuffled).scenes] == list(range(1, 8))


def test_scene_subtitle_length_limit():
    board = storyboard()
    board["scenes"][0]["subtitle_text"] = "অনেক " * 30
    with pytest.raises(ValidationError, match="subtitle_text"):
        StoryboardOutput.model_validate(board)


# --------------------------------------------------------------------------- QA rules
def _timed_scenes():
    scenes = []
    for slot, sc in zip(build_timing(60), storyboard()["scenes"], strict=True):
        scenes.append({**sc, "start_time": slot.start_time, "duration": slot.duration})
    return scenes


def test_deterministic_checks_pass_for_good_storyboard():
    checks, issues = deterministic_checks(STORY, _timed_scenes(), 60)
    assert all(c["passed"] for c in checks), checks
    assert not [i for i in issues if i["severity"] in ("critical", "major")]


def test_deterministic_checks_flag_problems():
    scenes = _timed_scenes()
    scenes[0]["narration"] = "অনেক লম্বা বর্ণনা " * 12          # too long for 5 seconds
    scenes[3]["narration"] = scenes[2]["narration"]                # duplicate
    scenes[5]["duration"] = 8                                      # timing gap
    checks, issues = deterministic_checks(STORY, scenes, 60)
    failed = {c["name"] for c in checks if not c["passed"]}
    assert {"narration_length", "duplicates", "timing"} <= failed
    assert any(i["category"] == "timing" and i["severity"] == "critical" for i in issues)


def test_qa_agent_pass_and_fail_paths():
    report, result, err = StoryQAAgent(FakeLLM()).run(STORY, _timed_scenes(), 60)
    assert report["passed"] and report["overall_score"] >= 6 and err is None and result is not None

    report, _, _ = StoryQAAgent(FakeLLM(qa_fail_times=1)).run(STORY, _timed_scenes(), 60)
    assert not report["passed"]
    assert report["revision_target"] == "story"
    assert "hook" in feedback_from_report(report).lower()


def test_qa_unsafe_content_is_critical():
    class UnsafeLLM(FakeLLM):
        def generate_structured(self, messages, schema, **kw):
            res = super().generate_structured(messages, schema, **kw)
            if schema is QAReviewOutput:
                res.data = QAReviewOutput.model_validate(
                    {**GOOD_QA, "is_safe": False, "safety_notes": "graphic violence"}
                )
            return res

    report, _, _ = StoryQAAgent(UnsafeLLM()).run(STORY, _timed_scenes(), 60)
    assert not report["passed"]
    assert any(i["category"] == "safety" and i["severity"] == "critical" for i in report["issues"])


def test_qa_without_llm_never_passes():
    report, _, err = StoryQAAgent(None).run(STORY, _timed_scenes(), 60)
    assert not report["passed"] and err


def test_qa_scene_only_issues_target_scenes():
    scenes = _timed_scenes()
    scenes[1]["narration"] = "অনেক লম্বা বর্ণনা " * 15
    llm = FakeLLM()
    report, _, _ = StoryQAAgent(llm).run(STORY, scenes, 60)
    assert not report["passed"]
    assert report["revision_target"] == "scenes"


# --------------------------------------------------------------------------- subtitles
def test_cues_stay_inside_scene_and_srt_format(tmp_path):
    timeline = [
        SceneTimeline(1, 0.0, 5.0, "একটি না-পাঠানো চিঠি বদলে দিল রাহাতের জীবন।", "না-পাঠানো চিঠি", 0.25, 3.5),
        SceneTimeline(2, 5.0, 10.0, "রাহাত দশ বছর ধরে দুবাইয়ে কাজ করে। প্রতি মাসে টাকা পাঠায়।", "দূরত্ব", 5.25, 8.0),
    ]
    cues = build_cues(timeline)
    for c in cues:
        scene = timeline[0] if c.start < 5 else timeline[1]
        assert scene.start <= c.start < c.end <= scene.start + scene.duration
    assert {c.style for c in cues} == {"Caption", "OnScreen"}
    srt = write_srt(cues, tmp_path / "a.srt").read_text(encoding="utf-8")
    assert srt.startswith("1\n00:00:00,250 --> ")
    ass = write_ass(cues, tmp_path / "a.ass", font="Nirmala UI").read_text(encoding="utf-8")
    assert "PlayResX: 1080" in ass and "Style: Caption,Nirmala UI" in ass and "রাহাত" in ass


def test_default_subtitle_font_exists_on_each_platform():
    """Regression: the default was Nirmala UI everywhere, a font only Windows ships."""
    import sys

    from app.core.config import DEFAULT_SUBTITLE_FONT, Settings
    from app.services.runtime_settings import RuntimeSettings

    expected = "Nirmala UI" if sys.platform == "win32" else "Noto Sans Bengali"
    assert expected == DEFAULT_SUBTITLE_FONT
    assert Settings.model_fields["subtitle_font"].default == DEFAULT_SUBTITLE_FONT
    assert RuntimeSettings().subtitle_font == DEFAULT_SUBTITLE_FONT


def test_narration_fitter_applies_only_valid_fixes():
    import json as _json

    from app.agents.narration_fitter import NarrationFitterAgent
    from app.agents.scene_director import TimedScene
    from app.schemas.ai_outputs import SceneOutput
    from app.services.llm.ollama_client import LLMResult, StructuredResult
    from tests.fakes import LONG_NARRATION, storyboard

    board = storyboard(long_scenes=(1, 7))
    durations = [5, 10, 10, 10, 10, 10, 5]
    scenes = [TimedScene(SceneOutput.model_validate(s), sum(durations[:i]), durations[i])
              for i, s in enumerate(board["scenes"])]
    replies = [
        {"scenes": [{"scene_number": 1, "narration": "একটি চিঠি সব বদলে দিল।"},     # fits
                    {"scene_number": 7, "narration": LONG_NARRATION},               # still too long
                    {"scene_number": 3, "narration": "এটা বদলানো যাবে না।"}]},       # not a target: ignored
        {"scenes": [{"scene_number": 7, "narration": "মায়ের ভালোবাসা কখনো ফুরায় না।"}]},
    ]

    class Scripted:
        def __init__(self):
            self.prompts = []

        def generate_structured(self, messages, schema, **_):
            self.prompts.append(messages[1]["content"])
            payload = replies[len(self.prompts) - 1]
            raw = _json.dumps(payload, ensure_ascii=False)
            return StructuredResult(schema.model_validate(payload), 1, [LLMResult(raw, "m")], raw)

    llm = Scripted()
    agent = NarrationFitterAgent(llm)
    assert agent.overlong(scenes) == {1: 11, 7: 11}
    fixed, report = agent.run({"title": "t", "hook": "h"}, scenes)
    assert len(llm.prompts) == 2 and "SHORTEN" in llm.prompts[1] and "Scene 1 (5s) - keep as is" in llm.prompts[1]
    assert fixed[0].scene.narration == "একটি চিঠি সব বদলে দিল।"
    assert fixed[2].scene.narration == board["scenes"][2]["narration"]
    assert fixed[6].scene.narration == "মায়ের ভালোবাসা কখনো ফুরায় না।"
    assert report.fixed == {1: (21, 5), 7: (21, 5)} and report.still_too_long == []
    assert [ts.start_time for ts in fixed] == [ts.start_time for ts in scenes]
