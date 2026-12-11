"""Project CRUD + workflow actions.

Long-running work is scheduled with FastAPI BackgroundTasks; endpoints return 202 immediately and
the client polls GET /projects/{id}/status. Every state-changing action locks the project row and
validates the current status first, so double-clicks cannot start duplicate jobs.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, File, Query, Response, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import ai_rate_limit, get_project_for_user, require_editor, require_viewer
from app.core.errors import InvalidStateError, NotFoundError
from app.database.session import get_db
from app.models import AIGenerationLog, Approval, AuditLog, Scene, StoryDraft, User, VideoRender
from app.models.enums import ApprovalDecision, ProjectStatus, RenderStatus
from app.schemas.api import (
    AuditOut,
    DecisionRequest,
    GenerationLogOut,
    JobAccepted,
    MediaRequest,
    ProjectCreate,
    ProjectDetail,
    ProjectHistory,
    ProjectList,
    ProjectStatusOut,
    ProjectTimings,
    ProjectUpdate,
    RenderRequest,
    RevisionRequest,
    SceneOut,
    SceneUpdate,
    StoryboardRequest,
    StoryOut,
    StoryUpdate,
)
from app.services import audit, pipeline, project_service, storage, uploads
from app.workflows import runner

router = APIRouter(prefix="/projects", tags=["projects"])

UPLOAD_ALLOWED = {
    ProjectStatus.AWAITING_APPROVAL.value, ProjectStatus.APPROVED.value, ProjectStatus.MEDIA_READY.value,
    ProjectStatus.COMPLETED.value, ProjectStatus.FAILED.value,
}


def _accepted(project_id: uuid.UUID, new_status: str, message: str) -> JobAccepted:
    return JobAccepted(project_id=project_id, status=new_status, message=message)


def _require(project, allowed: set[str], action: str) -> None:  # noqa: ANN001
    if project.status not in allowed:
        raise InvalidStateError(f"Cannot {action} while project is '{project.status}'")


def _require_idle(db: Session, project, action: str) -> None:  # noqa: ANN001
    """Refuse manual jobs while the LangGraph run is still executing (e.g. between media and render)."""
    if project_service.workflow_running(db, project):
        raise InvalidStateError(f"Cannot {action} while the workflow is still running")


# --------------------------------------------------------------------------- CRUD
@router.post("", response_model=ProjectDetail, status_code=status.HTTP_201_CREATED)
def create_project(body: ProjectCreate, db: Session = Depends(get_db), user: User = Depends(require_editor)):
    project = project_service.create_project(db, body, user)
    db.commit()
    return project_service.build_detail(db, project, user)


@router.get("", response_model=ProjectList)
def list_projects(
    db: Session = Depends(get_db),
    user: User = Depends(require_viewer),
    status_filter: str | None = Query(default=None, alias="status", max_length=32),
    q: str | None = Query(default=None, max_length=200),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
):
    items, total = project_service.list_projects(db, user, status=status_filter, q=q, page=page, page_size=page_size)
    return ProjectList(items=items, total=total, page=page, page_size=page_size)


@router.get("/{project_id}", response_model=ProjectDetail)
def get_project(project_id: uuid.UUID, db: Session = Depends(get_db), user: User = Depends(require_viewer)):
    return project_service.build_detail(db, get_project_for_user(project_id, db, user), user)


@router.patch("/{project_id}", response_model=ProjectDetail)
def update_project(project_id: uuid.UUID, body: ProjectUpdate, db: Session = Depends(get_db),
                   user: User = Depends(require_editor)):
    project = get_project_for_user(project_id, db, user, lock=True)
    _require(project, {ProjectStatus.DRAFT.value, ProjectStatus.REJECTED.value}, "edit the project brief")
    changes = body.model_dump(exclude_none=True)
    for k, v in changes.items():
        setattr(project, k, v.strip() if isinstance(v, str) else v)
    audit.record(db, "project.updated", f"Brief updated: {', '.join(changes) or 'nothing'}", actor_id=user.id,
                 project_id=project.id)
    db.commit()
    return project_service.build_detail(db, project, user)


@router.post("/{project_id}/duplicate", response_model=ProjectDetail, status_code=201)
def duplicate_project(project_id: uuid.UUID, include_story: bool = Query(default=True),
                      db: Session = Depends(get_db), user: User = Depends(require_editor)):
    source = get_project_for_user(project_id, db, user)
    copy, draft_id = project_service.duplicate_project(db, source, user, include_story)
    db.commit()
    if draft_id is not None:
        runner.ensure_pending_approval(copy.id, user.id)
        db.refresh(copy)
    return project_service.build_detail(db, copy, user)


# --------------------------------------------------------------------------- status & history
@router.get("/{project_id}/status", response_model=ProjectStatusOut)
def project_status(project_id: uuid.UUID, db: Session = Depends(get_db), user: User = Depends(require_viewer)):
    return project_service.build_status(db, get_project_for_user(project_id, db, user), user)


@router.get("/{project_id}/history", response_model=ProjectHistory)
def project_history(project_id: uuid.UUID, db: Session = Depends(get_db), user: User = Depends(require_viewer)):
    project = get_project_for_user(project_id, db, user)
    logs = db.execute(select(AIGenerationLog).where(AIGenerationLog.project_id == project.id)
                      .order_by(AIGenerationLog.created_at.desc()).limit(200)).scalars()
    audits = db.execute(select(AuditLog).where(AuditLog.project_id == project.id)
                        .order_by(AuditLog.created_at.desc()).limit(300)).unique().scalars()
    versions = db.execute(select(StoryDraft).where(StoryDraft.project_id == project.id)
                          .order_by(StoryDraft.version.desc())).scalars()
    return ProjectHistory(
        generation_logs=[GenerationLogOut.model_validate(x) for x in logs],
        audit=[AuditOut(id=a.id, project_id=a.project_id, action=a.action, message=a.message,
                        actor_email=a.actor.email if a.actor else None, created_at=a.created_at,
                        duration_s=(a.details or {}).get("duration_s")) for a in audits],
        approvals=project_service.approval_history(db, project.id),
        story_versions=[{"id": str(v.id), "version": v.version, "title": v.title, "source": v.source,
                         "qa_passed": v.qa_passed, "revision_feedback": v.revision_feedback,
                         "created_at": v.created_at.isoformat(), "is_current": v.id == project.current_story_id}
                        for v in versions],
    )


@router.get("/{project_id}/timings", response_model=ProjectTimings)
def project_timings(project_id: uuid.UUID, db: Session = Depends(get_db), user: User = Depends(require_viewer)):
    """Seconds spent in the most recent run of each pipeline step, with per-scene / render sub-timings."""
    return project_service.step_timings(db, get_project_for_user(project_id, db, user))


# --------------------------------------------------------------------------- Agent 1-3 (workflow start)
@router.post("/{project_id}/generate-story", response_model=JobAccepted, status_code=202)
def generate_story(project_id: uuid.UUID, background: BackgroundTasks, db: Session = Depends(get_db),
                   user: User = Depends(ai_rate_limit)):
    project = get_project_for_user(project_id, db, user, lock=True)
    allowed = {ProjectStatus.DRAFT.value, ProjectStatus.REJECTED.value}
    if project.status == ProjectStatus.FAILED.value and project.current_story_id is None:
        allowed.add(ProjectStatus.FAILED.value)
    _require(project, allowed, "generate a story")
    project.status = ProjectStatus.GENERATING_STORY.value
    project.status_message = "Starting story generation"
    project.progress = 5
    thread_id = runner.new_thread(db, project)
    audit.record(db, "workflow.started", "Story workflow started", actor_id=user.id, project_id=project.id,
                 details={"thread_id": thread_id})
    db.commit()
    background.add_task(runner.run_graph, project.id, thread_id, runner.initial_payload(project.id, user.id))
    return _accepted(project.id, project.status, "Story generation started (story -> 7 scenes -> QA -> approval)")


@router.post("/{project_id}/generate-storyboard", response_model=JobAccepted, status_code=202)
def regenerate_storyboard(project_id: uuid.UUID, body: StoryboardRequest, background: BackgroundTasks,
                          db: Session = Depends(get_db), user: User = Depends(ai_rate_limit)):
    project = get_project_for_user(project_id, db, user, lock=True)
    _require(project, {ProjectStatus.AWAITING_APPROVAL.value}, "regenerate the storyboard")
    draft_id = project.current_story_id
    project.status = ProjectStatus.GENERATING_STORY.value
    project.status_message = "Regenerating storyboard from the current story"
    audit.record(db, "storyboard.regenerate", "Storyboard regeneration requested", actor_id=user.id,
                 project_id=project.id)
    db.commit()
    background.add_task(runner.run_job, project.id, runner.run_storyboard_regeneration, project.id, draft_id,
                        body.feedback, user.id)
    return _accepted(project.id, project.status, "Storyboard regeneration started")


@router.post("/{project_id}/qa", response_model=JobAccepted, status_code=202)
def run_qa(project_id: uuid.UUID, background: BackgroundTasks, db: Session = Depends(get_db),
           user: User = Depends(ai_rate_limit)):
    project = get_project_for_user(project_id, db, user, lock=True)
    _require(project, {ProjectStatus.AWAITING_APPROVAL.value}, "run QA")
    draft_id = project.current_story_id
    project.status = ProjectStatus.GENERATING_STORY.value
    project.status_message = "Running quality check"
    db.commit()
    background.add_task(runner.run_job, project.id, runner.run_qa_only, project.id, draft_id, user.id)
    return _accepted(project.id, project.status, "Quality check started")


# --------------------------------------------------------------------------- human edits
@router.patch("/{project_id}/story", response_model=StoryOut)
def edit_story(project_id: uuid.UUID, body: StoryUpdate, db: Session = Depends(get_db),
               user: User = Depends(require_editor)):
    project = get_project_for_user(project_id, db, user, lock=True)
    draft = project_service.update_story(db, project, body, user)
    db.commit()
    return StoryOut.model_validate(draft)


@router.patch("/{project_id}/scenes/{scene_id}", response_model=SceneOut)
def edit_scene(project_id: uuid.UUID, scene_id: uuid.UUID, body: SceneUpdate, db: Session = Depends(get_db),
               user: User = Depends(require_editor)):
    project = get_project_for_user(project_id, db, user, lock=True)
    scene = project_service.update_scene(db, project, scene_id, body, user)
    db.commit()
    return SceneOut.model_validate(scene)


# --------------------------------------------------------------------------- Agent 4: human approval
def _decide(project_id: uuid.UUID, decision: ApprovalDecision, feedback: str, user: User, db: Session,
            background: BackgroundTasks, target: str | None = None) -> JobAccepted:
    project = get_project_for_user(project_id, db, user)
    _require(project, {ProjectStatus.AWAITING_APPROVAL.value}, f"record decision '{decision.value}'")
    draft = pipeline.current_draft(db, project)
    if decision == ApprovalDecision.APPROVED and len(draft.scenes) != 7:
        raise InvalidStateError("The storyboard must contain exactly 7 scenes before approval")
    db.rollback()  # end the read transaction before the workflow helper opens its own sessions

    thread_id = runner.ensure_pending_approval(project_id, user.id)

    project = get_project_for_user(project_id, db, user, lock=True)
    _require(project, {ProjectStatus.AWAITING_APPROVAL.value}, f"record decision '{decision.value}'")
    db.add(Approval(project_id=project.id, story_draft_id=project.current_story_id, decision=decision.value,
                    feedback=feedback.strip(), decided_by_id=user.id))
    next_status = {
        ApprovalDecision.APPROVED: ProjectStatus.APPROVED,
        ApprovalDecision.REJECTED: ProjectStatus.REJECTED,
        ApprovalDecision.REVISION_REQUESTED: ProjectStatus.REVISING,
    }[decision]
    messages = {
        ApprovalDecision.APPROVED: "Approved. Media production will start shortly.",
        ApprovalDecision.REJECTED: "Rejected by reviewer.",
        ApprovalDecision.REVISION_REQUESTED: f"Revision requested ({target or 'story'}).",
    }
    project.status = next_status.value
    project.status_message = messages[decision]
    project.progress = 0
    audit.record(db, f"approval.{decision.value}", messages[decision], actor_id=user.id, project_id=project.id,
                 details={"feedback": feedback[:500], "story_draft_id": str(project.current_story_id),
                          "target": target})
    db.commit()
    background.add_task(runner.run_graph, project.id, thread_id,
                        runner.resume_payload(decision.value, feedback, user.id, target))
    return _accepted(project.id, project.status, messages[decision])


@router.post("/{project_id}/approve", response_model=JobAccepted, status_code=202)
def approve(project_id: uuid.UUID, body: DecisionRequest, background: BackgroundTasks,
            db: Session = Depends(get_db), user: User = Depends(require_editor)):
    return _decide(project_id, ApprovalDecision.APPROVED, body.feedback, user, db, background)


@router.post("/{project_id}/reject", response_model=JobAccepted, status_code=202)
def reject(project_id: uuid.UUID, body: DecisionRequest, background: BackgroundTasks,
           db: Session = Depends(get_db), user: User = Depends(require_editor)):
    return _decide(project_id, ApprovalDecision.REJECTED, body.feedback, user, db, background)


@router.post("/{project_id}/request-revision", response_model=JobAccepted, status_code=202)
def request_revision(project_id: uuid.UUID, body: RevisionRequest, background: BackgroundTasks,
                     db: Session = Depends(get_db), user: User = Depends(ai_rate_limit)):
    return _decide(project_id, ApprovalDecision.REVISION_REQUESTED, body.feedback, user, db, background, body.target)


@router.post("/{project_id}/reopen", response_model=JobAccepted)
def reopen_for_edits(project_id: uuid.UUID, db: Session = Depends(get_db), user: User = Depends(require_editor)):
    """Approved story -> new editable version awaiting a fresh approval (e.g. after Video QA failed)."""
    project = get_project_for_user(project_id, db, user, lock=True)
    project_service.reopen_for_edits(db, project, user)
    db.commit()
    return _accepted(project.id, project.status, project.status_message)


# --------------------------------------------------------------------------- Agent 5/6: media & render
@router.post("/{project_id}/generate-media", response_model=JobAccepted, status_code=202)
def generate_media(project_id: uuid.UUID, body: MediaRequest, background: BackgroundTasks,
                   db: Session = Depends(get_db), user: User = Depends(require_editor)):
    project = get_project_for_user(project_id, db, user, lock=True)
    _require(project, {ProjectStatus.MEDIA_READY.value, ProjectStatus.COMPLETED.value, ProjectStatus.FAILED.value},
             "generate media")
    _require_idle(db, project, "generate media")
    if not pipeline.has_approval(db, project):
        raise InvalidStateError("Human approval of the current story is required before media generation")
    project.status = ProjectStatus.GENERATING_MEDIA.value
    project.status_message = "Media generation queued"
    project.progress = 0
    db.commit()
    if body.render_after:
        background.add_task(runner.run_job, project.id, runner.run_media_and_render, project.id, user.id,
                            body.quality, body.regenerate_images, body.regenerate_voice)
    else:
        background.add_task(runner.run_job, project.id, pipeline.step_media_production, project.id, actor_id=user.id,
                            regenerate_images=body.regenerate_images, regenerate_voice=body.regenerate_voice)
    return _accepted(project.id, project.status, "Media generation started")


@router.post("/{project_id}/render", response_model=JobAccepted, status_code=202)
def render(project_id: uuid.UUID, body: RenderRequest, background: BackgroundTasks,
           db: Session = Depends(get_db), user: User = Depends(require_editor)):
    project = get_project_for_user(project_id, db, user, lock=True)
    _require(project, {ProjectStatus.MEDIA_READY.value, ProjectStatus.COMPLETED.value, ProjectStatus.FAILED.value},
             "render")
    _require_idle(db, project, "render")
    if not pipeline.has_approval(db, project):
        raise InvalidStateError("Human approval of the current story is required before rendering")
    progress = project_service.media_progress(db, project, pipeline.current_draft(db, project))
    if not progress or progress.images_ready < progress.scenes_total or progress.voices_ready < progress.scenes_total:
        raise InvalidStateError("All scene images and voice tracks must be ready before rendering")
    project.status = ProjectStatus.RENDERING.value
    project.status_message = f"Render queued ({body.quality or 'default'} quality)"
    project.progress = 0
    db.commit()
    background.add_task(runner.run_job, project.id, pipeline.render_and_validate, project.id, body.quality, user.id)
    return _accepted(project.id, project.status, "Rendering started")


@router.post("/{project_id}/retry", response_model=JobAccepted, status_code=202)
def retry(project_id: uuid.UUID, background: BackgroundTasks, db: Session = Depends(get_db),
          user: User = Depends(ai_rate_limit)):
    project = get_project_for_user(project_id, db, user)
    _require(project, {ProjectStatus.FAILED.value}, "retry")
    db.rollback()
    plan, thread_id = runner.retry_plan(project_id)
    if plan == "rearm":
        runner.ensure_pending_approval(project_id, user.id)
        return _accepted(project_id, ProjectStatus.AWAITING_APPROVAL.value, "Approval checkpoint restored")

    project = get_project_for_user(project_id, db, user, lock=True)
    _require(project, {ProjectStatus.FAILED.value}, "retry")
    if plan == "resume_approved":  # crashed after the decision was stored but before the graph resumed
        project.status = ProjectStatus.APPROVED.value
        project.status_message = "Resuming approved workflow"
        db.commit()
        background.add_task(runner.run_graph, project.id, thread_id, runner.resume_payload("approved", "", user.id))
        return _accepted(project.id, project.status, project.status_message)
    if plan == "restore":
        project.status = ProjectStatus.AWAITING_APPROVAL.value
        project.status_message = "Restored: waiting for human review"
        db.commit()
        return _accepted(project.id, project.status, project.status_message)
    approved = pipeline.has_approval(db, project)
    if plan == "resume":
        project.status = (ProjectStatus.GENERATING_MEDIA if approved else ProjectStatus.GENERATING_STORY).value
        project.status_message = "Resuming workflow from the last checkpoint"
        db.commit()
        background.add_task(runner.run_graph, project.id, thread_id, None)
    elif plan == "media":
        project.status = ProjectStatus.GENERATING_MEDIA.value
        project.status_message = "Retrying media production and rendering"
        db.commit()
        background.add_task(runner.run_job, project.id, runner.run_media_and_render, project.id, user.id)
    else:  # restart
        project.status = ProjectStatus.GENERATING_STORY.value
        project.status_message = "Restarting the story workflow"
        new_thread = runner.new_thread(db, project)
        db.commit()
        background.add_task(runner.run_graph, project.id, new_thread, runner.initial_payload(project.id, user.id))
    audit.record(db, "workflow.retry", f"Retry ({plan})", actor_id=user.id, project_id=project.id)
    db.commit()
    return _accepted(project.id, project.status, project.status_message)


# --------------------------------------------------------------------------- side work: Facebook post copy
@router.post("/{project_id}/social-copy", response_model=JobAccepted, status_code=202)
def generate_social_copy(project_id: uuid.UUID, background: BackgroundTasks, db: Session = Depends(get_db),
                         user: User = Depends(ai_rate_limit)):
    """Bangla title, caption and hashtags for the Facebook post of the approved story (story.social_copy).

    Side work: project.status is never changed, also not when the LLM fails (the error is stored on the draft),
    so it is accepted in any state once the current story is approved, even while media or a render runs."""
    project = get_project_for_user(project_id, db, user, lock=True)
    if not pipeline.has_approval(db, project):
        raise InvalidStateError("Facebook post copy can be written only after the current story is approved")
    draft = pipeline.current_draft(db, project)
    if pipeline.social_copy_pending(draft.social_copy):
        raise InvalidStateError("Facebook post copy is already being written")
    pipeline.mark_social_copy_pending(draft)
    db.commit()
    background.add_task(runner.run_social_copy, project.id, draft.id, user.id)
    return _accepted(project.id, project.status, "Facebook post copy generation started")


# --------------------------------------------------------------------------- uploads
@router.post("/{project_id}/scenes/{scene_id}/image", response_model=SceneOut, status_code=201)
async def upload_scene_image(project_id: uuid.UUID, scene_id: uuid.UUID, file: UploadFile = File(...),
                             db: Session = Depends(get_db), user: User = Depends(require_editor)):
    data = await file.read()
    project = get_project_for_user(project_id, db, user, lock=True)
    _require(project, UPLOAD_ALLOWED, "upload images")
    _require_idle(db, project, "upload images")
    scene = db.get(Scene, scene_id)
    if scene is None or scene.story_draft_id != project.current_story_id:
        raise NotFoundError("Scene not found in the current story")
    asset = uploads.save_scene_image(db, project, scene, data, file.filename or "", user.id)
    db.commit()
    out = SceneOut.model_validate(scene)
    out.image_url = project_service.media_url(user.id, "asset", asset.id)
    out.image_provider = asset.provider
    return out


@router.post("/{project_id}/music", status_code=201)
async def upload_music(project_id: uuid.UUID, file: UploadFile = File(...), db: Session = Depends(get_db),
                       user: User = Depends(require_editor)) -> dict:
    data = await file.read()
    project = get_project_for_user(project_id, db, user, lock=True)
    _require(project, UPLOAD_ALLOWED, "upload music")
    _require_idle(db, project, "upload music")
    asset = uploads.save_music(db, project, data, file.filename or "", user.id)
    db.commit()
    return {"id": str(asset.id), "duration_seconds": asset.duration_seconds,
            "original_name": asset.details.get("original_name")}


@router.delete("/{project_id}/music", status_code=204)
def delete_music(project_id: uuid.UUID, db: Session = Depends(get_db),
                 user: User = Depends(require_editor)) -> Response:
    project = get_project_for_user(project_id, db, user, lock=True)
    _require(project, UPLOAD_ALLOWED, "remove music")
    uploads.remove_music(db, project, user.id)
    db.commit()
    return Response(status_code=204)


# --------------------------------------------------------------------------- download
@router.get("/{project_id}/download", summary="Download the latest validated reel (MP4)")
def download(project_id: uuid.UUID, quality: str | None = Query(default=None, pattern="^(preview|final)$"),
             db: Session = Depends(get_db), user: User = Depends(require_viewer)):
    project = get_project_for_user(project_id, db, user)
    stmt = select(VideoRender).where(VideoRender.project_id == project.id,
                                     VideoRender.status == RenderStatus.COMPLETED.value,
                                     VideoRender.validation_passed.is_(True))
    if quality:
        stmt = stmt.where(VideoRender.quality == quality)
    render = db.execute(stmt.order_by(VideoRender.created_at.desc()).limit(1)).scalar_one_or_none()
    if render is None or not render.relative_path:
        raise NotFoundError("No validated video is available for download yet")
    path = storage.resolve(render.relative_path)
    if not path.exists():
        raise NotFoundError("Video file is missing on disk")
    safe_title = "".join(ch for ch in project.title if ch.isascii() and (ch.isalnum() or ch in " -_")).strip() or "reel"
    return FileResponse(path, media_type="video/mp4", filename=f"{safe_title[:60]}_{render.quality}.mp4")
