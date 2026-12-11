"""LIVE integration test against the configured text-AI provider (LLM_PROVIDER: ollama or gemini).

Opt-in:  $env:RUN_LIVE_OLLAMA = "1"; .\\.venv\\Scripts\\python.exe -m pytest tests/integration -m live -s
Requires the provider's key and model in backend/.env (OLLAMA_* or GEMINI_*). Costs real API usage.
"""

from __future__ import annotations

import os

import pytest

from app.agents.scene_director import SceneDirectorAgent
from app.agents.story_generator import StoryBrief, StoryGeneratorAgent
from app.agents.story_qa import StoryQAAgent
from app.core.config import get_settings
from app.services.llm.ollama_client import build_client
from app.services.timing import build_timing

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(os.environ.get("RUN_LIVE_OLLAMA") != "1",
                       reason="set RUN_LIVE_OLLAMA=1 to call the live text-AI provider"),
]


@pytest.fixture(scope="module")
def llm():
    settings = get_settings()
    client = build_client() if settings.llm_configured() else None
    if client is None or not client.model:
        pytest.skip(f"LLM provider '{settings.llm_provider}' key / model not configured")
    print(f"provider={client.provider} model={client.model}")
    return client


def test_connection(llm):
    report = llm.test_connection()
    print(report)
    assert report["ok"] is True


def test_story_storyboard_and_qa_live(llm):
    brief = StoryBrief(title="মায়ের শেষ চিঠি", topic="A son working abroad finds an unsent letter from his late mother",
                       category="পারিবারিক", target_audience="Bangla-speaking adults", emotional_tone="heart-touching",
                       moral_message="Give your parents time, not only money")
    story = StoryGeneratorAgent(llm).run(brief)
    print("story attempts:", story.attempts, "tokens:", story.prompt_tokens, story.completion_tokens)
    print(story.data.title, "|", story.data.hook)
    timed, board = SceneDirectorAgent(llm).run(story.data.model_dump(), build_timing(60))
    assert len(timed) == 7
    print("storyboard attempts:", board.attempts)
    scenes = [t.as_dict() for t in timed]
    report, _, err = StoryQAAgent(llm).run(story.data.model_dump(), scenes, 60)
    print("QA:", report["passed"], report["overall_score"], report["summary"])
    assert err is None and report["llm_review_available"]
