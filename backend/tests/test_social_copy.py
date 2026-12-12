"""Facebook post copy (title, caption, hashtags): output validation, agent prompt, API gate and side-work rules."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from app.agents.social_copy import SocialCopyAgent
from app.schemas.ai_outputs import SocialCopyOutput, clean_hashtag
from app.services.llm.ollama_client import LLMRateLimitError
from tests.conftest import auth
from tests.fakes import SOCIAL_COPY, STORY, FakeLLM, storyboard
from tests.test_api import BRIEF

API = "/api/v1"
CAPTION = SOCIAL_COPY["caption"]
TAGS = ["#মায়েরভালোবাসা", "#বাংলাগল্প", "#পরিবার", "#BanglaStory", "#reels"]


def _copy(**overrides: object) -> SocialCopyOutput:
    return SocialCopyOutput.model_validate({"title": SOCIAL_COPY["title"], "caption": CAPTION, "hashtags": TAGS,
                                            **overrides})


# --------------------------------------------------------------------------- schema
def test_hashtags_are_normalised_not_rejected():
    out = _copy(hashtags=["মায়ের ভালোবাসা", "#BanglaStory", "#banglastory", "# Reels!", "#পরিবার", "##মা",
                          "#family", "#BANGLASTORY", "!!"])
    # '#' added, spaces / punctuation removed, case-insensitive duplicates and empty tags dropped
    assert out.hashtags == ["#মায়েরভালোবাসা", "#BanglaStory", "#Reels", "#পরিবার", "#মা", "#family"]
    assert clean_hashtag("# দুঃখ-কষ্ট।") == "#দুঃখকষ্ট"  # Bangla vowel signs survive, '-' and '।' do not

    many = [f"#গল্প{i}" for i in range(14)] + ["#reels"]
    assert len(_copy(hashtags=[*many[:3], "#reels", *many[3:]]).hashtags) == 12  # extras beyond 12 are cut off
    assert _copy(hashtags="#মায়েরভালোবাসা #বাংলাগল্প #পরিবার #BanglaStory #reels").hashtags == TAGS  # one string


@pytest.mark.parametrize(("hashtags", "message"), [
    (["#মা", "#MA", "#ma", "#Ma", "#BanglaStory"], "distinct hashtags"),  # only 3 left after de-duplication
    (["#মা", "#বাবা", "#পরিবার", "#গল্প", "#ভালোবাসা"], "English hashtag"),
    (["#mother", "#love", "#family", "#story", "#reels"], "Bangla hashtag"),
    ([*TAGS[:4], "#" + "ক" * 41], "too long"),
])
def test_hashtag_content_problems_are_rejected(hashtags, message):
    with pytest.raises(ValidationError, match=message):
        _copy(hashtags=hashtags)


def test_caption_rules():
    assert _copy().caption.count("\n") == 2
    # one paragraph -> one line per sentence; blank lines are dropped
    assert _copy(caption="মা অপেক্ষা করছিলেন। ছেলে আর ফিরল না।").caption == "মা অপেক্ষা করছিলেন।\nছেলে আর ফিরল না।"
    assert _copy(caption="প্রথম লাইন।\n\n\nশেষ লাইন।").caption == "প্রথম লাইন।\nশেষ লাইন।"

    with pytest.raises(ValidationError, match="Bangla"):
        _copy(caption="A letter his mother never sent.\nShare it with someone you love.")
    with pytest.raises(ValidationError, match="must not contain hashtags"):
        _copy(caption="মায়ের চিঠি।\nশেয়ার করুন #মা")
    with pytest.raises(ValidationError, match="2-5 short lines"):
        _copy(caption="শুধু একটি লাইন")
    with pytest.raises(ValidationError, match="2-5 short lines"):
        _copy(caption="\n".join(["এক লাইন"] * 6))
    with pytest.raises(ValidationError, match="at most 600"):
        _copy(caption="\n".join(["মা " * 60] * 4))


def test_title_rules():
    with pytest.raises(ValidationError, match="Bangla"):
        _copy(title="Mother's last letter")
    with pytest.raises(ValidationError, match="at most 80"):
        _copy(title="মায়ের শেষ চিঠি " * 8)
    with pytest.raises(ValidationError, match="hashtags"):
        _copy(title="মায়ের শেষ চিঠি #মা")


# --------------------------------------------------------------------------- agent
def test_agent_sends_story_and_narration():
    llm = FakeLLM()
    scenes = [{**s, "start_time": 0.0, "duration": 5.0} for s in storyboard()["scenes"]]
    result = SocialCopyAgent(llm).run(STORY, scenes)
    assert result.data.title == SOCIAL_COPY["title"] and len(result.data.hashtags) == 6
    system, user = llm.calls[0][1]
    assert "hashtags" in system["content"] and "call to action" in system["content"]
    assert STORY["title"] in user["content"] and scenes[6]["narration"] in user["content"]


# --------------------------------------------------------------------------- API
def _create(client, user) -> str:
    return client.post(f"{API}/projects", json=BRIEF, headers=auth(user)).json()["id"]


def _detail(client, user, pid) -> dict:
    return client.get(f"{API}/projects/{pid}", headers=auth(user)).json()


def _approved_idle_project(client, editor) -> str:
    """Story approved and the project idle (media_ready), without running media production and a render."""
    from app.database.session import session_scope
    from app.models import Approval, Project

    pid = _create(client, editor)
    client.post(f"{API}/projects/{pid}/generate-story", headers=auth(editor))
    with session_scope() as db:
        project = db.get(Project, uuid.UUID(pid))
        db.add(Approval(project_id=project.id, story_draft_id=project.current_story_id, decision="approved",
                        feedback="", decided_by_id=editor.id))
        project.status = "media_ready"
    return pid


def test_social_copy_requires_an_approved_story(client, editor, viewer, fakes):
    llm, _ = fakes
    pid = _create(client, editor)
    r = client.post(f"{API}/projects/{pid}/social-copy", headers=auth(editor))
    assert r.status_code == 409 and r.json()["error"]["code"] == "invalid_state"

    client.post(f"{API}/projects/{pid}/generate-story", headers=auth(editor))
    d = _detail(client, editor, pid)
    assert d["status"] == "awaiting_approval" and "social_copy" not in d["available_actions"]
    r = client.post(f"{API}/projects/{pid}/social-copy", headers=auth(editor))
    assert r.status_code == 409 and "approved" in r.json()["error"]["message"]
    assert client.post(f"{API}/projects/{pid}/social-copy", headers=auth(viewer)).status_code == 403
    assert llm.count("SocialCopyOutput") == 0 and _detail(client, editor, pid)["story"]["social_copy"] is None


def test_social_copy_after_approval_is_stored_on_the_story(client, editor, fakes, preview_quality):
    llm, _ = fakes
    pid = _create(client, editor)
    client.post(f"{API}/projects/{pid}/generate-story", headers=auth(editor))
    client.post(f"{API}/projects/{pid}/approve", json={}, headers=auth(editor))
    d = _detail(client, editor, pid)
    assert d["status"] == "completed" and "social_copy" in d["available_actions"]
    assert d["story"]["social_copy"] is None

    r = client.post(f"{API}/projects/{pid}/social-copy", headers=auth(editor))
    assert r.status_code == 202, r.text
    assert r.json()["status"] == "completed"

    d = _detail(client, editor, pid)
    assert d["status"] == "completed"  # side work: the project status is untouched
    copy = d["story"]["social_copy"]
    assert copy["title"] == SOCIAL_COPY["title"] and copy["caption"] == SOCIAL_COPY["caption"]
    assert copy["hashtags"] == SOCIAL_COPY["hashtags"][:6]  # case-insensitive duplicate "#banglastory" dropped
    assert copy["model"] == "fake-model" and copy["generated_at"] and copy["error"] is None
    assert copy["pending"] is False and "social_copy" in d["available_actions"]
    status = client.get(f"{API}/projects/{pid}/status", headers=auth(editor)).json()
    assert status["social_copy_pending"] is False and "social_copy" in status["available_actions"]

    hist = client.get(f"{API}/projects/{pid}/history", headers=auth(editor)).json()
    log = next(g for g in hist["generation_logs"] if g["agent"] == "social_copy")
    assert log["status"] == "success" and log["model"] == "fake-model"
    assert any(a["action"] == "social_copy.generated" and a["duration_s"] is not None for a in hist["audit"])

    assert client.post(f"{API}/projects/{pid}/social-copy", headers=auth(editor)).status_code == 202  # regenerate
    assert llm.count("SocialCopyOutput") == 2

    # a reopened story is a new, unapproved version: its copy starts empty and needs a new approval
    assert client.post(f"{API}/projects/{pid}/reopen", headers=auth(editor)).status_code == 200
    d = _detail(client, editor, pid)
    assert d["story"]["social_copy"] is None and "social_copy" not in d["available_actions"]
    assert client.post(f"{API}/projects/{pid}/social-copy", headers=auth(editor)).status_code == 409


def test_social_copy_llm_failure_stores_error_and_keeps_project_status(client, editor, fakes):
    llm, _ = fakes
    pid = _approved_idle_project(client, editor)
    llm.fail_social_with = LLMRateLimitError("Rate limit reached; try again later")

    r = client.post(f"{API}/projects/{pid}/social-copy", headers=auth(editor))
    assert r.status_code == 202, r.text
    d = _detail(client, editor, pid)
    assert d["status"] == "media_ready"  # NOT failed: run_job/_mark_failed is not used for side work
    copy = d["story"]["social_copy"]
    assert "Rate limit" in copy["error"] and copy["title"] is None and copy["hashtags"] == []
    assert copy["pending"] is False and copy["generated_at"]
    assert "social_copy" in d["available_actions"]  # can be tried again
    hist = client.get(f"{API}/projects/{pid}/history", headers=auth(editor)).json()
    assert next(g for g in hist["generation_logs"] if g["agent"] == "social_copy")["status"] == "error"
    assert any(a["action"] == "social_copy.failed" for a in hist["audit"])
    assert not any(a["action"] == "job.failed" for a in hist["audit"])

    llm.fail_social_with = None
    assert client.post(f"{API}/projects/{pid}/social-copy", headers=auth(editor)).status_code == 202
    copy = _detail(client, editor, pid)["story"]["social_copy"]
    assert copy["error"] is None and copy["title"] == SOCIAL_COPY["title"]

    # A failed Regenerate keeps the earlier copy next to the error; the next success clears the error.
    good = copy
    llm.fail_social_with = LLMRateLimitError("Rate limit reached; try again later")
    assert client.post(f"{API}/projects/{pid}/social-copy", headers=auth(editor)).status_code == 202
    copy = _detail(client, editor, pid)["story"]["social_copy"]
    assert "Rate limit" in copy["error"] and copy["pending"] is False
    assert {k: copy[k] for k in ("title", "caption", "hashtags", "model", "generated_at")} == \
        {k: good[k] for k in ("title", "caption", "hashtags", "model", "generated_at")}
    llm.fail_social_with = None
    assert client.post(f"{API}/projects/{pid}/social-copy", headers=auth(editor)).status_code == 202
    copy = _detail(client, editor, pid)["story"]["social_copy"]
    assert copy["error"] is None and copy["title"] == SOCIAL_COPY["title"]


def test_social_copy_pending_marker(client, editor, fakes):
    from app.database.session import session_scope
    from app.models import Project, StoryDraft
    from app.workflows import runner

    pid = _approved_idle_project(client, editor)
    client.post(f"{API}/projects/{pid}/social-copy", headers=auth(editor))

    def set_pending(age: timedelta) -> None:
        with session_scope() as db:
            draft = db.get(StoryDraft, db.get(Project, uuid.UUID(pid)).current_story_id)
            draft.social_copy = {**draft.social_copy, "pending_since": (datetime.now(UTC) - age).isoformat()}

    set_pending(timedelta(seconds=5))  # a job is queued or running
    status = client.get(f"{API}/projects/{pid}/status", headers=auth(editor)).json()
    assert status["social_copy_pending"] is True and "social_copy" not in status["available_actions"]
    copy = _detail(client, editor, pid)["story"]["social_copy"]
    assert copy["pending"] is True and copy["title"] == SOCIAL_COPY["title"]  # previous copy stays visible
    r = client.post(f"{API}/projects/{pid}/social-copy", headers=auth(editor))
    assert r.status_code == 409 and "already" in r.json()["error"]["message"]

    runner.recover_interrupted_jobs()  # server restart: the marker is dropped, the earlier copy is kept
    copy = _detail(client, editor, pid)["story"]["social_copy"]
    assert copy["pending"] is False and copy["title"] == SOCIAL_COPY["title"]
    assert _detail(client, editor, pid)["status"] == "media_ready"

    set_pending(timedelta(hours=1))  # a lost job never blocks the button for good
    assert _detail(client, editor, pid)["story"]["social_copy"]["pending"] is False
    assert client.post(f"{API}/projects/{pid}/social-copy", headers=auth(editor)).status_code == 202
