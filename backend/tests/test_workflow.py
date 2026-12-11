"""End-to-end workflow through the REST API with fake LLM/TTS and real LangGraph + PostgreSQL + FFmpeg.

FastAPI's TestClient executes background tasks synchronously after each response, so each POST
below returns only after its background job has finished.
"""

from __future__ import annotations

import uuid

import pytest

from app.services.llm.ollama_client import LLMRateLimitError
from tests.conftest import auth
from tests.test_api import BRIEF

API = "/api/v1"


def _create(client, user) -> str:
    return client.post(f"{API}/projects", json=BRIEF, headers=auth(user)).json()["id"]


def _detail(client, user, pid) -> dict:
    return client.get(f"{API}/projects/{pid}", headers=auth(user)).json()


def test_story_generation_pauses_for_human_approval(client, editor, fakes):
    llm, tts = fakes
    pid = _create(client, editor)
    r = client.post(f"{API}/projects/{pid}/generate-story", headers=auth(editor))
    assert r.status_code == 202, r.text

    d = _detail(client, editor, pid)
    assert d["status"] == "awaiting_approval", d["status_message"]
    assert d["workflow_status"] == "awaiting_approval" and d["workflow_node"] == "human_approval"
    story = d["story"]
    assert story["version"] == 1 and story["title"] == "মায়ের শেষ চিঠি"
    assert len(story["scenes"]) == 7
    assert [s["duration"] for s in story["scenes"]] == [5, 10, 10, 10, 10, 10, 5]
    assert story["qa_passed"] is True and story["qa_report"]["overall_score"] >= 6
    assert set(d["available_actions"]) >= {"approve", "reject", "request_revision", "edit_story"}
    # No media work before approval
    assert tts.calls == 0 and d["media"]["images_ready"] == 0
    assert llm.count("StoryOutput") == 1 and llm.count("StoryboardOutput") == 1 and llm.count("QAReviewOutput") == 1
    assert client.post(f"{API}/projects/{pid}/generate-media", json={}, headers=auth(editor)).status_code == 409


def test_full_pipeline_revision_then_approval_to_validated_video(client, editor, fakes, preview_quality):
    llm, tts = fakes
    pid = _create(client, editor)
    client.post(f"{API}/projects/{pid}/generate-story", headers=auth(editor))

    # human edits a scene while paused
    scene = _detail(client, editor, pid)["story"]["scenes"][0]
    r = client.patch(f"{API}/projects/{pid}/scenes/{scene['id']}", json={"subtitle_text": "একটি পুরনো চিঠি"},
                     headers=auth(editor))
    assert r.status_code == 200 and r.json()["subtitle_text"] == "একটি পুরনো চিঠি"
    bad = client.patch(f"{API}/projects/{pid}/scenes/{scene['id']}", json={"narration": "English only text"},
                       headers=auth(editor))
    assert bad.status_code == 422
    assert _detail(client, editor, pid)["story"]["qa_stale"] is True

    # request a revision -> new story version, paused again
    r = client.post(f"{API}/projects/{pid}/request-revision",
                    json={"feedback": "হুকটা আরও শক্তিশালী করো", "target": "story"}, headers=auth(editor))
    assert r.status_code == 202, r.text
    d = _detail(client, editor, pid)
    assert d["status"] == "awaiting_approval" and d["story"]["version"] == 2
    assert d["story"]["revision_feedback"] == "হুকটা আরও শক্তিশালী করো"
    assert "হুকটা আরও শক্তিশালী করো" in llm.calls[3][1][1]["content"]  # feedback reached the story agent
    assert tts.calls == 0

    # approve -> media -> render -> video QA
    r = client.post(f"{API}/projects/{pid}/approve", json={"feedback": "চমৎকার"}, headers=auth(editor))
    assert r.status_code == 202, r.text
    d = _detail(client, editor, pid)
    assert d["status"] == "completed", d["status_message"]
    assert d["workflow_status"] == "completed"
    assert d["media"]["images_ready"] == 7 and d["media"]["voices_ready"] == 7 and d["media"]["subtitles_ready"]
    assert d["media"]["placeholder_images"] == 7
    assert tts.calls == 7
    render = d["renders"][0]
    assert render["status"] == "completed" and render["validation_passed"] is True
    assert (render["width"], render["height"]) == (540, 960)
    assert render["video_codec"] == "h264" and render["audio_codec"] == "aac" and render["has_subtitles"]
    assert abs(render["duration_seconds"] - 60) <= 2
    assert render["placeholder_images"] == 7
    checks = {c["name"]: c["passed"] for c in render["validation_report"]["checks"]}
    assert all(checks.values()), checks
    assert [a["decision"] for a in d["approvals"]] == ["approved", "revision_requested"]
    assert "download" in d["available_actions"]

    # media URLs work with their scoped token, and only for that resource
    video = client.get(render["video_url"])
    assert video.status_code == 200 and video.headers["content-type"] == "video/mp4"
    forged = render["video_url"].replace(render["id"], d["story"]["scenes"][0]["id"])
    assert client.get(forged).status_code in (403, 404)
    img = client.get(d["story"]["scenes"][0]["image_url"])
    assert img.status_code == 200 and img.headers["content-type"] == "image/png"
    assert client.get(render["srt_url"]).status_code == 200

    dl = client.get(f"{API}/projects/{pid}/download", headers=auth(editor))
    assert dl.status_code == 200 and dl.content[4:8] == b"ftyp"

    # re-render reuses cached media (no new TTS calls)
    r = client.post(f"{API}/projects/{pid}/render", json={"quality": "preview"}, headers=auth(editor))
    assert r.status_code == 202
    assert _detail(client, editor, pid)["status"] == "completed" and tts.calls == 7

    hist = client.get(f"{API}/projects/{pid}/history", headers=auth(editor)).json()
    assert len(hist["story_versions"]) == 2
    assert {log["agent"] for log in hist["generation_logs"]} >= {"story_generator", "scene_director", "story_qa"}

    # every pipeline step stored its wall-clock duration (and sub-timings) in its audit details
    from sqlalchemy import select

    from app.database.session import session_scope
    from app.models import AuditLog

    with session_scope() as db:
        rows = db.execute(select(AuditLog.action, AuditLog.details).where(AuditLog.project_id == uuid.UUID(pid))
                          .order_by(AuditLog.created_at.desc())).all()
    latest: dict[str, dict] = {}
    for action, details in rows:
        latest.setdefault(action, details)
    for action in ("story.generated", "storyboard.generated", "qa.completed", "media.generated",
                   "render.completed", "video.validated"):
        assert isinstance(latest[action]["duration_s"], float) and latest[action]["duration_s"] >= 0, action
    media_t = latest["media.generated"]["timings"]
    assert [t["scene"] for t in media_t["scenes"]] == list(range(1, 8))
    assert all(t["image_s"] is not None and t["voice_s"] is not None for t in media_t["scenes"])
    render_t = latest["render.completed"]["timings"]
    assert {"narration_s", "clips_s", "compose_s"} <= set(render_t) and len(render_t["scenes"]) == 7
    assert latest["render.completed"]["quality"] == "preview"

    timings = client.get(f"{API}/projects/{pid}/timings", headers=auth(editor)).json()
    assert [s["step"] for s in timings["steps"]] == ["story", "scenes", "story_qa", "media", "render", "video_qa"]
    assert timings["total_s"] > 0


def test_reject_ends_workflow(client, editor, fakes):
    pid = _create(client, editor)
    client.post(f"{API}/projects/{pid}/generate-story", headers=auth(editor))
    r = client.post(f"{API}/projects/{pid}/reject", json={"feedback": "Not suitable"}, headers=auth(editor))
    assert r.status_code == 202
    d = _detail(client, editor, pid)
    assert d["status"] == "rejected" and d["workflow_status"] == "completed"
    assert d["available_actions"] == ["generate_story", "edit_project"]
    assert fakes[1].calls == 0


def test_qa_failure_triggers_one_automatic_revision(client, editor, fake_tts):
    from app.services import deps as deps_module
    from app.services.images import PlaceholderImageProvider
    from tests.fakes import FakeLLM

    llm = FakeLLM(qa_fail_times=1)
    deps_module.set_dependencies(deps_module.Dependencies(lambda rt: llm, lambda rt: fake_tts,
                                                          lambda rt: PlaceholderImageProvider()))
    pid = _create(client, editor)
    client.post(f"{API}/projects/{pid}/generate-story", headers=auth(editor))
    d = _detail(client, editor, pid)
    assert d["status"] == "awaiting_approval"
    assert d["story"]["version"] == 2 and d["story"]["qa_passed"] is True
    assert "Automatic QA" in d["story"]["revision_feedback"]
    assert llm.count("StoryOutput") == 2 and llm.count("QAReviewOutput") == 2


def test_storyboard_only_revision(client, editor, fakes):
    llm, _ = fakes
    pid = _create(client, editor)
    client.post(f"{API}/projects/{pid}/generate-story", headers=auth(editor))
    client.post(f"{API}/projects/{pid}/request-revision", json={"feedback": "দৃশ্য ৩ আরও আবেগময় করো", "target": "scenes"},
                headers=auth(editor))
    d = _detail(client, editor, pid)
    assert d["status"] == "awaiting_approval" and d["story"]["version"] == 2
    assert llm.count("StoryOutput") == 1 and llm.count("StoryboardOutput") == 2


def test_llm_failure_marks_failed_and_retry_resumes(client, editor, fake_tts):
    from app.services import deps as deps_module
    from app.services.images import PlaceholderImageProvider
    from tests.fakes import FakeLLM

    llm = FakeLLM(fail_story_with=LLMRateLimitError("Ollama Cloud rate limit / usage quota reached; try again later"))
    deps_module.set_dependencies(deps_module.Dependencies(lambda rt: llm, lambda rt: fake_tts,
                                                          lambda rt: PlaceholderImageProvider()))
    pid = _create(client, editor)
    client.post(f"{API}/projects/{pid}/generate-story", headers=auth(editor))
    d = _detail(client, editor, pid)
    assert d["status"] == "failed" and "rate limit" in d["status_message"]
    assert "retry" in d["available_actions"]
    hist = client.get(f"{API}/projects/{pid}/history", headers=auth(editor)).json()
    assert hist["generation_logs"][0]["status"] == "error"

    llm.fail_story_with = None
    r = client.post(f"{API}/projects/{pid}/retry", headers=auth(editor))
    assert r.status_code == 202, r.text
    assert _detail(client, editor, pid)["status"] == "awaiting_approval"


def test_tts_unavailable_fails_without_substitution(client, editor, fake_llm, preview_quality):
    from app.services import deps as deps_module
    from app.services.images import PlaceholderImageProvider
    from tests.fakes import FakeTTS

    tts = FakeTTS(available=False)
    deps_module.set_dependencies(deps_module.Dependencies(lambda rt: fake_llm, lambda rt: tts,
                                                          lambda rt: PlaceholderImageProvider()))
    pid = _create(client, editor)
    client.post(f"{API}/projects/{pid}/generate-story", headers=auth(editor))
    client.post(f"{API}/projects/{pid}/approve", json={}, headers=auth(editor))
    d = _detail(client, editor, pid)
    assert d["status"] == "failed"
    assert "No other voice is substituted" in d["status_message"]
    assert tts.calls == 0


def test_duplicate_with_story_rearms_approval(client, editor, fakes):
    pid = _create(client, editor)
    client.post(f"{API}/projects/{pid}/generate-story", headers=auth(editor))
    r = client.post(f"{API}/projects/{pid}/duplicate?include_story=true", headers=auth(editor))
    assert r.status_code == 201, r.text
    copy = r.json()
    assert copy["status"] == "awaiting_approval" and len(copy["story"]["scenes"]) == 7
    assert copy["workflow_status"] == "awaiting_approval"
    r = client.post(f"{API}/projects/{copy['id']}/reject", json={}, headers=auth(editor))
    assert r.status_code == 202
    assert _detail(client, editor, copy["id"])["status"] == "rejected"


def test_manual_jobs_refused_while_workflow_running(client, editor, fakes, preview_quality):
    import uuid as _uuid

    from app.database.session import session_scope
    from app.models import Project, WorkflowCheckpoint

    pid = _create(client, editor)
    client.post(f"{API}/projects/{pid}/generate-story", headers=auth(editor))
    client.post(f"{API}/projects/{pid}/approve", json={}, headers=auth(editor))
    assert _detail(client, editor, pid)["status"] == "completed"
    # simulate the transitional window between media_production and render_video
    with session_scope() as db:
        project = db.get(Project, _uuid.UUID(pid))
        project.status = "media_ready"
        db.query(WorkflowCheckpoint).filter_by(thread_id=project.workflow_thread_id).update({"status": "running"})
    status = client.get(f"{API}/projects/{pid}/status", headers=auth(editor)).json()
    assert status["available_actions"] == [] and status["workflow_status"] == "running"
    for path, body in (("render", {}), ("generate-media", {})):
        r = client.post(f"{API}/projects/{pid}/{path}", json=body, headers=auth(editor))
        assert r.status_code == 409 and "still running" in r.json()["error"]["message"]


def test_crash_after_approval_is_recoverable(client, editor, fakes, preview_quality, monkeypatch):
    from app.workflows import runner

    pid = _create(client, editor)
    client.post(f"{API}/projects/{pid}/generate-story", headers=auth(editor))
    real_run_graph = runner.run_graph
    monkeypatch.setattr(runner, "run_graph", lambda *a, **k: None)  # process "dies" before the graph resumes
    client.post(f"{API}/projects/{pid}/approve", json={}, headers=auth(editor))
    assert _detail(client, editor, pid)["status"] == "approved"
    monkeypatch.setattr(runner, "run_graph", real_run_graph)

    assert runner.recover_interrupted_jobs() == 1          # startup after the crash
    d = _detail(client, editor, pid)
    assert d["status"] == "failed" and "retry" in d["available_actions"]
    r = client.post(f"{API}/projects/{pid}/retry", headers=auth(editor))
    assert r.status_code == 202, r.text
    d = _detail(client, editor, pid)
    assert d["status"] == "completed", d["status_message"]
    assert [a["decision"] for a in d["approvals"]] == ["approved"]   # no duplicate approval needed


@pytest.mark.parametrize("action", ["approve", "reject"])
def test_double_decision_is_rejected(client, editor, fakes, action, monkeypatch):
    pid = _create(client, editor)
    client.post(f"{API}/projects/{pid}/generate-story", headers=auth(editor))
    # prevent the background job from running so the project stays in the post-decision state
    from app.workflows import runner

    monkeypatch.setattr(runner, "run_graph", lambda *a, **k: None)
    assert client.post(f"{API}/projects/{pid}/{action}", json={}, headers=auth(editor)).status_code == 202
    second = client.post(f"{API}/projects/{pid}/{action}", json={}, headers=auth(editor))
    assert second.status_code == 409


def test_video_too_long_can_be_reopened_edited_and_reapproved(client, editor, viewer, fakes, preview_quality):
    """Regression for the real-world dead end: an approved storyboard whose scene-7 narration cannot fit
    its 5 s slot renders ~64 s, Video QA fails, and the story must be editable again without starting over."""
    _llm, tts = fakes
    pid = _create(client, editor)
    client.post(f"{API}/projects/{pid}/generate-story", headers=auth(editor))
    scene7 = _detail(client, editor, pid)["story"]["scenes"][6]
    too_long = " ".join(["মা তার ছেলের জন্য অপেক্ষা করছিল"] * 4)
    r = client.patch(f"{API}/projects/{pid}/scenes/{scene7['id']}", json={"narration": too_long}, headers=auth(editor))
    assert r.status_code == 200, r.text
    assert client.post(f"{API}/projects/{pid}/reopen", headers=auth(editor)).status_code == 409  # not approved yet

    client.post(f"{API}/projects/{pid}/approve", json={}, headers=auth(editor))
    d = _detail(client, editor, pid)
    assert d["status"] == "failed"
    assert "duration_target" in d["status_message"] and "scene 7 +" in d["status_message"]
    assert "Edit & re-approve" in d["status_message"]
    assert "reopen" in d["available_actions"] and tts.calls == 7
    v1_id = d["story"]["id"]

    assert client.post(f"{API}/projects/{pid}/reopen", headers=auth(viewer)).status_code in (403, 404)
    r = client.post(f"{API}/projects/{pid}/reopen", headers=auth(editor))
    assert r.status_code == 200, r.text
    d = _detail(client, editor, pid)
    assert d["status"] == "awaiting_approval" and d["approved"] is False
    assert d["story"]["version"] == 2 and d["story"]["id"] != v1_id
    assert d["story"]["qa_report"] is not None and len(d["story"]["scenes"]) == 7
    assert d["media"]["images_ready"] == 7 and d["media"]["voices_ready"] == 7  # carried over, not regenerated
    assert {"approve", "edit_scenes", "run_qa"} <= set(d["available_actions"])
    assert "reopen" not in d["available_actions"]
    assert client.post(f"{API}/projects/{pid}/reopen", headers=auth(editor)).status_code == 409

    new7 = d["story"]["scenes"][6]
    r = client.patch(f"{API}/projects/{pid}/scenes/{new7['id']}", json={"narration": "বাবা বেঁচে থাকতে তাঁর মূল্য বুঝুন।"},
                     headers=auth(editor))
    assert r.status_code == 200, r.text
    r = client.post(f"{API}/projects/{pid}/approve", json={"feedback": "দৃশ্য ৭ ছোট করা হলো"}, headers=auth(editor))
    assert r.status_code == 202, r.text
    d = _detail(client, editor, pid)
    assert d["status"] == "completed", d["status_message"]
    assert abs(d["renders"][0]["duration_seconds"] - 60) <= 2 and d["renders"][0]["validation_passed"] is True
    assert tts.calls == 8  # only the edited scene was re-voiced
    assert [(a["decision"], a["story_version"]) for a in d["approvals"]] == [("approved", 2), ("approved", 1)]
    hist = client.get(f"{API}/projects/{pid}/history", headers=auth(editor)).json()
    assert len(hist["story_versions"]) == 2


def _use(llm, tts):
    from app.services import deps as deps_module
    from app.services.images import PlaceholderImageProvider

    deps_module.set_dependencies(deps_module.Dependencies(lambda rt: llm, lambda rt: tts,
                                                          lambda rt: PlaceholderImageProvider()))


def test_overlong_narration_is_shortened_before_qa(client, editor, fake_tts):
    """A storyboard whose scene 7 is far too long is fixed by one small request, not a full rewrite."""
    from tests.fakes import SHORT_FIX, FakeLLM

    llm = FakeLLM(long_scenes=(7,))
    _use(llm, fake_tts)
    pid = _create(client, editor)
    client.post(f"{API}/projects/{pid}/generate-story", headers=auth(editor))
    d = _detail(client, editor, pid)
    assert d["status"] == "awaiting_approval", d["status_message"]
    assert d["story"]["scenes"][6]["narration"] == SHORT_FIX
    assert d["story"]["qa_passed"] is True and d["story"]["version"] == 1
    assert llm.count("NarrationFixOutput") == 1 and llm.count("StoryboardOutput") == 1  # no automatic rewrite
    fix_prompt = next(m for name, m in llm.calls if name == "NarrationFixOutput")[1]["content"]
    assert "Scene 7 (5s) - SHORTEN to at most 11 words (now 21)" in fix_prompt
    assert "Scene 1 (5s) - keep as is" in fix_prompt
    hist = client.get(f"{API}/projects/{pid}/history", headers=auth(editor)).json()
    assert "narration_fitter" in {log["agent"] for log in hist["generation_logs"]}
    fitted = next(a for a in hist["audit"] if a["action"] == "storyboard.narration_fitted")
    assert "scene 7: 21→6 words" in fitted["message"] and fitted["duration_s"] is not None
    scenes_step = next(s for s in client.get(f"{API}/projects/{pid}/timings", headers=auth(editor)).json()["steps"]
                       if s["step"] == "scenes")
    assert set(scenes_step["details"]["timings"]) == {"scene_director_s", "narration_fitter_s"}


def test_unfixable_narration_falls_back_to_qa_revision(client, editor, fake_tts):
    from tests.fakes import FakeLLM

    llm = FakeLLM(long_scenes=(7,), fix_narration=False)
    _use(llm, fake_tts)
    pid = _create(client, editor)
    client.post(f"{API}/projects/{pid}/generate-story", headers=auth(editor))
    d = _detail(client, editor, pid)
    assert d["status"] == "awaiting_approval"
    # two fitter rounds per storyboard, then Story QA flags it and the usual automatic revision runs once
    assert llm.count("StoryboardOutput") == 2 and llm.count("NarrationFixOutput") == 4
    assert d["story"]["qa_passed"] is False
    assert any(i["category"] == "narration_length" for i in d["story"]["qa_report"]["issues"])
