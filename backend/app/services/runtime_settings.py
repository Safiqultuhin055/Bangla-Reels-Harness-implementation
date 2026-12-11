"""Effective runtime settings = env defaults overridden by rows in application_settings.

Only non-secret options live here. API keys (Ollama, Gemini) are deliberately NOT runtime settings.
"""

from __future__ import annotations

import uuid
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import DEFAULT_SUBTITLE_FONT, Settings, get_settings
from app.models import ApplicationSetting

LLM_PROVIDERS = ("ollama", "gemini")


class RuntimeSettings(BaseModel):
    llm_provider: Literal["ollama", "gemini"] = "ollama"
    ollama_model: str = ""
    gemini_model: str = ""
    llm_temperature: float = Field(default=0.8, ge=0.0, le=1.5)
    max_qa_auto_revisions: int = Field(default=1, ge=0, le=3)

    tts_engine: Literal["mms", "espeak", "piper", "gemini"] = "mms"
    tts_speed: float = Field(default=1.0, ge=0.7, le=1.3)
    tts_voice: str = ""  # espeak voice / piper model path / Gemini voice name (e.g. Kore); empty = engine default

    image_provider: Literal["placeholder", "comfyui"] = "placeholder"

    default_render_quality: Literal["preview", "final"] = "final"
    subtitle_font: str = DEFAULT_SUBTITLE_FONT
    subtitle_font_size: int = Field(default=62, ge=24, le=120)
    show_onscreen_text: bool = True
    transition_seconds: float = Field(default=0.5, ge=0.0, le=1.5)
    music_volume: float = Field(default=0.15, ge=0.0, le=1.0)
    duration_tolerance_seconds: float = Field(default=2.0, ge=0.5, le=10.0)

    @property
    def llm_model(self) -> str:
        """Model name for the active provider."""
        return self.gemini_model if self.llm_provider == "gemini" else self.ollama_model


def env_defaults(settings: Settings | None = None) -> RuntimeSettings:
    s = settings or get_settings()
    engine = s.tts_engine if s.tts_engine in {"mms", "espeak", "piper", "gemini"} else "mms"
    provider = s.image_provider if s.image_provider in {"placeholder", "comfyui"} else "placeholder"
    return RuntimeSettings(
        llm_provider=s.llm_provider if s.llm_provider in LLM_PROVIDERS else "ollama",  # type: ignore[arg-type]
        ollama_model=s.ollama_model,
        gemini_model=s.gemini_model,
        tts_engine=engine,  # type: ignore[arg-type]
        tts_speed=min(max(s.tts_speed, 0.7), 1.3),
        image_provider=provider,  # type: ignore[arg-type]
        subtitle_font=s.subtitle_font,
    )


def load_runtime_settings(db: Session) -> RuntimeSettings:
    base = env_defaults().model_dump()
    rows = db.execute(select(ApplicationSetting)).scalars().all()
    for row in rows:
        if row.key in RuntimeSettings.model_fields:
            base[row.key] = row.value
    try:
        return RuntimeSettings.model_validate(base)
    except Exception:  # noqa: BLE001 - a corrupt override must never break the app
        return env_defaults()


def save_runtime_settings(db: Session, updates: dict, user_id: uuid.UUID | None) -> RuntimeSettings:
    current = load_runtime_settings(db).model_dump()
    current.update({k: v for k, v in updates.items() if k in RuntimeSettings.model_fields})
    validated = RuntimeSettings.model_validate(current)  # raises ValidationError on bad input
    for key in updates:
        if key not in RuntimeSettings.model_fields:
            continue
        row = db.execute(select(ApplicationSetting).where(ApplicationSetting.key == key)).scalar_one_or_none()
        value = getattr(validated, key)
        if row is None:
            db.add(ApplicationSetting(key=key, value=value, updated_by_id=user_id))
        else:
            row.value = value
            row.updated_by_id = user_id
    db.flush()
    return validated
