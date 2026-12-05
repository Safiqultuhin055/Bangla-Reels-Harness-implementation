"""Test configuration.

Uses TEST_DATABASE_URL (PostgreSQL). All tables in that database are truncated between tests, so the
suite refuses to run unless the database name ends with "_test".
No test calls Ollama Cloud: OLLAMA_API_KEY is blanked and the LLM is replaced with FakeLLM
(except tests/integration, which are opt-in via RUN_LIVE_OLLAMA=1).
"""

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

from tests.dotenv_shim import read_env_value

BACKEND_DIR = Path(__file__).resolve().parents[1]

_test_url = os.environ.get("TEST_DATABASE_URL") or read_env_value(BACKEND_DIR / ".env", "TEST_DATABASE_URL")
if not _test_url or "CHANGE_ME" in _test_url:
    raise RuntimeError("TEST_DATABASE_URL is not configured (backend/.env or environment)")
if not _test_url.rsplit("/", 1)[-1].split("?")[0].endswith("_test"):
    raise RuntimeError("Refusing to run: TEST_DATABASE_URL database name must end with '_test'")

_MEDIA_DIR = tempfile.mkdtemp(prefix="brh_test_media_")
_live = os.environ.get("RUN_LIVE_OLLAMA") == "1"
os.environ["DATABASE_URL"] = _test_url
os.environ["TEST_DATABASE_URL"] = _test_url
os.environ["MEDIA_ROOT"] = _MEDIA_DIR
os.environ["JWT_SECRET"] = "test-secret-" + "x" * 48
os.environ["APP_ENV"] = "test"
os.environ["RATE_LIMIT_AI_PER_HOUR"] = "1000"
if not _live:
    os.environ["OLLAMA_API_KEY"] = ""
    os.environ["OLLAMA_MODEL"] = "fake-model"
    # Never inherit a developer's local server (OLLAMA_BASE_URL=http://localhost:11434/v1 needs no key,
    # so "not configured" checks would pass and tests would make real calls to it).
    os.environ["OLLAMA_BASE_URL"] = "https://ollama.com/v1"
    os.environ["OLLAMA_REASONING_EFFORT"] = ""
    os.environ["LLM_PROVIDER"] = "ollama"   # never call Gemini from the test suite either
    os.environ["GEMINI_API_KEY"] = ""
    os.environ["GEMINI_MODEL"] = ""

import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.core.config import get_settings  # noqa: E402

get_settings.cache_clear()

from app.core.rate_limit import limiter  # noqa: E402
from app.core.security import create_access_token, hash_password  # noqa: E402
from app.database.session import configure_engine, get_engine, session_scope  # noqa: E402
from app.models import User  # noqa: E402
from app.services import deps as deps_module  # noqa: E402
from app.services.images import PlaceholderImageProvider  # noqa: E402
from tests.fakes import FakeLLM, FakeTTS  # noqa: E402

APP_TABLES = (
    "voice_assets", "media_assets", "video_renders", "approvals", "ai_generation_logs", "scenes", "story_drafts",
    "workflow_checkpoints", "audit_logs", "application_settings", "projects", "users",
)


def alembic_config() -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    return cfg


@pytest.fixture(scope="session", autouse=True)
def migrated_database():
    os.environ["ALEMBIC_DATABASE_URL"] = _test_url
    cfg = alembic_config()
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")
    configure_engine(_test_url, pool_size=5, max_overflow=5)
    yield
    from app.workflows import checkpointer

    checkpointer.close()
    get_engine().dispose()
    shutil.rmtree(_MEDIA_DIR, ignore_errors=True)


@pytest.fixture(autouse=True)
def clean_state():
    with get_engine().begin() as conn:
        conn.execute(text(f"TRUNCATE {', '.join(APP_TABLES)} RESTART IDENTITY CASCADE"))
    limiter.reset()
    yield
    deps_module.reset_dependencies()


@pytest.fixture
def fake_llm() -> FakeLLM:
    return FakeLLM()


@pytest.fixture
def fake_tts() -> FakeTTS:
    return FakeTTS()


@pytest.fixture
def fakes(fake_llm, fake_tts):
    deps_module.set_dependencies(deps_module.Dependencies(
        llm_factory=lambda rt: fake_llm,
        tts_factory=lambda rt: fake_tts,
        image_factory=lambda rt: PlaceholderImageProvider(),
    ))
    return fake_llm, fake_tts


@pytest.fixture
def client():
    from app.main import app

    with TestClient(app) as c:
        yield c


def _make_user(email: str, role: str, password: str = "Secret-Pass-123") -> User:
    with session_scope() as db:
        user = User(email=email, full_name=role.title(), password_hash=hash_password(password), role=role)
        db.add(user)
        db.flush()
        db.expunge(user)
        return user


@pytest.fixture
def admin() -> User:
    return _make_user("admin@test.local", "admin")


@pytest.fixture
def editor() -> User:
    return _make_user("editor@test.local", "editor")


@pytest.fixture
def viewer() -> User:
    return _make_user("viewer@test.local", "viewer")


def auth(user: User) -> dict[str, str]:
    token, _ = create_access_token(user.id, user.role)
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def preview_quality(client, admin):
    """Render in fast preview mode during tests."""
    r = client.put("/api/v1/settings", json={"default_render_quality": "preview"}, headers=auth(admin))
    assert r.status_code == 200, r.text
