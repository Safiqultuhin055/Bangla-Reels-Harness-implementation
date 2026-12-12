# Contributing

Thanks for helping improve Bangla Reels Harness. This guide covers the local setup, the checks every change must pass and the rules that protect the project's core guarantees.

## Development setup

Follow the [Quick start](README.md#quick-start). You need PostgreSQL (with the `bangla_reels_test` database), FFmpeg and a Python 3.12+ virtualenv. The optional local TTS stack (`-WithTTS`) is only needed for the MMS voice tests.

```powershell
cd backend
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt   # includes pytest, ruff and pre-commit
.\.venv\Scripts\python.exe -m pre_commit install                    # once per clone: run the hooks on every commit
cd ..\frontend
npm ci
```

## Checks before you open a pull request

```powershell
cd backend
.\.venv\Scripts\python.exe -m ruff check .     # lint (rules in backend/pyproject.toml)
.\.venv\Scripts\python.exe -m pre_commit run --all-files
.\.venv\Scripts\python.exe -m pytest          # full suite: real PostgreSQL + FFmpeg, mocked LLM/TTS

cd ..\frontend
npm run typecheck ; npm run build
```

CI ([.github/workflows/ci.yml](.github/workflows/ci.yml)) runs `ruff check`, the full test suite, the frontend build and a gitleaks scan on every push to `main` and every pull request, on Ubuntu with Python 3.12 and 3.14, PostgreSQL 16, FFmpeg, the *Noto Sans Bengali* font and Node 24. CI does not install the optional TTS stack, so `tests/test_tts_mms.py` is skipped there; run it locally when you change the MMS engine. The workflow reports each failing test, and the tail of any other failing step, as an error annotation on the run page, so you can read why a run failed without opening the logs. `.github/dependabot.yml` opens weekly update pull requests for pip, npm and GitHub Actions; merge them only when CI passes. It ignores `torch` and `transformers` (`backend/requirements-tts.txt`), because CI never installs them and a green run would not test them: bump them by hand and run `tests/test_tts_mms.py` locally.

Python style follows the `[tool.ruff]` settings in `backend/pyproject.toml` (line length 120, target Python 3.12). Ruff is pinned in `requirements-dev.txt`; keep the `rev` of the ruff hook in `.pre-commit-config.yaml` at the same version. The lint rules are pycodestyle, pyflakes, isort, bugbear, pyupgrade, simplify, annotations and blind-except. A broad `except Exception` needs a `# noqa: BLE001 - reason` comment. Route handlers in `app/api/routes/` are exempt from return annotations because FastAPI turns a return annotation into the response model. The code is not auto-formatted, so do not run `ruff format` over the whole tree.

The pre-commit hooks (`.pre-commit-config.yaml`) check YAML and TOML, fix trailing whitespace and missing final newlines, block large files, merge-conflict markers and private keys, run `ruff check` on `backend/`, and scan staged changes for secrets with [gitleaks](https://github.com/gitleaks/gitleaks). The gitleaks hook is built with Go, which pre-commit downloads on first use. If that download is not possible, install the gitleaks binary, run `gitleaks git --staged --redact` yourself, and skip only that hook (`$env:SKIP = "gitleaks"`). `.gitleaks.toml` extends the default rules and allows only the throwaway password the test suite uses for its `@test.local` users. Scan the whole history with `gitleaks git --redact .` from the repository root.

- Add or update tests for every behaviour change. Bug fixes need a regression test.
- Tests must not call real AI services. `backend/tests/conftest.py` pins the environment and `backend/tests/fakes.py` provides `FakeLLM`. Live tests are opt-in (`RUN_LIVE_OLLAMA=1`) and marked `live`.
- Update the matching document in `docs/` and add a line to [CHANGELOG.md](CHANGELOG.md) under **Unreleased**.

## Rules that must not be broken

1. **Human approval is mandatory.** Media production and rendering must only run from an approved story draft. Do not add a path that skips `human_approval`, and keep the check in both the API and the pipeline.
2. **No silent substitution.** If the configured voice engine or LLM is unavailable, fail with a clear message. Never fall back to another engine without the user choosing it.
3. **Timing comes from code.** The LLM does not decide scene durations (`services/timing.py`).
4. **The database is the source of truth.** LangGraph state holds only ids and flags. Do not move story or scene content into graph state.
5. **Short transactions.** Do not hold a database transaction open across LLM, TTS or FFmpeg work.
6. **No secrets in git.** Never commit `.env`, key files or real credentials, and do not paste them into issues, logs or test fixtures. Use placeholders such as `CHANGE_ME`.
7. **Honest labelling.** Placeholder images stay labelled and counted. Do not present mocked or unverified behaviour as working.

## Code style

- **Python:** type hints, `from __future__ import annotations`, Pydantic models for every LLM output and API payload, SQLAlchemy 2 style queries. Run FFmpeg and TTS with argument lists, never through a shell.
- **LLM agents** (`backend/app/agents/`) are pure: input in, validated output out. Retries and error mapping belong in the client (`services/llm/`).
- **Frontend:** TypeScript strict mode, one API module (`src/services/api.ts`), types in `src/types/api.ts`. The UI shows only the buttons listed in the server's `available_actions`.
- Keep comments for the *why*. Keep messages shown to users short and actionable.

## Common extension points

| Goal | Where to start |
|---|---|
| Add a voice engine | Implement the engine interface in `services/tts/engines.py`, register it in `ENGINES` and `get_engine`, add the name to the `tts_engine` literals in `runtime_settings.py` and `schemas/api.py`, and add mocked-HTTP tests (see `tests/test_tts_gemini.py`) |
| Add a text-AI provider | Add it to `PROVIDER_INFO` and `build_client` in `services/llm/ollama_client.py` (OpenAI-compatible endpoints need no new client), then to `LLM_PROVIDERS` in `runtime_settings.py` |
| Add an image provider | `services/images.py`, selected by `IMAGE_PROVIDER` |
| Add a graph step | `workflows/reel_graph.py`; put the work in `services/pipeline.py` so the API can reuse it |
| Change the database | A new Alembic migration in `backend/migrations/versions/`. `tests/test_migrations.py` checks model and schema parity |

## Commits and pull requests

- One logical change per commit. Write the subject in the imperative mood, 72 characters or fewer (for example `Add Gemini voice engine`). Explain *why* in the body when it is not obvious.
- Branch from `main`. Describe what changed, how you tested it and any follow-up work in the pull request.
- Do not mix formatting-only changes with behaviour changes.

## Reporting bugs

Open an issue with the steps to reproduce, what you expected, what happened and the relevant log lines. Remove keys, tokens and personal data first. For security problems, follow [SECURITY.md](SECURITY.md) instead of opening a public issue.
