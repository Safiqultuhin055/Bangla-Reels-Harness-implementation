"""Environment-based configuration.

Secrets (API keys, DB passwords, JWT secret) live ONLY in environment variables / backend/.env.
Non-secret, user-tunable runtime options (model name, TTS speed, ...) can additionally be
overridden from the database via ``app.services.runtime_settings``.
"""

from __future__ import annotations

import shutil
import sys
from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_DIR.parent

PLACEHOLDER_MARKER = "CHANGE_ME"

# A subtitle font with Bengali glyphs that the OS provides: Nirmala UI ships with Windows 10/11;
# elsewhere Noto Sans Bengali (Debian/Ubuntu package fonts-noto-core).
DEFAULT_SUBTITLE_FONT = "Nirmala UI" if sys.platform == "win32" else "Noto Sans Bengali"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = "development"
    log_level: str = "INFO"

    database_url: str = ""
    test_database_url: str = ""
    db_pool_size: int = 5
    db_max_overflow: int = 10

    # Text-AI provider used by default: "ollama" (local server or Ollama Cloud) or "gemini" (Google AI API key).
    # Admins can switch it at runtime in Settings; keys stay here only.
    llm_provider: str = "ollama"

    ollama_api_key: SecretStr = SecretStr("")
    ollama_base_url: str = "https://ollama.com/v1"
    ollama_model: str = ""
    ollama_timeout_seconds: float = 120.0
    ollama_max_retries: int = 3
    # Optional: "none" disables chain-of-thought on thinking models (much faster on a local CPU).
    ollama_reasoning_effort: str = ""

    gemini_api_key: SecretStr = SecretStr("")
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai/"
    gemini_model: str = ""
    gemini_timeout_seconds: float = 180.0
    gemini_max_retries: int = 3
    # Gemini thinking level ("none" | "low" | "medium" | "high"); dropped automatically if a model rejects it.
    gemini_reasoning_effort: str = "low"
    # Gemini text-to-speech (cloud Bangla voice); used when TTS_ENGINE=gemini.
    gemini_tts_model: str = "gemini-3.8-flash-tts"
    gemini_tts_voice: str = "Kore"

    jwt_secret: SecretStr = SecretStr(PLACEHOLDER_MARKER)
    jwt_expire_minutes: int = 720
    media_token_expire_minutes: int = 240

    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    media_root: str = "media"
    max_upload_mb: int = 25

    ffmpeg_path: str = ""
    ffprobe_path: str = ""
    # Scene clips the renderer encodes at the same time: "auto" (from the CPU count) or 1-8.
    render_clip_workers: str = "auto"

    tts_engine: str = "mms"
    tts_mms_model: str = "facebook/mms-tts-ben"
    tts_piper_model_path: str = ""
    tts_espeak_voice: str = "bn"
    tts_speed: float = 1.0
    # Scenes voiced at the same time. 0 = the engine's own value (gemini 3; mms, espeak, piper 1);
    # 1-8 replaces it (clamped). Keep MMS at 1: its model is not thread-safe.
    tts_max_concurrency: int = 0

    image_provider: str = "placeholder"
    comfyui_url: str = "http://127.0.0.1:8188"
    comfyui_workflow_path: str = ""
    comfyui_timeout_seconds: float = 300.0

    subtitle_font: str = DEFAULT_SUBTITLE_FONT

    rate_limit_login_per_minute: int = 10
    rate_limit_ai_per_hour: int = 60

    @field_validator("render_clip_workers", mode="before")
    @classmethod
    def _check_render_clip_workers(cls, value: object) -> str:
        text = str(value).strip().lower() or "auto"
        if text != "auto" and not (text.isdigit() and 1 <= int(text) <= 8):
            raise ValueError("RENDER_CLIP_WORKERS must be 'auto' or a number from 1 to 8")
        return text

    # ------------------------------------------------------------------ helpers
    @property
    def is_production(self) -> bool:
        return self.app_env.lower() in {"production", "prod"}

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def media_path(self) -> Path:
        p = Path(self.media_root)
        if not p.is_absolute():
            p = REPO_ROOT / p
        return p.resolve()

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    @property
    def ollama_is_local(self) -> bool:
        """A local Ollama server (http://localhost:11434/v1) needs no API key."""
        host = self.ollama_base_url.split("://", 1)[-1].split("/", 1)[0].split(":", 1)[0].lower()
        return host in {"localhost", "127.0.0.1", "::1", "[::1]"}

    @property
    def ollama_configured(self) -> bool:
        return self.ollama_is_local or bool(self.ollama_api_key.get_secret_value().strip())

    @property
    def gemini_configured(self) -> bool:
        return bool(self.gemini_api_key.get_secret_value().strip())

    @property
    def gemini_native_base_url(self) -> str:
        """Native Gemini REST base (.../v1beta), derived from the OpenAI-compatible URL."""
        return self.gemini_base_url.rstrip("/").removesuffix("/openai")

    def llm_configured(self, provider: str | None = None) -> bool:
        return self.gemini_configured if (provider or self.llm_provider) == "gemini" else self.ollama_configured

    @property
    def database_configured(self) -> bool:
        return bool(self.database_url) and PLACEHOLDER_MARKER not in self.database_url

    @property
    def jwt_secret_is_placeholder(self) -> bool:
        secret = self.jwt_secret.get_secret_value()
        return PLACEHOLDER_MARKER in secret or len(secret) < 32

    def resolve_ffmpeg(self) -> str | None:
        return self.ffmpeg_path or shutil.which("ffmpeg")

    def resolve_ffprobe(self) -> str | None:
        return self.ffprobe_path or shutil.which("ffprobe")


@lru_cache
def get_settings() -> Settings:
    return Settings()


# Fields exposed (read-only) to the frontend. Secrets are NEVER listed here.
PUBLIC_ENV_FIELDS: tuple[str, ...] = (
    "app_env",
    "llm_provider",
    "ollama_base_url",
    "gemini_base_url",
    "gemini_timeout_seconds",
    "gemini_max_retries",
    "ollama_timeout_seconds",
    "ollama_max_retries",
    "max_upload_mb",
    "tts_mms_model",
    "gemini_tts_model",
    "tts_espeak_voice",
    "comfyui_url",
)
