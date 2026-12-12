"""Parallel voice synthesis in media production (sleeping fake engine; no real TTS service is called)."""

from __future__ import annotations

import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import select

from app.core.config import get_settings
from app.database.session import session_scope
from app.models import AuditLog, Project, Scene, VoiceAsset
from app.services import deps as deps_module
from app.services import pipeline, storage
from app.services.images import PlaceholderImageProvider
from app.services.tts.engines import (
    EspeakEngine,
    GeminiTTSEngine,
    MMSEngine,
    PiperEngine,
    effective_concurrency,
    get_engine,
)
from tests.conftest import auth
from tests.fakes import FakeTTS, SlowFakeTTS
from tests.test_api import BRIEF
from tests.test_tts_gemini import NARRATION, _audio_response, _wav

API = "/api/v1"


@pytest.fixture
def engine_defaults(monkeypatch):
    """Ignore any TTS_MAX_CONCURRENCY a developer set in backend/.env."""
    monkeypatch.setattr(get_settings(), "tts_max_concurrency", 0)


def _use_tts(llm, tts) -> None:
    deps_module.set_dependencies(deps_module.Dependencies(lambda rt: llm, lambda rt: tts,
                                                          lambda rt: PlaceholderImageProvider()))


def _approved_project(client, editor, monkeypatch) -> uuid.UUID:
    """An approved story whose graph is not resumed, so media production can be driven directly."""
    from app.workflows import runner

    pid = client.post(f"{API}/projects", json=BRIEF, headers=auth(editor)).json()["id"]
    client.post(f"{API}/projects/{pid}/generate-story", headers=auth(editor))
    monkeypatch.setattr(runner, "run_graph", lambda *a, **k: None)
    assert client.post(f"{API}/projects/{pid}/approve", json={}, headers=auth(editor)).status_code == 202
    return uuid.UUID(pid)


def _narrations(pid: uuid.UUID) -> dict[int, str]:
    with session_scope() as db:
        project = db.get(Project, pid)
        rows = db.execute(select(Scene.scene_number, Scene.narration)
                          .where(Scene.story_draft_id == project.current_story_id)).all()
    return dict(rows)


def _active_voices(pid: uuid.UUID) -> list[tuple[int, VoiceAsset]]:
    with session_scope() as db:
        rows = db.execute(select(Scene.scene_number, VoiceAsset).join(Scene, Scene.id == VoiceAsset.scene_id)
                          .where(VoiceAsset.project_id == pid, VoiceAsset.is_active.is_(True))
                          .order_by(Scene.scene_number)).all()
        db.expunge_all()
    return [(n, v) for n, v in rows]


def _latest_media_audit(pid: uuid.UUID) -> dict:
    with session_scope() as db:
        return db.execute(select(AuditLog.details).where(AuditLog.project_id == pid,
                                                         AuditLog.action == "media.generated")
                          .order_by(AuditLog.created_at.desc()).limit(1)).scalar_one()


def test_engines_declare_voice_concurrency(monkeypatch):
    assert (MMSEngine.max_concurrency, EspeakEngine.max_concurrency, PiperEngine.max_concurrency) == (1, 1, 1)
    assert GeminiTTSEngine.max_concurrency == 3
    mms, gemini = get_engine("mms"), get_engine("gemini")
    settings = get_settings()
    monkeypatch.setattr(settings, "tts_max_concurrency", 0)
    assert (effective_concurrency(mms), effective_concurrency(gemini), effective_concurrency(FakeTTS())) == (1, 3, 1)
    monkeypatch.setattr(settings, "tts_max_concurrency", 5)  # the override replaces the engine value
    assert (effective_concurrency(mms), effective_concurrency(gemini)) == (5, 5)
    monkeypatch.setattr(settings, "tts_max_concurrency", 50)
    assert effective_concurrency(gemini) == 8
    monkeypatch.setattr(settings, "tts_max_concurrency", -2)
    assert effective_concurrency(gemini) == 3


def test_gemini_engine_is_safe_to_share_between_threads(monkeypatch, tmp_path):
    """One engine and one httpx client serve concurrent scenes; nothing per-call is shared."""
    monkeypatch.setattr(get_settings(), "gemini_api_key", SecretStr("g-test-key"))
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return _audio_response(_wav(2.0), "audio/wav")

    engine = GeminiTTSEngine(voice="Kore", model="gemini-3.8-flash-tts",
                             client=httpx.Client(transport=httpx.MockTransport(handler)))
    jobs = [(tmp_path / f"scene_{n}.wav", 1.0 if n % 2 else 1.25) for n in range(1, 7)]
    with ThreadPoolExecutor(max_workers=GeminiTTSEngine.max_concurrency) as pool:
        results = list(pool.map(lambda job: engine.synthesize(NARRATION, job[0], job[1]), jobs))
    assert len(seen) == 6
    for (path, speed), res in zip(jobs, results, strict=True):
        assert res.path == path and path.exists() and abs(res.duration - 2.0 / speed) < 0.15
    assert not list(tmp_path.glob("*.raw.wav"))


def test_parallel_voices_are_faster_and_stored_in_scene_order(client, editor, fakes, engine_defaults, monkeypatch):
    llm, _ = fakes
    pid = _approved_project(client, editor, monkeypatch)
    calls: list[tuple[int, threading.Thread]] = []

    class RecordingProgress(pipeline._Progress):
        def __call__(self, pct: int, message: str) -> None:  # raw calls, before the throttle drops any
            calls.append((pct, threading.current_thread()))
            super().__call__(pct, message)

    monkeypatch.setattr(pipeline, "_Progress", RecordingProgress)

    sequential = SlowFakeTTS(delay=0.3, max_concurrency=1)
    _use_tts(llm, sequential)
    first = pipeline.step_media_production(pid)  # placeholder images + 7 voices one at a time
    seq_s = _latest_media_audit(pid)["timings"]["voices_s"]
    assert first["voices_generated"] == 7 and first["voice_concurrency"] == 1 and sequential.peak == 1

    calls.clear()
    parallel = SlowFakeTTS(delay=0.3, max_concurrency=3)
    _use_tts(llm, parallel)
    summary = pipeline.step_media_production(pid, regenerate_voice=True)
    details = _latest_media_audit(pid)
    par_s = details["timings"]["voices_s"]
    print(f"\nvoice phase, 7 scenes x 0.3 s: sequential {seq_s:.2f}s, parallel (3) {par_s:.2f}s")
    assert par_s < 0.75 * seq_s, (seq_s, par_s)
    assert parallel.calls == 7 and parallel.peak == 3
    assert summary["voices_generated"] == 7 and summary["voices_reused"] == 0 and summary["images_reused"] == 7
    assert summary["voice_concurrency"] == 3 and summary["tts_engine"] == "fake-slow-tts"
    assert [t["scene"] for t in details["timings"]["scenes"]] == list(range(1, 8))
    assert all(t["voice_s"] >= 0.29 and t["image_s"] is None for t in details["timings"]["scenes"])
    pcts = [pct for pct, _ in calls]
    assert pcts == sorted(pcts) and pcts[-1] == 100  # progress never moves backwards
    assert {thread for _, thread in calls} == {threading.current_thread()}  # reported only by the calling thread

    narrations = _narrations(pid)
    voices = _active_voices(pid)
    assert [n for n, _ in voices] == list(range(1, 8))
    for n, v in voices:
        assert v.engine == "fake-slow-tts" and v.voice == "test-slow" and v.status == "ready"
        assert f"scene_{n:02d}_" in v.relative_path and storage.resolve(v.relative_path).exists()
        assert v.text_sha256 == pipeline._text_hash("fake-slow-tts", "test", 1.0, narrations[n])
    with session_scope() as db:
        project = db.get(Project, pid)
        assert (project.status, project.progress) == ("media_ready", 100)
        total = db.execute(select(VoiceAsset.id).where(VoiceAsset.project_id == pid)).all()
    assert len(total) == 14  # the sequential run's voices are kept, inactive


def test_voice_failure_names_lowest_scene_and_keeps_finished_voices(client, editor, fakes, engine_defaults,
                                                                     monkeypatch):
    llm, _ = fakes
    pid = _approved_project(client, editor, monkeypatch)
    narrations = _narrations(pid)
    # Scenes 1-3 run first, then 4-6. Scene 5 fails first; scene 4 (already running) fails later, and the lower
    # scene number is reported. Scene 6 was running and is kept; scene 7 is never started.
    flaky = SlowFakeTTS(delay=0.2, max_concurrency=3, failures={narrations[4]: 0.4, narrations[5]: 0.05})
    _use_tts(llm, flaky)
    with pytest.raises(pipeline.MediaError) as err:
        pipeline.step_media_production(pid)
    assert err.value.code == "tts_failed"
    assert err.value.message == "Voice generation failed for scene 4: simulated network failure"
    assert flaky.peak <= 3 and flaky.calls == 6
    kept = {n for n, _ in _active_voices(pid)}
    assert kept == {1, 2, 3, 6}

    # Retry: finished voices are reused, only the missing scenes are synthesized.
    retry = SlowFakeTTS(delay=0.0, max_concurrency=3)
    _use_tts(llm, retry)
    summary = pipeline.step_media_production(pid)
    assert summary["voices_reused"] == len(kept)
    assert summary["voices_generated"] == retry.calls == 7 - len(kept)
    assert [n for n, _ in _active_voices(pid)] == list(range(1, 8))


def test_one_voice_worker_stops_at_the_failed_scene(client, editor, fakes, engine_defaults, monkeypatch):
    """With max_concurrency 1 (MMS, espeak-ng, Piper) a failure ends the phase like the old sequential loop."""
    llm, _ = fakes
    pid = _approved_project(client, editor, monkeypatch)
    tts = SlowFakeTTS(delay=0.0, max_concurrency=1, failures={_narrations(pid)[3]: 0.0})
    _use_tts(llm, tts)
    with pytest.raises(pipeline.MediaError, match="scene 3"):
        pipeline.step_media_production(pid)
    assert tts.calls == 3  # scenes 1-3; scene 4 is not started after scene 3 failed
    assert [n for n, _ in _active_voices(pid)] == [1, 2]


def test_progress_failure_starts_no_further_voice(client, editor, fakes, engine_defaults, monkeypatch):
    """An error in the calling thread (here a progress write) stops queued scenes instead of voicing them all."""
    llm, _ = fakes
    pid = _approved_project(client, editor, monkeypatch)

    class FailingProgress(pipeline._Progress):
        def __call__(self, pct: int, message: str) -> None:
            if message.startswith("Bangla voice ready"):
                raise RuntimeError("progress write failed")
            super().__call__(pct, message)

    monkeypatch.setattr(pipeline, "_Progress", FailingProgress)
    tts = SlowFakeTTS(delay=0.05, max_concurrency=1)
    _use_tts(llm, tts)
    with pytest.raises(RuntimeError, match="progress write failed"):
        pipeline.step_media_production(pid)
    assert tts.calls <= 2  # scene 1, and scene 2 if its worker had already taken it; never all 7


def test_progress_writer_is_monotonic_across_threads():
    """The throttle check and the write share one lock, so concurrent callers never store a lower value."""
    writes: list[int] = []

    class RecordingProgress(pipeline._Progress):
        def _write(self, pct: int, message: str) -> None:  # no database: record the order of writes
            time.sleep(0.001)  # widen the window between the check and the write
            writes.append(pct)

    progress = RecordingProgress(uuid.uuid4())

    def report(start: int) -> None:
        for pct in range(start, 101, 4):
            progress(pct, f"step {pct}")

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(report, range(4)))
    assert writes == sorted(writes) and len(set(writes)) == len(writes) and writes[-1] == 100
