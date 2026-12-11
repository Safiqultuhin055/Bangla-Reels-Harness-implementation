"""Health, system status, Ollama diagnostics, dashboard."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import require_editor, require_viewer
from app.core.config import get_settings
from app.core.errors import AppError
from app.database.session import check_database, get_db
from app.models import AuditLog, Project, User
from app.models.enums import RUNNING_STATUSES, ProjectStatus, UserRole
from app.schemas.api import AuditOut, DashboardSummary
from app.services import ffmpeg, storage
from app.services.llm.ollama_client import LLMError, build_client
from app.services.runtime_settings import load_runtime_settings
from app.services.tts.engines import evaluate_engines

router = APIRouter(tags=["system"])


@router.get("/health", summary="Liveness + dependency health (no auth)")
def health() -> dict:
    settings = get_settings()
    db_ok, db_detail = check_database()
    ffmpeg_path = settings.resolve_ffmpeg()
    return {
        "status": "ok" if db_ok else "degraded",
        "app": "Bangla Reels Harness",
        "environment": settings.app_env,
        "database": {"ok": db_ok, "detail": db_detail},
        "ffmpeg": {"ok": ffmpeg_path is not None},
        "ollama": {"configured": settings.ollama_configured},
        "llm": {"provider": settings.llm_provider, "configured": settings.llm_configured()},
    }


def system_status(db: Session) -> dict:
    settings = get_settings()
    rt = load_runtime_settings(db)
    db_ok, db_detail = check_database()
    engines = {e.name: e for e in evaluate_engines()}
    tts = engines.get(rt.tts_engine)
    return {
        "database": {"ok": db_ok, "detail": db_detail},
        "ffmpeg": {"ok": settings.resolve_ffmpeg() is not None, "version": ffmpeg.version()},
        "ollama": {"configured": settings.ollama_configured, "model": rt.ollama_model or None,
                   "base_url": settings.ollama_base_url},
        "llm": {"provider": rt.llm_provider, "configured": settings.llm_configured(rt.llm_provider),
                "model": rt.llm_model or None, "local": rt.llm_provider == "ollama" and settings.ollama_is_local},
        "tts": {"engine": rt.tts_engine, "available": bool(tts and tts.available), "detail": tts.detail if tts else ""},
        "image_provider": rt.image_provider,
        "storage": storage.disk_usage(),
    }


@router.get("/system/status", summary="Detailed system status")
def get_system_status(db: Session = Depends(get_db), _: User = Depends(require_viewer)) -> dict:
    return system_status(db)


@router.get("/ollama/test", summary="Live connection test against the active text-AI provider")
def ollama_test(db: Session = Depends(get_db), _: User = Depends(require_editor)) -> dict:
    rt = load_runtime_settings(db)
    try:
        return build_client(provider=rt.llm_provider, model=rt.llm_model).test_connection()
    except LLMError as exc:
        raise AppError(exc.message, code=exc.code,
                       status_code=502 if exc.code != "llm_not_configured" else 400) from exc


@router.get("/ollama/models", summary="Models visible to the active text-AI provider")
def ollama_models(db: Session = Depends(get_db), _: User = Depends(require_editor)) -> dict:
    rt = load_runtime_settings(db)
    try:
        return {"models": build_client(provider=rt.llm_provider, model=rt.llm_model).list_models(),
                "selected": rt.llm_model or None, "provider": rt.llm_provider}
    except LLMError as exc:
        raise AppError(exc.message, code=exc.code,
                       status_code=502 if exc.code != "llm_not_configured" else 400) from exc


@router.get("/dashboard/summary", response_model=DashboardSummary)
def dashboard(db: Session = Depends(get_db), user: User = Depends(require_viewer)) -> DashboardSummary:
    scope = [] if user.role == UserRole.ADMIN.value else [Project.owner_id == user.id]
    counts = dict(db.execute(select(Project.status, func.count()).where(*scope).group_by(Project.status)).all())
    activity_q = select(AuditLog, Project.title).outerjoin(Project, Project.id == AuditLog.project_id)
    if scope:
        activity_q = activity_q.where(Project.owner_id == user.id)
    rows = db.execute(activity_q.order_by(AuditLog.created_at.desc()).limit(15)).unique().all()
    return DashboardSummary(
        total_projects=sum(counts.values()),
        draft_projects=counts.get(ProjectStatus.DRAFT.value, 0),
        pending_approvals=counts.get(ProjectStatus.AWAITING_APPROVAL.value, 0),
        in_progress=sum(counts.get(s.value, 0) for s in RUNNING_STATUSES)
        + counts.get(ProjectStatus.MEDIA_READY.value, 0),
        completed_reels=counts.get(ProjectStatus.COMPLETED.value, 0),
        failed_jobs=counts.get(ProjectStatus.FAILED.value, 0),
        recent_activity=[
            AuditOut(id=a.id, project_id=a.project_id, action=a.action, message=a.message,
                     actor_email=a.actor.email if a.actor else None, created_at=a.created_at, project_title=title)
            for a, title in rows
        ],
        system=system_status(db),
    )
