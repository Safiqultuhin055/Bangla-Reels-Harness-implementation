"""Settings (non-secret runtime overrides) and TTS evaluation/preview."""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import asdict

from fastapi import APIRouter, Depends
from fastapi.responses import FileResponse
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.api.deps import require_admin, require_editor, require_viewer
from app.core.config import PUBLIC_ENV_FIELDS, get_settings
from app.core.errors import AppError
from app.core.rate_limit import limiter
from app.database.session import get_db
from app.models import User
from app.schemas.api import SettingsOut, SettingsUpdate, TTSPreviewRequest
from app.services import audit, ffmpeg, storage
from app.services.runtime_settings import load_runtime_settings, save_runtime_settings
from app.services.tts.engines import TTSError, evaluate_engines, get_engine

router = APIRouter(tags=["settings"])


def _settings_out(db: Session) -> SettingsOut:
    settings = get_settings()
    rt = load_runtime_settings(db)
    return SettingsOut(
        runtime=rt.model_dump(),
        environment={k: getattr(settings, k) for k in PUBLIC_ENV_FIELDS},
        ollama_api_key_configured=settings.ollama_configured,
        llm_providers={
            "ollama": {"configured": settings.ollama_configured, "local": settings.ollama_is_local,
                       "base_url": settings.ollama_base_url, "key_env": "OLLAMA_API_KEY"},
            "gemini": {"configured": settings.gemini_configured, "local": False,
                       "base_url": settings.gemini_base_url, "key_env": "GEMINI_API_KEY"},
        },
        tts_engines=[asdict(e) for e in evaluate_engines()],
        ffmpeg={"found": settings.resolve_ffmpeg() is not None, "version": ffmpeg.version(),
                "custom_path": bool(settings.ffmpeg_path)},
        storage={**storage.disk_usage(), "max_upload_mb": settings.max_upload_mb},
    )


@router.get("/settings", response_model=SettingsOut)
def get_settings_route(db: Session = Depends(get_db), _: User = Depends(require_viewer)) -> SettingsOut:
    return _settings_out(db)


@router.put("/settings", response_model=SettingsOut)
def update_settings(body: SettingsUpdate, db: Session = Depends(get_db),
                    user: User = Depends(require_admin)) -> SettingsOut:
    updates = body.model_dump(exclude_none=True)
    try:
        save_runtime_settings(db, updates, user.id)
    except ValidationError as exc:
        errors = [{"loc": [str(p) for p in e["loc"]], "msg": e["msg"]} for e in exc.errors()]
        raise AppError("Invalid settings", code="validation_error", status_code=422,
                       details={"errors": errors}) from exc
    audit.record(db, "settings.updated", f"Settings changed: {', '.join(updates)}", actor_id=user.id,
                 details={"keys": list(updates)})
    db.commit()
    return _settings_out(db)


@router.get("/tts/engines")
def tts_engines(_: User = Depends(require_viewer)) -> list[dict]:
    return [asdict(e) for e in evaluate_engines()]


@router.post("/tts/preview", summary="Synthesize a short Bangla sample with a local TTS engine (returns WAV)")
def tts_preview(body: TTSPreviewRequest, db: Session = Depends(get_db), user: User = Depends(require_editor)):
    limiter.check(f"tts:{user.id}", 30, 3600)
    rt = load_runtime_settings(db)
    engine_name = body.engine or rt.tts_engine
    engine = get_engine(engine_name, rt.tts_voice)
    status = engine.status()
    if not status.available:
        raise AppError(f"TTS engine '{engine_name}' is not available: {status.detail}", code="tts_unavailable",
                       status_code=400)
    speed = body.speed or rt.tts_speed
    digest = hashlib.sha256(f"{engine_name}|{speed}|{body.text}".encode()).hexdigest()[:16]
    out = storage.media_root() / "temp" / "tts_preview" / f"{digest}.wav"
    if not out.exists():
        try:
            engine.synthesize(body.text, out, speed)
        except TTSError as exc:
            raise AppError(str(exc), code="tts_failed", status_code=422) from exc
    return FileResponse(out, media_type="audio/wav", filename=f"preview_{uuid.uuid4().hex[:6]}.wav")
