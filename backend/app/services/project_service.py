"""Project CRUD, detail assembly and the UI action state machine."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import func, inspect, or_, select
from sqlalchemy.orm import Session

from app.core.errors import InvalidStateError
from app.core.security import create_media_token
from app.models import (
    Approval,
    AuditLog,
    MediaAsset,
    Project,
    Scene,
    StoryDraft,
    User,
    VideoRender,
    VoiceAsset,
    WorkflowCheckpoint,
)
from app.models.enums import AssetStatus, AssetType, ProjectStatus, RenderStatus, UserRole
from app.schemas.api import (
    ApprovalOut,
    MediaProgress,
    ProjectCreate,
    ProjectDetail,
    ProjectStatusOut,
    ProjectSummary,
    ProjectTimings,
    RenderOut,
    SceneOut,
    SceneUpdate,
    SocialCopyOut,
    StepTiming,
    StoryOut,
    StoryUpdate,
)
from app.services import audit
from app.services.bangla import bengali_ratio
from app.services.pipeline import SCENE_FIELDS, STORY_FIELDS, TIMED_STEPS, has_approval, social_copy_pending

API_PREFIX = "/api/v1"


def media_url(user_id: uuid.UUID, kind: str, item_id: uuid.UUID, download: bool = False) -> str:
    token = create_media_token(user_id, f"{kind}:{item_id}")
    suffix = "&download=1" if download else ""
    return f"{API_PREFIX}/media/{kind}/{item_id}?token={token}{suffix}"


# --------------------------------------------------------------------------- create / list
def create_project(db: Session, data: ProjectCreate, user: User) -> Project:
    project = Project(owner_id=user.id, **data.model_dump(), status=ProjectStatus.DRAFT.value,
                      status_message="Project created. Generate a story to begin.")
    db.add(project)
    db.flush()
    audit.record(db, "project.created", f"Project '{project.title}' created", actor_id=user.id, project_id=project.id)
    return project


def list_projects(db: Session, user: User, *, status: str | None, q: str | None, page: int,
                  page_size: int) -> tuple[list[ProjectSummary], int]:
    stmt = select(Project, StoryDraft.title).outerjoin(StoryDraft, StoryDraft.id == Project.current_story_id)
    count_stmt = select(func.count(Project.id))
    filters = []
    if user.role != UserRole.ADMIN.value:
        filters.append(Project.owner_id == user.id)
    if status:
        filters.append(Project.status == status)
    if q:
        like = f"%{q.strip()}%"
        filters.append(or_(Project.title.ilike(like), Project.topic.ilike(like)))
    for f in filters:
        stmt, count_stmt = stmt.where(f), count_stmt.where(f)
    total = db.execute(count_stmt).scalar_one()
    rows = db.execute(
        stmt.order_by(Project.updated_at.desc()).offset((page - 1) * page_size).limit(page_size)
    ).unique().all()
    items = [summary(p, story_title) for p, story_title in rows]
    return items, total


def summary(project: Project, story_title: str | None = None) -> ProjectSummary:
    return ProjectSummary(
        id=project.id, title=project.title, topic=project.topic, category=project.category, status=project.status,
        status_message=project.status_message, progress=project.progress, duration_seconds=project.duration_seconds,
        language=project.language, created_at=project.created_at, updated_at=project.updated_at,
        owner_email=project.owner.email if project.owner else None, story_title=story_title,
        duplicated_from_id=project.duplicated_from_id,
    )


# --------------------------------------------------------------------------- detail
def _active_assets(db: Session, project_id: uuid.UUID) -> tuple[dict, dict, list[MediaAsset]]:
    assets = db.execute(select(MediaAsset).where(MediaAsset.project_id == project_id, MediaAsset.is_active.is_(True),
                                                 MediaAsset.status == AssetStatus.READY.value)).scalars().all()
    images = {a.scene_id: a for a in assets if a.asset_type == AssetType.IMAGE.value}
    voices = {v.scene_id: v for v in db.execute(select(VoiceAsset).where(
        VoiceAsset.project_id == project_id, VoiceAsset.is_active.is_(True),
        VoiceAsset.status == AssetStatus.READY.value)).scalars()}
    return images, voices, list(assets)


def media_progress(db: Session, project: Project, draft: StoryDraft | None) -> MediaProgress | None:
    if draft is None:
        return None
    images, voices, assets = _active_assets(db, project.id)
    scene_ids = {s.id for s in draft.scenes}
    music = next((a for a in assets if a.asset_type == AssetType.MUSIC.value), None)
    return MediaProgress(
        scenes_total=len(scene_ids),
        images_ready=sum(1 for sid in scene_ids if sid in images),
        voices_ready=sum(1 for sid in scene_ids if sid in voices),
        subtitles_ready=any(a.asset_type == AssetType.SUBTITLE_SRT.value for a in assets),
        music_attached=music is not None,
        music_name=(music.details or {}).get("original_name") if music else None,
        placeholder_images=sum(1 for sid in scene_ids if sid in images and images[sid].provider == "placeholder"),
    )


def render_out(render: VideoRender, user: User, srt: MediaAsset | None = None) -> RenderOut:
    out = RenderOut.model_validate(render)
    out.placeholder_images = (render.render_manifest or {}).get("placeholder_images")
    if render.relative_path and render.status in (RenderStatus.COMPLETED.value, RenderStatus.FAILED.value) \
            and render.validation_report is not None:
        out.video_url = media_url(user.id, "render", render.id)
        out.download_url = media_url(user.id, "render", render.id, download=True)
    if srt is not None and (srt.details or {}).get("render_id") == str(render.id):
        out.srt_url = media_url(user.id, "asset", srt.id, download=True)
    return out


def workflow_running(db: Session, project: Project) -> bool:
    """True while a LangGraph run for the project's current thread is executing nodes."""
    if not project.workflow_thread_id:
        return False
    status = db.execute(select(WorkflowCheckpoint.status).where(
        WorkflowCheckpoint.thread_id == project.workflow_thread_id)).scalar_one_or_none()
    return status == "running"


# After approval the story is frozen. These states may reopen it as a new, unapproved version.
REOPEN_ALLOWED = frozenset({ProjectStatus.FAILED.value, ProjectStatus.MEDIA_READY.value, ProjectStatus.COMPLETED.value})


def social_copy_out(stored: dict | None) -> SocialCopyOut | None:
    if not stored:
        return None
    return SocialCopyOut.model_validate({**stored, "pending": social_copy_pending(stored)})


def available_actions(project: Project, *, approved: bool, media_complete: bool, has_video: bool,
                      has_story: bool, wf_running: bool = False, social_copy_busy: bool = False) -> list[str]:
    s = project.status
    if s == ProjectStatus.DRAFT.value:
        return ["generate_story", "edit_project"]
    if wf_running or s in (ProjectStatus.APPROVED.value, ProjectStatus.GENERATING_STORY.value,
                           ProjectStatus.REVISING.value, ProjectStatus.GENERATING_MEDIA.value,
                           ProjectStatus.RENDERING.value):
        return []  # a job is running (or about to resume after approval)
    if s == ProjectStatus.AWAITING_APPROVAL.value:
        return ["approve", "reject", "request_revision", "edit_story", "edit_scenes", "regenerate_storyboard",
                "run_qa", "upload_image"]
    actions: list[str] = []
    if s == ProjectStatus.REJECTED.value:
        return ["generate_story", "edit_project"]
    if s == ProjectStatus.FAILED.value:
        actions.append("retry")
        if not has_story:
            actions.append("generate_story")
    if approved:
        actions += ["generate_media", "upload_image", "upload_music"]
        if media_complete:
            actions.append("render")
        if has_story and s in REOPEN_ALLOWED:
            actions.append("reopen")
        if not social_copy_busy:
            actions.append("social_copy")  # listed when idle; POST /social-copy also accepts it while a job runs
    if has_video:
        actions.append("download")
    return actions


def build_detail(db: Session, project: Project, user: User) -> ProjectDetail:
    draft = db.get(StoryDraft, project.current_story_id) if project.current_story_id else None
    story_out = None
    images, voices, assets = _active_assets(db, project.id)
    if draft is not None:
        story_out = StoryOut.model_validate(draft)
        scenes_out = []
        for scene in draft.scenes:
            so = SceneOut.model_validate(scene)
            img = images.get(scene.id)
            if img is not None:
                so.image_url = media_url(user.id, "asset", img.id)
                so.image_provider = img.provider
            v = voices.get(scene.id)
            if v is not None:
                so.voice_url = media_url(user.id, "voice", v.id)
                so.voice_duration = v.duration_seconds
            scenes_out.append(so)
        story_out.scenes = scenes_out
        story_out.social_copy = social_copy_out(draft.social_copy)

    approvals = approval_history(db, project.id)
    srt = next((a for a in assets if a.asset_type == AssetType.SUBTITLE_SRT.value), None)
    renders = [render_out(r, user, srt) for r in db.execute(
        select(VideoRender).where(VideoRender.project_id == project.id)
        .order_by(VideoRender.created_at.desc()).limit(10)
    ).scalars()]
    wf = None
    if project.workflow_thread_id:
        wf = db.execute(select(WorkflowCheckpoint).where(
            WorkflowCheckpoint.thread_id == project.workflow_thread_id)).scalar_one_or_none()
    progress = media_progress(db, project, draft)
    approved = has_approval(db, project)
    media_complete = bool(progress and progress.scenes_total and progress.images_ready == progress.scenes_total
                          and progress.voices_ready == progress.scenes_total)
    has_video = any(r.status == RenderStatus.COMPLETED.value for r in renders)
    base = summary(project, draft.title if draft else None).model_dump()
    return ProjectDetail(
        **base,
        target_audience=project.target_audience, emotional_tone=project.emotional_tone,
        moral_message=project.moral_message, workflow_thread_id=project.workflow_thread_id,
        workflow_status=wf.status if wf else None, workflow_node=wf.current_node if wf else None,
        story=story_out, approvals=approvals, renders=renders, media=progress, approved=approved,
        available_actions=available_actions(project, approved=approved, media_complete=media_complete,
                                            has_video=has_video, has_story=draft is not None,
                                            wf_running=bool(wf and wf.status == "running"),
                                            social_copy_busy=bool(story_out and story_out.social_copy
                                                                  and story_out.social_copy.pending)),
    )


def build_status(db: Session, project: Project, user: User) -> ProjectStatusOut:
    """Lightweight variant of build_detail for frequent polling (no story/scene payload, one media token)."""
    draft = db.get(StoryDraft, project.current_story_id) if project.current_story_id else None
    wf = None
    if project.workflow_thread_id:
        wf = db.execute(select(WorkflowCheckpoint).where(
            WorkflowCheckpoint.thread_id == project.workflow_thread_id)).scalar_one_or_none()
    progress = media_progress(db, project, draft)
    latest = db.execute(select(VideoRender).where(VideoRender.project_id == project.id)
                        .order_by(VideoRender.created_at.desc()).limit(1)).scalar_one_or_none()
    srt = None
    if latest is not None:
        srt = db.execute(select(MediaAsset).where(
            MediaAsset.project_id == project.id, MediaAsset.asset_type == AssetType.SUBTITLE_SRT.value,
            MediaAsset.is_active.is_(True))).scalars().first()
    has_video = db.execute(select(VideoRender.id).where(
        VideoRender.project_id == project.id, VideoRender.status == RenderStatus.COMPLETED.value).limit(1)).first()
    media_complete = bool(progress and progress.scenes_total and progress.images_ready == progress.scenes_total
                          and progress.voices_ready == progress.scenes_total)
    copy_pending = draft is not None and social_copy_pending(draft.social_copy)
    return ProjectStatusOut(
        id=project.id, status=project.status, status_message=project.status_message, progress=project.progress,
        workflow_status=wf.status if wf else None, workflow_node=wf.current_node if wf else None, media=progress,
        latest_render=render_out(latest, user, srt) if latest is not None else None,
        available_actions=available_actions(project, approved=has_approval(db, project), media_complete=media_complete,
                                            has_video=has_video is not None, has_story=draft is not None,
                                            wf_running=bool(wf and wf.status == "running"),
                                            social_copy_busy=copy_pending),
        social_copy_pending=copy_pending,
        updated_at=project.updated_at,
    )


def approval_history(db: Session, project_id: uuid.UUID) -> list[ApprovalOut]:
    rows = db.execute(
        select(Approval, StoryDraft.version).outerjoin(StoryDraft, StoryDraft.id == Approval.story_draft_id)
        .where(Approval.project_id == project_id).order_by(Approval.created_at.desc())
    ).unique().all()
    return [
        ApprovalOut(id=a.id, story_draft_id=a.story_draft_id, story_version=version, decision=a.decision,
                    feedback=a.feedback, decided_by_email=a.decided_by.email if a.decided_by else None,
                    created_at=a.created_at)
        for a, version in rows
    ]


def step_timings(db: Session, project: Project) -> ProjectTimings:
    """Wall-clock duration of the most recent timed run of each pipeline step (steps not run yet are omitted)."""
    meta = {action: (step, label) for step, action, label in TIMED_STEPS}
    rows = db.execute(
        select(AuditLog.action, AuditLog.details, AuditLog.created_at)
        .where(AuditLog.project_id == project.id, AuditLog.action.in_(meta), AuditLog.details.has_key("duration_s"))
        .order_by(AuditLog.created_at.desc())
    ).all()
    latest: dict[str, tuple[dict, datetime]] = {}
    for action, details, at in rows:  # newest first
        latest.setdefault(action, (details, at))
    steps = [
        StepTiming(step=step, label=label, duration_s=float(latest[action][0]["duration_s"]), at=latest[action][1],
                   details=latest[action][0])
        for step, action, label in TIMED_STEPS if action in latest
    ]
    return ProjectTimings(steps=steps, total_s=round(sum(s.duration_s for s in steps), 1))


# --------------------------------------------------------------------------- human edits
def _require_awaiting(project: Project) -> None:
    if project.status != ProjectStatus.AWAITING_APPROVAL.value:
        raise InvalidStateError("Story and scenes can only be edited while the project is awaiting approval")


def update_story(db: Session, project: Project, data: StoryUpdate, user: User) -> StoryDraft:
    _require_awaiting(project)
    draft = db.get(StoryDraft, project.current_story_id)
    changes = {k: v.strip() for k, v in data.model_dump(exclude_none=True).items() if k in STORY_FIELDS}
    for key in ("title", "hook", "full_story", "ending", "moral_message"):
        if key in changes and bengali_ratio(changes[key]) < 0.6:
            raise InvalidStateError(f"'{key}' must be written in Bangla", code="not_bangla", status_code=422)
    changed = [k for k, v in changes.items() if getattr(draft, k) != v]
    for k in changed:
        setattr(draft, k, changes[k])
    if changed:
        draft.source = "manual"
        draft.qa_stale = True
        audit.record(db, "story.edited", f"Story fields edited: {', '.join(changed)}", actor_id=user.id,
                     project_id=project.id, details={"fields": changed, "version": draft.version})
    return draft


def update_scene(db: Session, project: Project, scene_id: uuid.UUID, data: SceneUpdate, user: User) -> Scene:
    _require_awaiting(project)
    scene = db.get(Scene, scene_id)
    if scene is None or scene.story_draft_id != project.current_story_id:
        raise InvalidStateError("Scene does not belong to the current story", status_code=404, code="not_found")
    changes = {k: v.strip() for k, v in data.model_dump(exclude_none=True).items() if k in SCENE_FIELDS}
    for key in ("narration", "subtitle_text"):
        if key in changes and changes[key] and bengali_ratio(changes[key]) < 0.6:
            raise InvalidStateError(f"'{key}' must be written in Bangla", code="not_bangla", status_code=422)
    changed = [k for k, v in changes.items() if getattr(scene, k) != v]
    for k in changed:
        setattr(scene, k, changes[k])
    if changed:
        draft = db.get(StoryDraft, scene.story_draft_id)
        draft.source = "manual"
        draft.qa_stale = True
        audit.record(db, "scene.edited", f"Scene {scene.scene_number} edited: {', '.join(changed)}",
                     actor_id=user.id, project_id=project.id, details={"scene": scene.scene_number, "fields": changed})
    return scene


# --------------------------------------------------------------------------- duplicate
def duplicate_project(db: Session, source: Project, user: User,
                      include_story: bool) -> tuple[Project, uuid.UUID | None]:
    copy = Project(
        owner_id=user.id, title=f"{source.title} (copy)"[:200], topic=source.topic, category=source.category,
        target_audience=source.target_audience, emotional_tone=source.emotional_tone,
        moral_message=source.moral_message, language=source.language, duration_seconds=source.duration_seconds,
        status=ProjectStatus.DRAFT.value, status_message="Duplicated project", duplicated_from_id=source.id,
    )
    db.add(copy)
    db.flush()
    new_draft_id = None
    src_draft = db.get(StoryDraft, source.current_story_id) if source.current_story_id else None
    if include_story and src_draft is not None and len(src_draft.scenes) == 7:
        draft = StoryDraft(project_id=copy.id, version=1, source=src_draft.source, created_by_id=user.id,
                           revision_feedback=f"Duplicated from project {source.id}",
                           qa_report=src_draft.qa_report, qa_passed=src_draft.qa_passed, qa_stale=src_draft.qa_stale,
                           **{f: getattr(src_draft, f) for f in STORY_FIELDS})
        for s in src_draft.scenes:
            draft.scenes.append(Scene(scene_number=s.scene_number, start_time=s.start_time, duration=s.duration,
                                      **{f: getattr(s, f) for f in SCENE_FIELDS}))
        db.add(draft)
        db.flush()
        copy.current_story_id = draft.id
        copy.status = ProjectStatus.AWAITING_APPROVAL.value
        copy.status_message = "Duplicated story awaiting approval"
        copy.progress = 100
        new_draft_id = draft.id
    audit.record(db, "project.duplicated", f"Duplicated from '{source.title}'", actor_id=user.id, project_id=copy.id,
                 details={"source_project_id": str(source.id), "include_story": new_draft_id is not None})
    return copy, new_draft_id


def _clone_row(row, **overrides: object):  # noqa: ANN001, ANN202
    """Copy an ORM row's column values into a new (unsaved) instance of the same class."""
    skip = {"id", "created_at", "updated_at"}
    data = {a.key: getattr(row, a.key) for a in inspect(type(row)).column_attrs if a.key not in skip}
    for key, value in data.items():
        if isinstance(value, dict | list):
            data[key] = type(value)(value)
    data.update(overrides)
    return type(row)(**data)


def reopen_for_edits(db: Session, project: Project, user: User) -> StoryDraft:
    """Make an approved story editable again as a NEW draft version that needs a fresh human approval.

    The approved version stays untouched (audit trail). Story text, scenes and the QA report are copied;
    active scene images and voice tracks are carried over so only what the editor changes is regenerated
    (voice tracks are keyed by a hash of the narration text)."""
    if project.status not in REOPEN_ALLOWED:
        raise InvalidStateError(f"Cannot reopen for edits while project is '{project.status}'")
    if workflow_running(db, project):
        raise InvalidStateError("Cannot reopen for edits while the workflow is still running")
    src = db.get(StoryDraft, project.current_story_id) if project.current_story_id else None
    if src is None or len(src.scenes) != 7:
        raise InvalidStateError("Project has no complete storyboard to reopen")
    if not has_approval(db, project):
        raise InvalidStateError(
            "Only an approved story can be reopened; it is already editable while awaiting approval"
        )

    version = (db.execute(select(func.max(StoryDraft.version)).where(StoryDraft.project_id == project.id))
               .scalar_one() or 0) + 1
    draft = StoryDraft(project_id=project.id, version=version, source=src.source, created_by_id=user.id,
                       revision_feedback=f"Reopened for edits after approval of version {src.version}",
                       qa_report=src.qa_report, qa_passed=src.qa_passed, qa_stale=src.qa_stale,
                       **{f: getattr(src, f) for f in STORY_FIELDS})
    for s in src.scenes:
        draft.scenes.append(Scene(scene_number=s.scene_number, start_time=s.start_time, duration=s.duration,
                                  **{f: getattr(s, f) for f in SCENE_FIELDS}))
    db.add(draft)
    db.flush()

    new_ids = {s.scene_number: s.id for s in draft.scenes}
    old_to_new = {s.id: new_ids[s.scene_number] for s in src.scenes}
    carried = 0
    for asset in db.execute(select(MediaAsset).where(MediaAsset.scene_id.in_(old_to_new),
                                                     MediaAsset.is_active.is_(True))).scalars().all():
        db.add(_clone_row(asset, scene_id=old_to_new[asset.scene_id]))
        carried += 1
    for voice in db.execute(select(VoiceAsset).where(VoiceAsset.scene_id.in_(old_to_new),
                                                     VoiceAsset.is_active.is_(True))).scalars().all():
        db.add(_clone_row(voice, scene_id=old_to_new[voice.scene_id]))
        carried += 1

    project.current_story_id = draft.id
    project.status = ProjectStatus.AWAITING_APPROVAL.value
    project.status_message = "Reopened for edits: change the story or scenes, then approve again"
    project.progress = 100
    db.flush()
    audit.record(db, "project.reopened", f"Approved version {src.version} reopened as version {version}",
                 actor_id=user.id, project_id=project.id,
                 details={"from_draft_id": str(src.id), "story_draft_id": str(draft.id), "assets_carried": carried})
    return draft
