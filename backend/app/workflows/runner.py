"""Starting, resuming and recovering workflow runs + generic background jobs."""

from __future__ import annotations

import logging
import threading
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from langgraph.types import Command
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.errors import AppError, InvalidStateError
from app.database.session import session_scope
from app.models import Project, StoryDraft, VideoRender, WorkflowCheckpoint
from app.models.enums import RUNNING_STATUSES, ProjectStatus, RenderStatus, WorkflowStatus
from app.services import audit, pipeline
from app.services.llm.ollama_client import LLMError
from app.workflows.checkpointer import get_graph

logger = logging.getLogger(__name__)

# CPU-heavy jobs (TTS, ffmpeg) - keep concurrency low on a 16 GB laptop.
_job_slots = threading.BoundedSemaphore(2)


def config_for(thread_id: str) -> dict:
    return {"configurable": {"thread_id": thread_id}}


def friendly_error(exc: BaseException) -> str:
    if isinstance(exc, LLMError | pipeline.PipelineError | AppError):
        return exc.message
    return f"Unexpected error ({type(exc).__name__}). See server log for details."


def _mark_failed(project_id: uuid.UUID, message: str, thread_id: str | None = None) -> None:
    with session_scope() as db:
        db.execute(update(Project).where(Project.id == project_id).values(
            status=ProjectStatus.FAILED.value, status_message=message[:2000]))
        if thread_id:
            db.execute(update(WorkflowCheckpoint).where(WorkflowCheckpoint.thread_id == thread_id).values(
                status=WorkflowStatus.FAILED.value, last_error=message[:4000]))
        audit.record(db, "job.failed", message[:500], project_id=project_id)


# --------------------------------------------------------------------------- graph runs
def new_thread(db: Session, project: Project) -> str:
    """Register a new workflow thread for the project inside the caller's transaction."""
    thread_id = f"{project.id}:{uuid.uuid4().hex[:10]}"
    if project.workflow_thread_id:
        db.execute(update(WorkflowCheckpoint)
                   .where(WorkflowCheckpoint.thread_id == project.workflow_thread_id,
                          WorkflowCheckpoint.status.in_([WorkflowStatus.RUNNING.value,
                                                         WorkflowStatus.AWAITING_APPROVAL.value,
                                                         WorkflowStatus.FAILED.value,
                                                         WorkflowStatus.INTERRUPTED.value]))
                   .values(status=WorkflowStatus.CANCELLED.value))
    project.workflow_thread_id = thread_id
    db.add(WorkflowCheckpoint(project_id=project.id, thread_id=thread_id, status=WorkflowStatus.RUNNING.value,
                              current_node="start"))
    db.flush()
    return thread_id


def snapshot(thread_id: str):  # noqa: ANN201
    return get_graph().get_state(config_for(thread_id))


def has_pending_approval(thread_id: str | None) -> bool:
    if not thread_id:
        return False
    snap = snapshot(thread_id)
    return bool(snap.interrupts)


def run_graph(project_id: uuid.UUID, thread_id: str, payload: Any) -> None:
    """Execute (or continue) the graph until it finishes or pauses. Runs in a background thread."""
    graph = get_graph()
    cfg = config_for(thread_id)
    with _job_slots:
        try:
            graph.invoke(payload, cfg)
        except Exception as exc:  # every failure must land in the DB
            logger.exception("Workflow %s failed", thread_id)
            _mark_failed(project_id, friendly_error(exc), thread_id)
            return
    snap = graph.get_state(cfg)
    with session_scope() as db:
        wf = db.execute(
            select(WorkflowCheckpoint).where(WorkflowCheckpoint.thread_id == thread_id)
        ).scalar_one_or_none()
        if wf is not None:
            if snap.interrupts:
                wf.status = WorkflowStatus.AWAITING_APPROVAL.value
            elif not snap.next:
                wf.status = WorkflowStatus.COMPLETED.value
                wf.current_node = "end"


def initial_payload(project_id: uuid.UUID, actor_id: uuid.UUID | None) -> dict:
    return {"project_id": str(project_id), "actor_id": str(actor_id) if actor_id else None, "auto_revisions": 0}


def resume_payload(decision: str, feedback: str, actor_id: uuid.UUID | None, target: str | None = None) -> Command:
    return Command(resume={"decision": decision, "feedback": feedback, "actor_id": str(actor_id) if actor_id else None,
                           "target": target})


def ensure_pending_approval(project_id: uuid.UUID, actor_id: uuid.UUID | None) -> str:
    """Return a thread that is paused at human_approval for the project's current draft.

    Normally that is the project's existing thread. If it can no longer accept a decision (checkpoint
    lost, duplicated project, failed manual step) a fresh thread is positioned right after QA and run
    until it pauses at the approval interrupt (fast: no LLM calls are involved)."""
    with session_scope() as db:
        project = pipeline.load_project(db, project_id)
        thread_id = project.workflow_thread_id
        draft_id = project.current_story_id
    if draft_id is None:
        raise InvalidStateError("Project has no story to approve")
    if thread_id and has_pending_approval(thread_id):
        return thread_id
    with session_scope() as db:
        project = pipeline.load_project(db, project_id, lock=True)
        thread_id = new_thread(db, project)
    graph = get_graph()
    cfg = config_for(thread_id)
    graph.update_state(cfg, {**initial_payload(project_id, actor_id), "story_draft_id": str(draft_id),
                             "qa_passed": True}, as_node="story_qa")
    graph.invoke(None, cfg)
    if not graph.get_state(cfg).interrupts:
        raise InvalidStateError("Could not re-arm the approval checkpoint")
    with session_scope() as db:
        audit.record(db, "workflow.rearmed", "Approval checkpoint re-created on a new workflow thread",
                     project_id=project_id, actor_id=actor_id)
    return thread_id


def retry_plan(project_id: uuid.UUID) -> tuple[str, str | None]:
    """Decide how to retry a failed project: ('resume', thread) | ('restore', thread) | ('media', None) |
    ('render', None) | ('rearm', None) | ('restart', None)."""
    with session_scope() as db:
        project = pipeline.load_project(db, project_id)
        if project.status != ProjectStatus.FAILED.value:
            raise InvalidStateError("Only failed projects can be retried")
        thread_id = project.workflow_thread_id
        has_story = project.current_story_id is not None
        approved = pipeline.has_approval(db, project)
        scenes_ok = has_story and len(pipeline.current_draft(db, project).scenes) == 7
    if thread_id:
        snap = snapshot(thread_id)
        if snap.interrupts:
            return ("resume_approved" if approved else "restore"), thread_id
        if snap.next:
            return "resume", thread_id
    if not has_story:
        return "restart", None
    if approved:
        return "media", None
    if scenes_ok:
        return "rearm", None
    return "restart", None


# --------------------------------------------------------------------------- generic jobs
def run_job(project_id: uuid.UUID, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> None:
    """Run a manual pipeline action in the background; failures are recorded on the project."""
    with _job_slots:
        try:
            fn(*args, **kwargs)
        except Exception as exc:
            logger.exception("Background job %s failed", getattr(fn, "__name__", fn))
            _mark_failed(project_id, friendly_error(exc))


def run_storyboard_regeneration(project_id: uuid.UUID, draft_id: uuid.UUID, feedback: str | None,
                                actor_id: uuid.UUID | None) -> None:
    pipeline.step_direct_scenes(project_id, draft_id, feedback=feedback, actor_id=actor_id)
    pipeline.step_story_qa(project_id, draft_id, actor_id=actor_id)
    pipeline.set_state(project_id, ProjectStatus.AWAITING_APPROVAL, "Storyboard regenerated; awaiting approval", 100)


def run_qa_only(project_id: uuid.UUID, draft_id: uuid.UUID, actor_id: uuid.UUID | None) -> None:
    pipeline.step_story_qa(project_id, draft_id, actor_id=actor_id)
    pipeline.set_state(project_id, ProjectStatus.AWAITING_APPROVAL, "Quality check finished; awaiting approval", 100)


def run_social_copy(project_id: uuid.UUID, draft_id: uuid.UUID, actor_id: uuid.UUID | None) -> None:
    """Side work (Facebook post copy) in a job slot. Unlike run_job, a failure never reaches _mark_failed: the
    project's status and its video are untouched; the error is stored on the draft for the UI instead."""
    with _job_slots:
        try:
            pipeline.step_social_copy(project_id, draft_id, actor_id=actor_id)
        except Exception as exc:  # every outcome must land on the draft, or the UI would wait for nothing
            if isinstance(exc, LLMError | AppError):
                logger.warning("Social copy for project %s failed: %s", project_id, exc.message)
            else:
                logger.exception("Social copy for project %s failed", project_id)
            pipeline.store_social_copy_error(project_id, draft_id, friendly_error(exc), actor_id=actor_id)


def run_media_and_render(project_id: uuid.UUID, actor_id: uuid.UUID | None, quality: str | None = None,
                         regenerate_images: bool = False, regenerate_voice: bool = False) -> None:
    pipeline.step_media_production(project_id, actor_id=actor_id, regenerate_images=regenerate_images,
                                   regenerate_voice=regenerate_voice)
    pipeline.render_and_validate(project_id, quality, actor_id=actor_id)


# --------------------------------------------------------------------------- startup recovery
def recover_interrupted_jobs() -> int:
    """Called on startup: anything 'running' was killed by the restart. Pending approvals are untouched
    (they live in the LangGraph checkpoint and can be resumed at any time)."""
    with session_scope() as db:
        stuck = db.execute(
            select(Project).where(Project.status.in_([s.value for s in RUNNING_STATUSES]))
        ).scalars().all()
        for project in stuck:
            project.status = ProjectStatus.FAILED.value
            project.status_message = "The server restarted while this job was running. Use Retry to continue."
            audit.record(db, "job.interrupted", project.status_message, project_id=project.id)
        db.execute(update(WorkflowCheckpoint).where(WorkflowCheckpoint.status == WorkflowStatus.RUNNING.value)
                   .values(status=WorkflowStatus.INTERRUPTED.value))
        db.execute(update(VideoRender).where(VideoRender.status.in_([RenderStatus.RENDERING.value,
                                                                     RenderStatus.VALIDATING.value,
                                                                     RenderStatus.QUEUED.value]))
                   .values(status=RenderStatus.FAILED.value, error="Interrupted by server restart"))
        # Side work (Facebook post copy) has no project status: drop its pending marker so the UI stops waiting.
        key = pipeline.SOCIAL_COPY_PENDING_KEY
        for draft in db.execute(select(StoryDraft).where(StoryDraft.social_copy.has_key(key))).scalars():
            kept = {k: v for k, v in draft.social_copy.items() if k != key}
            draft.social_copy = kept or {"error": "The server restarted while the post was being written. "
                                                  "Generate it again.", "generated_at": datetime.now(UTC).isoformat()}
        return len(stuck)
