"""FastAPI application entry point.

Run (from backend/):  .\\.venv\\Scripts\\uvicorn.exe app.main:app --host 127.0.0.1 --port 8000
"""

from __future__ import annotations

import logging
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import auth, media, projects, settings, system
from app.core.config import get_settings
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging
from app.services import storage

logger = logging.getLogger("app")

API_PREFIX = "/api/v1"


@asynccontextmanager
async def lifespan(app: FastAPI):  # noqa: ANN201
    cfg = get_settings()
    configure_logging(cfg.log_level)
    storage.ensure_layout()
    if cfg.jwt_secret_is_placeholder:
        if cfg.is_production:
            raise RuntimeError("JWT_SECRET must be set to a strong random value in production")
        logger.warning("JWT_SECRET is a placeholder - fine for local development only")
    if not cfg.llm_configured():
        key_env = "GEMINI_API_KEY" if cfg.llm_provider == "gemini" else "OLLAMA_API_KEY"
        logger.warning("%s not set (LLM_PROVIDER=%s): story generation is unavailable until it is configured",
                       key_env, cfg.llm_provider)
    if cfg.database_configured:
        try:
            from app.workflows.runner import recover_interrupted_jobs

            recovered = recover_interrupted_jobs()
            if recovered:
                logger.warning("Marked %d interrupted job(s) as failed (retry available)", recovered)
        except Exception as exc:  # noqa: BLE001 - startup must not crash on a DB hiccup
            logger.error("Startup recovery skipped: %s", exc)
    else:
        logger.warning("DATABASE_URL not configured - run scripts/setup-database.ps1")
    yield
    from app.workflows import checkpointer

    checkpointer.close()


def create_app() -> FastAPI:
    cfg = get_settings()
    app = FastAPI(
        title="Bangla Reels Harness API",
        version="1.0.0",
        description="AI-powered Bangla emotional Facebook Reels generation (LangGraph + Ollama Cloud + FFmpeg).",
        lifespan=lifespan,
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url=f"{API_PREFIX}/openapi.json",
    )
    register_exception_handlers(app)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origin_list,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
        expose_headers=["Content-Disposition"],
    )

    @app.middleware("http")
    async def security_headers(request: Request, call_next):  # noqa: ANN001, ANN202
        request_id = uuid.uuid4().hex[:12]
        started = time.perf_counter()
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        if request.url.path.startswith(API_PREFIX) and not request.url.path.startswith(f"{API_PREFIX}/media"):
            logger.info("%s %s -> %s (%.0f ms) [%s]", request.method, request.url.path, response.status_code,
                        (time.perf_counter() - started) * 1000, request_id)
        return response

    api = APIRouter(prefix=API_PREFIX)
    api.include_router(system.router)
    api.include_router(auth.router)
    api.include_router(projects.router)
    api.include_router(media.router)
    api.include_router(settings.router)
    app.include_router(api)
    return app


app = create_app()
