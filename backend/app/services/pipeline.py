"""Production pipeline steps.

Shared by the LangGraph workflow nodes and by the manual API actions (regenerate storyboard,
re-run QA, regenerate media, re-render). Pattern for every step:
  short DB transaction (read inputs, set status) -> slow external work with NO open transaction
  -> short DB transaction (persist results, logs, audit).
The database is the source of truth for story/scene content, so human edits made while the
workflow waits for approval are picked up automatically.
Each step stores its wall-clock duration in the audit record it writes (details["duration_s"],
sub-timings in details["timings"]); see TIMED_STEPS.
"""

from __future__ import annotations

import hashlib
import logging
import shutil
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.agents.narration_fitter import NarrationFitterAgent
from app.agents.scene_director import SceneDirectorAgent
from app.agents.social_copy import SocialCopyAgent
from app.agents.story_generator import StoryBrief, StoryGeneratorAgent
from app.agents.story_qa import StoryQAAgent
from app.agents.video_qa import FinalVideoQAAgent, VideoExpectations
from app.core.config import get_settings
from app.core.errors import InvalidStateError, NotFoundError
from app.database.session import session_scope
from app.models import (
    AIGenerationLog,
    Approval,
    MediaAsset,
    Project,
    Scene,
    StoryDraft,
    VideoRender,
    VoiceAsset,
)
from app.models.enums import (
    ApprovalDecision,
    AssetStatus,
    AssetType,
    ProjectStatus,
    RenderQuality,
    RenderStatus,
)
from app.services import audit, storage
from app.services.deps import get_dependencies
from app.services.ffmpeg import FFmpegError
from app.services.images import ImageGenerationError, SceneImageRequest
from app.services.llm.ollama_client import LLMError, LLMNotConfiguredError, StructuredOutputError, StructuredResult
from app.services.renderer import (
    QUALITY_PRESETS,
    RenderError,
    RenderOptions,
    RenderScene,
    VideoRenderer,
    resolve_clip_workers,
)
from app.services.runtime_settings import RuntimeSettings, load_runtime_settings
from app.services.timing import build_timing
from app.services.tts.engines import TTSEngine, TTSError, effective_concurrency

logger = logging.getLogger(__name__)

STORY_FIELDS = (
    "title", "category", "target_audience", "hook", "summary", "full_story",
    "emotional_climax", "ending", "moral_message", "visual_style",
)
SCENE_FIELDS = (
    "description", "visual_prompt", "character_description", "camera_direction", "lighting",
    "mood", "narration", "subtitle_text", "transition",
)
# (step, audit action carrying details["duration_s"], label) in pipeline order; read by GET /projects/{id}/timings.
TIMED_STEPS: tuple[tuple[str, str, str], ...] = (
    ("story", "story.generated", "Story generation"),
    ("scenes", "storyboard.generated", "Scene direction"),
    ("story_qa", "qa.completed", "Story QA"),
    ("media", "media.generated", "Media production"),
    ("render", "render.completed", "Render"),
    ("video_qa", "video.validated", "Video QA"),
)


class PipelineError(RuntimeError):
    def __init__(self, message: str, code: str = "pipeline_error"):
        super().__init__(message)
        self.message = message
        self.code = code


class MediaError(PipelineError):
    pass


# --------------------------------------------------------------------------- helpers
def load_project(db: Session, project_id: uuid.UUID, *, lock: bool = False) -> Project:
    stmt = select(Project).where(Project.id == project_id)
    if lock:
        stmt = stmt.with_for_update(of=Project).execution_options(populate_existing=True)
    project = db.execute(stmt).unique().scalar_one_or_none()
    if project is None:
        raise NotFoundError("Project not found")
    return project


def current_draft(db: Session, project: Project) -> StoryDraft:
    if project.current_story_id is None:
        raise InvalidStateError("Project has no story yet")
    draft = db.get(StoryDraft, project.current_story_id)
    if draft is None:
        raise InvalidStateError("Current story draft is missing")
    return draft


def story_dict(draft: StoryDraft) -> dict:
    return {f: getattr(draft, f) for f in STORY_FIELDS}


def scene_dicts(draft: StoryDraft) -> list[dict]:
    return [
        {"scene_number": s.scene_number, "start_time": s.start_time, "duration": s.duration,
         **{f: getattr(s, f) for f in SCENE_FIELDS}}
        for s in sorted(draft.scenes, key=lambda x: x.scene_number)
    ]


def set_state(project_id: uuid.UUID, status: ProjectStatus | None = None, message: str | None = None,
              progress: int | None = None) -> None:
    with session_scope() as db:
        values: dict = {}
        if status is not None:
            values["status"] = status.value
        if message is not None:
            values["status_message"] = message[:2000]
        if progress is not None:
            values["progress"] = max(0, min(100, int(progress)))
        if values:
            db.execute(update(Project).where(Project.id == project_id).values(**values))


def _log_ai(db: Session, project_id: uuid.UUID, draft_id: uuid.UUID | None, agent: str, model: str,
            result: StructuredResult | None = None, error: Exception | None = None) -> None:
    if result is not None:
        db.add(AIGenerationLog(
            project_id=project_id, story_draft_id=draft_id, agent=agent, model=result.model or model,
            status="success", attempts=result.attempts, prompt_tokens=result.prompt_tokens,
            completion_tokens=result.completion_tokens, latency_ms=result.latency_ms,
            response_excerpt=(result.last_raw or "")[:20000],
        ))
    else:
        attempts, excerpt, latency = 1, None, None
        if isinstance(error, StructuredOutputError):
            attempts, excerpt = error.attempts, (error.last_raw or "")[:20000]
            latency = sum(r.latency_ms for r in error.results)
        db.add(AIGenerationLog(
            project_id=project_id, story_draft_id=draft_id, agent=agent, model=model, status="error",
            attempts=attempts, latency_ms=latency, error_message=getattr(error, "message", str(error))[:4000],
            response_excerpt=excerpt,
        ))


def _llm(rt: RuntimeSettings):  # noqa: ANN202
    return get_dependencies().llm_factory(rt)


def _elapsed(start: float, ndigits: int = 1) -> float:
    """Wall-clock seconds since `start` (a time.perf_counter() value)."""
    return round(time.perf_counter() - start, ndigits)


def _log_timing(step: str, project_id: uuid.UUID, duration: float, timings: dict | None = None) -> None:
    parts = "".join(f" {k}={v}" for k, v in (timings or {}).items() if isinstance(v, int | float))
    logger.info("timing step=%s project=%s duration_s=%.1f%s", step, project_id, duration, parts)


def has_approval(db: Session, project: Project) -> bool:
    if project.current_story_id is None:
        return False
    latest = db.execute(
        select(Approval).where(Approval.project_id == project.id, Approval.story_draft_id == project.current_story_id)
        .order_by(Approval.created_at.desc()).limit(1)
    ).scalar_one_or_none()
    return latest is not None and latest.decision == ApprovalDecision.APPROVED.value


# --------------------------------------------------------------------------- Agent 1
def step_generate_story(project_id: uuid.UUID, *, feedback: str | None = None, base_draft_id: uuid.UUID | None = None,
                        actor_id: uuid.UUID | None = None) -> uuid.UUID:
    revising = bool(feedback)
    t0 = time.perf_counter()
    with session_scope() as db:
        project = load_project(db, project_id)
        rt = load_runtime_settings(db)
        brief = StoryBrief(
            title=project.title, topic=project.topic, category=project.category,
            target_audience=project.target_audience, emotional_tone=project.emotional_tone,
            moral_message=project.moral_message, duration_seconds=project.duration_seconds,
        )
        brief.avoid_titles = list(db.execute(
            select(StoryDraft.title).join(Project, Project.current_story_id == StoryDraft.id)
            .where(Project.owner_id == project.owner_id, Project.id != project.id)
            .order_by(StoryDraft.created_at.desc()).limit(15)
        ).scalars())
        previous = story_dict(db.get(StoryDraft, base_draft_id)) if base_draft_id else None
        project.status = (ProjectStatus.REVISING if revising else ProjectStatus.GENERATING_STORY).value
        project.status_message = "Revising story with feedback" if revising else "Writing the story"
        project.progress = 10

    agent = StoryGeneratorAgent(_llm(rt), temperature=rt.llm_temperature)
    try:
        result = agent.run(brief, feedback=feedback, previous=previous)
    except LLMError as exc:
        with session_scope() as db:
            _log_ai(db, project_id, None, agent.name, rt.llm_model, error=exc)
        raise

    with session_scope() as db:
        project = load_project(db, project_id)
        version = (db.execute(select(func.max(StoryDraft.version)).where(StoryDraft.project_id == project_id))
                   .scalar_one() or 0) + 1
        draft = StoryDraft(project_id=project_id, version=version, source="ai", revision_feedback=feedback,
                           created_by_id=actor_id, **result.data.model_dump(include=set(STORY_FIELDS)))
        db.add(draft)
        db.flush()
        project.current_story_id = draft.id
        project.status_message = f"Story v{version} written; directing scenes"
        project.progress = 35
        _log_ai(db, project_id, draft.id, agent.name, rt.llm_model, result=result)
        duration = _elapsed(t0)
        audit.record(db, "story.generated", f"Story v{version} generated", project_id=project_id, actor_id=actor_id,
                     details={"duration_s": duration})
        draft_id = draft.id
    _log_timing("story", project_id, duration)
    return draft_id


def step_clone_draft(project_id: uuid.UUID, from_draft_id: uuid.UUID, feedback: str | None,
                     actor_id: uuid.UUID | None = None) -> uuid.UUID:
    """New draft version with the same story text (used for storyboard-only revisions)."""
    with session_scope() as db:
        project = load_project(db, project_id)
        src = db.get(StoryDraft, from_draft_id)
        if src is None:
            raise NotFoundError("Story draft not found")
        version = (db.execute(select(func.max(StoryDraft.version)).where(StoryDraft.project_id == project_id))
                   .scalar_one() or 0) + 1
        draft = StoryDraft(project_id=project_id, version=version, source=src.source, revision_feedback=feedback,
                           created_by_id=actor_id, **story_dict(src))
        db.add(draft)
        db.flush()
        project.current_story_id = draft.id
        project.status = ProjectStatus.REVISING.value
        project.status_message = "Revising storyboard with feedback"
        return draft.id


# --------------------------------------------------------------------------- Agent 2
def step_direct_scenes(project_id: uuid.UUID, draft_id: uuid.UUID, *, feedback: str | None = None,
                       actor_id: uuid.UUID | None = None) -> None:
    t0 = time.perf_counter()
    with session_scope() as db:
        project = load_project(db, project_id)
        draft = db.get(StoryDraft, draft_id)
        if draft is None:
            raise NotFoundError("Story draft not found")
        rt = load_runtime_settings(db)
        story = story_dict(draft)
        slots = build_timing(project.duration_seconds)
        project.status_message = "Directing 7 scenes"
        project.progress = max(project.progress, 45)

    llm = _llm(rt)
    agent = SceneDirectorAgent(llm, temperature=max(rt.llm_temperature - 0.1, 0.2))
    t_step = time.perf_counter()
    try:
        timed, result = agent.run(story, slots, feedback=feedback)
    except LLMError as exc:
        with session_scope() as db:
            _log_ai(db, project_id, draft_id, agent.name, rt.llm_model, error=exc)
        raise
    timings: dict = {"scene_director_s": _elapsed(t_step, 2)}

    # Targeted fix for the most common failure: narration longer than its scene's time slot.
    fitter, fit, fit_error = NarrationFitterAgent(llm), None, None
    if fitter.overlong(timed):
        with session_scope() as db:
            load_project(db, project_id).status_message = "Shortening narration that is too long for its scene"
        t_step = time.perf_counter()
        try:
            timed, fit = fitter.run(story, timed)
        except LLMError as exc:  # not fatal: Story QA will still flag the long lines
            logger.warning("Narration fitter failed: %s", exc.message)
            fit_error = exc
        timings["narration_fitter_s"] = _elapsed(t_step, 2)

    with session_scope() as db:
        draft = db.get(StoryDraft, draft_id)
        draft.scenes.clear()
        db.flush()
        for ts in timed:
            draft.scenes.append(Scene(
                scene_number=ts.scene.scene_number, start_time=ts.start_time, duration=ts.duration,
                **ts.scene.model_dump(include=set(SCENE_FIELDS)),
            ))
        draft.qa_report, draft.qa_passed, draft.qa_stale = None, None, False
        project = load_project(db, project_id)
        project.status_message = "Storyboard ready; running quality checks"
        project.progress = max(project.progress, 65)
        _log_ai(db, project_id, draft_id, agent.name, rt.llm_model, result=result)
        duration = _elapsed(t0)
        audit.record(db, "storyboard.generated", f"7 scenes generated for story v{draft.version}",
                     project_id=project_id, actor_id=actor_id, details={"duration_s": duration, "timings": timings})
        for fit_result in (fit.results if fit else []):
            _log_ai(db, project_id, draft_id, fitter.name, rt.llm_model, result=fit_result)
        if fit_error is not None:
            _log_ai(db, project_id, draft_id, fitter.name, rt.llm_model, error=fit_error)
        if fit and fit.summary():
            audit.record(db, "storyboard.narration_fitted", fit.summary(), project_id=project_id, actor_id=actor_id,
                         details={"fixed": {str(k): v for k, v in fit.fixed.items()},
                                  "still_too_long": fit.still_too_long,
                                  "duration_s": round(timings["narration_fitter_s"], 1)})
    _log_timing("scenes", project_id, duration, timings)


# --------------------------------------------------------------------------- Agent 3
def step_story_qa(project_id: uuid.UUID, draft_id: uuid.UUID, actor_id: uuid.UUID | None = None) -> dict:
    t0 = time.perf_counter()
    with session_scope() as db:
        project = load_project(db, project_id)
        draft = db.get(StoryDraft, draft_id)
        if draft is None:
            raise NotFoundError("Story draft not found")
        rt = load_runtime_settings(db)
        story, scenes, duration = story_dict(draft), scene_dicts(draft), project.duration_seconds
        project.status_message = "Quality check in progress"
        project.progress = max(project.progress, 75)

    try:
        llm = _llm(rt)
    except LLMNotConfiguredError:
        llm = None
    agent = StoryQAAgent(llm)
    report, llm_result, llm_error = agent.run(story, scenes, duration)

    with session_scope() as db:
        draft = db.get(StoryDraft, draft_id)
        draft.qa_report, draft.qa_passed, draft.qa_stale = report, report["passed"], False
        if llm_result is not None:
            _log_ai(db, project_id, draft_id, agent.name, rt.llm_model, result=llm_result)
        elif llm is not None and llm_error:
            _log_ai(db, project_id, draft_id, agent.name, rt.llm_model, error=LLMError(llm_error))
        duration = _elapsed(t0)
        audit.record(db, "qa.completed", f"QA {'passed' if report['passed'] else 'failed'} "
                     f"(score {report['overall_score']})", project_id=project_id, actor_id=actor_id,
                     details={"passed": report["passed"], "score": report["overall_score"], "duration_s": duration})
    _log_timing("story_qa", project_id, duration)
    return report


# --------------------------------------------------------------------------- Agent 5
class _Progress:
    """Throttled, monotonic progress writer (avoids a DB write for every ffmpeg tick).

    Thread-safe: the check and the write happen under one lock, so concurrent callers never move the
    stored progress backwards.
    """

    def __init__(self, project_id: uuid.UUID, render_id: uuid.UUID | None = None):
        self.project_id, self.render_id, self.last = project_id, render_id, -10
        self._lock = threading.Lock()

    def __call__(self, pct: int, message: str) -> None:
        with self._lock:
            if pct - self.last < 3 and pct < 100:
                return
            self.last = pct
            self._write(pct, message)

    def _write(self, pct: int, message: str) -> None:
        with session_scope() as db:
            db.execute(update(Project).where(Project.id == self.project_id)
                       .values(progress=max(0, min(100, pct)), status_message=message[:500]))
            if self.render_id is not None:
                db.execute(update(VideoRender).where(VideoRender.id == self.render_id).values(progress=min(pct, 100)))


def _text_hash(engine: str, voice: str, speed: float, text: str) -> str:
    return hashlib.sha256(f"{engine}|{voice}|{speed:.2f}|{text}".encode()).hexdigest()


def _synthesize_scene_voice(tts: TTSEngine, engine: str, speed: float, project_id: uuid.UUID, audio_dir: Path,
                            sc: dict, thash: str, stop: threading.Event) -> tuple[float, str | None] | None:
    """Voice one scene and store it (runs in a worker thread).

    No DB session is open during synthesize(); the VoiceAsset row is written in its own short transaction,
    so a finished voice is kept even if another scene fails. Returns (synthesis seconds, optional warning),
    or None when the scene was skipped because another scene already failed (`stop` is set).
    """
    if stop.is_set():
        return None
    try:
        return _voice_scene(tts, engine, speed, project_id, audio_dir, sc, thash)
    except Exception:
        stop.set()  # scenes that have not started yet are skipped (also with one worker, as before)
        raise


def _voice_scene(tts: TTSEngine, engine: str, speed: float, project_id: uuid.UUID, audio_dir: Path,
                 sc: dict, thash: str) -> tuple[float, str | None]:
    out = audio_dir / f"scene_{sc['n']:02d}_{uuid.uuid4().hex[:8]}.wav"
    t_item = time.perf_counter()
    try:
        res = tts.synthesize(sc["narration"], out, speed)
    except TTSError as exc:
        raise MediaError(f"Voice generation failed for scene {sc['n']}: {exc}", code="tts_failed") from exc
    voice_s = _elapsed(t_item, 2)
    if res.duration < 0.3:
        raise MediaError(f"Voice for scene {sc['n']} is too short ({res.duration:.2f}s)", code="tts_invalid")
    warning = None
    if res.duration > sc["duration"] * 1.25:
        warning = (f"Scene {sc['n']}: narration audio {res.duration:.1f}s exceeds the {sc['duration']:g}s slot; "
                   "it will be sped up (max 1.25x) and the scene may be extended.")
    with session_scope() as db:
        db.execute(update(VoiceAsset).where(VoiceAsset.scene_id == sc["id"]).values(is_active=False))
        db.add(VoiceAsset(project_id=project_id, scene_id=sc["id"], engine=engine, voice=res.voice,
                          speed=speed, status=AssetStatus.READY.value,
                          relative_path=storage.to_relative(res.path), duration_seconds=res.duration,
                          sample_rate=res.sample_rate, text_sha256=thash))
    return voice_s, warning


def step_media_production(project_id: uuid.UUID, *, actor_id: uuid.UUID | None = None,
                          regenerate_images: bool = False, regenerate_voice: bool = False) -> dict:
    t0 = time.perf_counter()
    with session_scope() as db:
        project = load_project(db, project_id)
        if not has_approval(db, project):
            raise InvalidStateError("Human approval of the current story is required before media generation")
        draft = current_draft(db, project)
        rt = load_runtime_settings(db)
        scenes = [{"id": s.id, "n": s.scene_number, "prompt": s.visual_prompt, "mood": s.mood,
                   "narration": s.narration, "duration": s.duration} for s in draft.scenes]
        visual_style = draft.visual_style
        active_images = {a.scene_id: a for a in db.execute(select(MediaAsset).where(
            MediaAsset.project_id == project_id, MediaAsset.asset_type == AssetType.IMAGE.value,
            MediaAsset.is_active.is_(True), MediaAsset.status == AssetStatus.READY.value)).scalars()}
        active_voices = {v.scene_id: v for v in db.execute(select(VoiceAsset).where(
            VoiceAsset.project_id == project_id, VoiceAsset.is_active.is_(True),
            VoiceAsset.status == AssetStatus.READY.value)).scalars()}
        image_keep = {sid: a.relative_path for sid, a in active_images.items()
                      if a.relative_path and (not regenerate_images or a.provider == "upload")}
        voice_keep = {sid: (v.text_sha256, v.relative_path) for sid, v in active_voices.items()}
        project.status = ProjectStatus.GENERATING_MEDIA.value
        project.status_message = "Preparing media generation"
        project.progress = 0

    deps = get_dependencies()
    tts = deps.tts_factory(rt)
    st = tts.status()
    if not st.available:
        raise MediaError(f"TTS engine '{st.name}' is not available: {st.detail}. "
                         "No other voice is substituted automatically.", code="tts_unavailable")
    images = deps.image_factory(rt)
    progress = _Progress(project_id)
    total = len(scenes) * 2
    done = 0
    summary = {"images_generated": 0, "images_reused": 0, "voices_generated": 0, "voices_reused": 0,
               "image_provider": images.name, "tts_engine": st.name, "warnings": []}
    ordered = sorted(scenes, key=lambda x: x["n"])
    # per scene: seconds spent generating its image / voice (None = reused)
    scene_timings = {sc["n"]: {"scene": sc["n"], "image_s": None, "voice_s": None} for sc in ordered}

    # ---- images, one scene at a time (placeholders are fast; ComfyUI is a single local queue)
    for sc in ordered:
        timing = scene_timings[sc["n"]]
        kept = image_keep.get(sc["id"])
        if kept and storage.resolve(kept).exists():
            summary["images_reused"] += 1
        else:
            progress(int(100 * done / total), f"Generating image for scene {sc['n']}/{len(scenes)}")
            out = storage.project_dir("images", project_id) / f"scene_{sc['n']:02d}_{uuid.uuid4().hex[:8]}.png"
            t_item = time.perf_counter()
            try:
                gen = images.generate(
                    SceneImageRequest(project_id, sc["n"], sc["prompt"], sc["mood"], visual_style), out
                )
            except ImageGenerationError as exc:
                raise MediaError(f"Image generation failed for scene {sc['n']}: {exc}", code="image_failed") from exc
            timing["image_s"] = _elapsed(t_item, 2)
            with session_scope() as db:
                db.execute(update(MediaAsset).where(MediaAsset.scene_id == sc["id"],
                                                    MediaAsset.asset_type == AssetType.IMAGE.value)
                           .values(is_active=False))
                db.add(MediaAsset(project_id=project_id, scene_id=sc["id"], asset_type=AssetType.IMAGE.value,
                                  provider=gen.provider, status=AssetStatus.READY.value,
                                  relative_path=storage.to_relative(gen.path), mime_type="image/png",
                                  size_bytes=gen.path.stat().st_size, width=gen.width, height=gen.height,
                                  checksum_sha256=storage.sha256_file(gen.path), details=gen.details))
            summary["images_generated"] += 1
        done += 1

    # ---- voices: unchanged narration is reused (hash of engine + voice + speed + text)
    voice_name = rt.tts_voice or st.detail.split(" ")[0]
    jobs: list[tuple[dict, str]] = []
    for sc in ordered:
        thash = _text_hash(st.name, voice_name, rt.tts_speed, sc["narration"])
        kept_voice = voice_keep.get(sc["id"])
        if (not regenerate_voice and kept_voice and kept_voice[0] == thash and kept_voice[1]
                and storage.resolve(kept_voice[1]).exists()):
            summary["voices_reused"] += 1
            done += 1
        else:
            jobs.append((sc, thash))

    # The rest is synthesized by a thread pool bounded by the engine's concurrency (network-bound engines such
    # as Gemini allow > 1; TTS_MAX_CONCURRENCY overrides it). Workers write their own VoiceAsset rows; counters,
    # warnings and progress are updated only here, in this thread, as results arrive. On the first failure (in a
    # worker or here) no new scene is started, running ones finish (their voices are kept, so Retry reuses them)
    # and the error of the lowest failed scene number is raised.
    summary["voice_concurrency"] = effective_concurrency(tts)
    t_voices = time.perf_counter()
    if jobs:
        workers = min(summary["voice_concurrency"], len(jobs))
        progress(int(100 * done / total),
                 f"Synthesizing Bangla voice for {len(jobs)} scene(s), {workers} at a time")
        audio_dir = storage.project_dir("audio", project_id)
        warnings: dict[int, str] = {}
        failures: dict[int, Exception] = {}
        stop = threading.Event()  # set by a failing worker (or below): queued scenes are then skipped
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="tts") as pool:
            futures = {pool.submit(_synthesize_scene_voice, tts, st.name, rt.tts_speed, project_id, audio_dir,
                                   sc, thash, stop): sc["n"] for sc, thash in jobs}
            try:
                for future in as_completed(futures):
                    n = futures[future]
                    try:
                        result = future.result()
                    except Exception as exc:  # noqa: BLE001 - kept and re-raised below (lowest failed scene wins)
                        failures[n] = exc
                        continue
                    if result is None:
                        continue  # skipped: another scene failed first
                    voice_s, warning = result
                    scene_timings[n]["voice_s"] = voice_s
                    if warning:
                        warnings[n] = warning
                    summary["voices_generated"] += 1
                    done += 1
                    progress(int(100 * done / total),
                             f"Bangla voice ready for scene {n} ({summary['voices_generated']}/{len(jobs)})")
            except BaseException:
                stop.set()  # e.g. a progress write failed: the pool's exit then waits only for running scenes
                raise
        if failures:
            if len(failures) > 1:
                logger.warning("Voice generation failed for scenes %s", sorted(failures))
            raise failures[min(failures)]
        summary["warnings"].extend(warnings[n] for n in sorted(warnings))
    voices_wall = _elapsed(t_voices, 2) if jobs else 0.0

    timings = {"images_s": round(sum(t["image_s"] or 0.0 for t in scene_timings.values()), 2),
               "voices_s": voices_wall,  # wall-clock: scenes may be voiced in parallel
               "scenes": [scene_timings[sc["n"]] for sc in ordered]}
    with session_scope() as db:
        project = load_project(db, project_id)
        project.status = ProjectStatus.MEDIA_READY.value
        project.progress = 100
        warn = f" ({len(summary['warnings'])} warning(s))" if summary["warnings"] else ""
        project.status_message = f"Media ready: {len(scenes)} images, {len(scenes)} voice tracks{warn}"
        duration = _elapsed(t0)
        audit.record(db, "media.generated", project.status_message, project_id=project_id, actor_id=actor_id,
                     details={**summary, "duration_s": duration, "timings": timings})
    _log_timing("media", project_id, duration, timings)
    return summary


# --------------------------------------------------------------------------- rendering
def step_render(project_id: uuid.UUID, quality: str | None = None, *, actor_id: uuid.UUID | None = None) -> uuid.UUID:
    t0 = time.perf_counter()
    with session_scope() as db:
        project = load_project(db, project_id)
        if not has_approval(db, project):
            raise InvalidStateError("Human approval of the current story is required before rendering")
        draft = current_draft(db, project)
        rt = load_runtime_settings(db)
        quality = quality or rt.default_render_quality
        if quality not in QUALITY_PRESETS:
            raise PipelineError(f"Unknown render quality '{quality}'")
        images = {a.scene_id: a for a in db.execute(select(MediaAsset).where(
            MediaAsset.project_id == project_id, MediaAsset.asset_type == AssetType.IMAGE.value,
            MediaAsset.is_active.is_(True), MediaAsset.status == AssetStatus.READY.value)).scalars()}
        voices = {v.scene_id: v for v in db.execute(select(VoiceAsset).where(
            VoiceAsset.project_id == project_id, VoiceAsset.is_active.is_(True),
            VoiceAsset.status == AssetStatus.READY.value)).scalars()}
        missing = [s.scene_number for s in draft.scenes if s.id not in images or s.id not in voices]
        if missing:
            raise MediaError(f"Media missing for scenes {missing}; run media generation first", code="media_missing")
        music = db.execute(select(MediaAsset).where(
            MediaAsset.project_id == project_id, MediaAsset.asset_type == AssetType.MUSIC.value,
            MediaAsset.is_active.is_(True))).scalars().first()
        render_scenes = [
            RenderScene(
                scene_number=s.scene_number, image_path=storage.resolve(images[s.id].relative_path),
                planned_duration=s.duration, voice_path=storage.resolve(voices[s.id].relative_path),
                voice_duration=voices[s.id].duration_seconds or 0.0, camera_direction=s.camera_direction,
                transition=s.transition, narration=s.narration, onscreen_text=s.subtitle_text,
            )
            for s in draft.scenes
        ]
        placeholder_count = sum(1 for s in draft.scenes if images[s.id].provider == "placeholder")
        options = RenderOptions(
            quality=quality, transition_seconds=rt.transition_seconds,
            music_path=storage.resolve(music.relative_path) if music and music.relative_path else None,
            music_volume=rt.music_volume, font=rt.subtitle_font, font_size=rt.subtitle_font_size,
            show_onscreen_text=rt.show_onscreen_text,
            clip_workers=resolve_clip_workers(get_settings().render_clip_workers),
        )
        render = VideoRender(project_id=project_id, story_draft_id=draft.id, quality=quality,
                             status=RenderStatus.RENDERING.value, started_at=datetime.now(UTC))
        db.add(render)
        db.flush()
        render_id = render.id
        project.status = ProjectStatus.RENDERING.value
        project.status_message = f"Rendering {quality} video"
        project.progress = 0
        audit.record(db, "render.started", f"{quality} render started", project_id=project_id, actor_id=actor_id)

    work_dir = storage.media_root() / "temp" / str(project_id) / str(render_id)
    out_path = storage.project_dir("renders", project_id) / f"reel_{render_id.hex[:8]}_{quality}.mp4"
    try:
        result = VideoRenderer(work_dir).render(render_scenes, options, out_path, _Progress(project_id, render_id))
    except (RenderError, FFmpegError) as exc:
        message = getattr(exc, "message", str(exc))
        with session_scope() as db:
            db.execute(update(VideoRender).where(VideoRender.id == render_id).values(
                status=RenderStatus.FAILED.value, error=message[:4000], finished_at=datetime.now(UTC)))
        raise MediaError(f"Rendering failed: {message}", code="render_failed") from exc

    sub_dir = storage.project_dir("subtitles", project_id)
    srt_dst = sub_dir / f"reel_{render_id.hex[:8]}.srt"
    ass_dst = sub_dir / f"reel_{render_id.hex[:8]}.ass"
    shutil.copyfile(result.srt_path, srt_dst)
    shutil.copyfile(result.ass_path, ass_dst)
    manifest = {**result.manifest, "placeholder_images": placeholder_count}
    with session_scope() as db:
        for path, kind, mime in ((srt_dst, AssetType.SUBTITLE_SRT, "application/x-subrip"),
                                 (ass_dst, AssetType.SUBTITLE_ASS, "text/x-ssa")):
            db.execute(update(MediaAsset).where(MediaAsset.project_id == project_id,
                                                MediaAsset.asset_type == kind.value).values(is_active=False))
            db.add(MediaAsset(project_id=project_id, asset_type=kind.value, provider="generated",
                              status=AssetStatus.READY.value, relative_path=storage.to_relative(path),
                              mime_type=mime, size_bytes=path.stat().st_size,
                              details={"render_id": str(render_id)}))
        db.execute(update(VideoRender).where(VideoRender.id == render_id).values(
            status=RenderStatus.VALIDATING.value, relative_path=storage.to_relative(out_path),
            render_manifest=manifest, progress=97))
        duration = _elapsed(t0)
        audit.record(db, "render.completed", f"{quality} render finished ({result.total_duration:.1f}s video)",
                     project_id=project_id, actor_id=actor_id,
                     details={"render_id": str(render_id), "quality": quality, "duration_s": duration,
                              "clip_workers": options.clip_workers, "timings": result.timings})
    _log_timing("render", project_id, duration, result.timings)
    return render_id


# --------------------------------------------------------------------------- Agent 6
def step_video_qa(render_id: uuid.UUID, actor_id: uuid.UUID | None = None) -> dict:
    t0 = time.perf_counter()
    with session_scope() as db:
        render = db.get(VideoRender, render_id)
        if render is None or not render.relative_path:
            raise NotFoundError("Render not found")
        project = load_project(db, render.project_id)
        rt = load_runtime_settings(db)
        preset = QUALITY_PRESETS[render.quality]
        manifest = render.render_manifest or {}
        srt = db.execute(select(MediaAsset).where(
            MediaAsset.project_id == project.id, MediaAsset.asset_type == AssetType.SUBTITLE_SRT.value,
            MediaAsset.is_active.is_(True))).scalars().first()
        video_path = storage.resolve(render.relative_path)
        srt_path = storage.resolve(srt.relative_path) if srt and srt.relative_path else None
        expect = VideoExpectations(
            width=preset["width"], height=preset["height"], planned_duration=project.duration_seconds,
            timeline_duration=manifest.get("total_duration", project.duration_seconds),
            tolerance_seconds=rt.duration_tolerance_seconds,
        )
        project_id = project.id
        project.status_message = "Validating final video"

    report = FinalVideoQAAgent().run(video_path, expect, manifest, srt_path)
    passed = report["passed"]
    with session_scope() as db:
        render = db.get(VideoRender, render_id)
        render.status = (RenderStatus.COMPLETED if passed else RenderStatus.FAILED).value
        render.validation_passed = passed
        render.validation_report = report
        render.width, render.height = report["width"], report["height"]
        render.duration_seconds = report["duration"]
        render.video_codec, render.audio_codec = report["video_codec"], report["audio_codec"]
        render.has_audio = report["has_audio"]
        render.has_subtitles = bool(manifest.get("subtitles_burned"))
        render.file_size_bytes = video_path.stat().st_size if video_path.exists() else None
        render.progress = 100
        render.finished_at = datetime.now(UTC)
        if not passed:
            failed = [c for c in report["checks"] if c["critical"] and not c["passed"]]
            render.error = "Video QA failed: " + "; ".join(f"{c['name']} ({c['detail']})" for c in failed)
            if any(c["name"] == "duration_target" for c in failed):
                render.error += duration_overrun_hint(manifest)
        project = load_project(db, project_id)
        project.progress = 100
        if passed:
            project.status = ProjectStatus.COMPLETED.value
            project.status_message = f"Reel completed ({render.quality}, {render.duration_seconds:.1f}s)"
        else:
            project.status = ProjectStatus.FAILED.value
            project.status_message = render.error or "Video QA failed"
        duration = _elapsed(t0)
        audit.record(db, "video.validated", project.status_message, project_id=project_id, actor_id=actor_id,
                     details={"render_id": str(render_id), "passed": passed, "quality": render.quality,
                              "duration_s": duration})
    _log_timing("video_qa", project_id, duration)
    if passed:
        shutil.rmtree(storage.media_root() / "temp" / str(project_id) / str(render_id), ignore_errors=True)
    return report


def duration_overrun_hint(manifest: dict) -> str:
    """Explain which scenes pushed the video past its target length (narration longer than the slot)."""
    long = [(sc["scene_number"], sc.get("extended_by", 0.0)) for sc in manifest.get("scenes", [])
            if sc.get("extended_by", 0.0) >= 0.3]
    if not long:
        return ""
    parts = ", ".join(f"scene {n} +{e:.1f}s" for n, e in long)
    return (f". Narration is too long for its scene even at maximum speed ({parts}). "
            "Click 'Edit & re-approve', shorten that narration, then approve again.")


def render_and_validate(project_id: uuid.UUID, quality: str | None = None, actor_id: uuid.UUID | None = None) -> dict:
    render_id = step_render(project_id, quality, actor_id=actor_id)
    report = step_video_qa(render_id, actor_id=actor_id)
    return {"render_id": str(render_id), "passed": report["passed"]}


# --------------------------------------------------------------------------- side work: Facebook post copy
# Optional, after approval. Unlike the steps above it never changes project.status: the result (or the error)
# is stored on the draft (story_drafts.social_copy); runner.run_social_copy stores errors.
SOCIAL_COPY_PENDING_KEY = "pending_since"
# A marker older than this is ignored, so a job lost without cleanup never blocks the button for good
# (startup recovery also clears markers). Generous: the job may first wait for a slot behind a render.
SOCIAL_COPY_PENDING_TIMEOUT = timedelta(minutes=15)


def social_copy_pending(stored: dict | None, now: datetime | None = None) -> bool:
    """True while a social-copy job for the draft is queued or running."""
    since = (stored or {}).get(SOCIAL_COPY_PENDING_KEY)
    try:
        started = datetime.fromisoformat(since) if isinstance(since, str) else None
    except ValueError:
        started = None
    if started is None:
        return False
    if started.tzinfo is None:
        started = started.replace(tzinfo=UTC)
    return (now or datetime.now(UTC)) - started < SOCIAL_COPY_PENDING_TIMEOUT


def mark_social_copy_pending(draft: StoryDraft) -> None:
    """Called in the request's transaction. The previous copy stays visible until the new result replaces it."""
    draft.social_copy = {**(draft.social_copy or {}), SOCIAL_COPY_PENDING_KEY: datetime.now(UTC).isoformat()}


def step_social_copy(project_id: uuid.UUID, draft_id: uuid.UUID, *, actor_id: uuid.UUID | None = None) -> dict:
    """Write the Facebook post copy (title, caption, hashtags) for the approved current draft.

    Raises on failure (runner.run_social_copy stores the error on the draft); never touches project.status."""
    t0 = time.perf_counter()
    with session_scope() as db:
        project = load_project(db, project_id)
        if project.current_story_id != draft_id or not has_approval(db, project):
            raise InvalidStateError("Facebook post copy can only be written for the approved current story")
        draft = current_draft(db, project)
        rt = load_runtime_settings(db)
        story, scenes = story_dict(draft), scene_dicts(draft)

    agent = SocialCopyAgent(_llm(rt), temperature=rt.llm_temperature)
    try:
        result = agent.run(story, scenes)
    except LLMError as exc:
        with session_scope() as db:
            _log_ai(db, project_id, draft_id, agent.name, rt.llm_model, error=exc)
        raise

    copy = {**result.data.model_dump(), "generated_at": datetime.now(UTC).isoformat(),
            "model": result.model or rt.llm_model}
    with session_scope() as db:
        draft = db.get(StoryDraft, draft_id)
        if draft is None:
            raise NotFoundError("Story draft not found")
        draft.social_copy = copy  # replaces the pending marker and any earlier copy or error
        _log_ai(db, project_id, draft_id, agent.name, rt.llm_model, result=result)
        duration = _elapsed(t0)
        audit.record(db, "social_copy.generated", f"Facebook post copy written for story v{draft.version}",
                     project_id=project_id, actor_id=actor_id,
                     details={"duration_s": duration, "hashtags": len(copy["hashtags"])})
    _log_timing("social_copy", project_id, duration)
    return copy


def store_social_copy_error(project_id: uuid.UUID, draft_id: uuid.UUID, message: str, *,
                            actor_id: uuid.UUID | None = None) -> None:
    """Store a failed attempt. An earlier copy is kept next to the error (its generated_at still dates it), so a
    failed Regenerate never takes away a post the user could already paste; otherwise error + failure time."""
    with session_scope() as db:
        draft = db.get(StoryDraft, draft_id)
        if draft is not None:
            earlier = {k: v for k, v in (draft.social_copy or {}).items()
                       if k not in (SOCIAL_COPY_PENDING_KEY, "error")}
            if earlier.get("title") and earlier.get("caption"):
                draft.social_copy = {**earlier, "error": message[:2000]}
            else:
                draft.social_copy = {"error": message[:2000], "generated_at": datetime.now(UTC).isoformat()}
        audit.record(db, "social_copy.failed", f"Facebook post copy failed: {message[:400]}",
                     project_id=project_id, actor_id=actor_id)


__all__ = [
    "SOCIAL_COPY_PENDING_KEY", "TIMED_STEPS", "MediaError", "PipelineError", "RenderQuality", "current_draft",
    "has_approval", "load_project", "mark_social_copy_pending", "render_and_validate", "scene_dicts", "set_state",
    "social_copy_pending", "step_clone_draft", "step_direct_scenes", "step_generate_story", "step_media_production",
    "step_render", "step_social_copy", "step_story_qa", "step_video_qa", "store_social_copy_error", "story_dict",
]
