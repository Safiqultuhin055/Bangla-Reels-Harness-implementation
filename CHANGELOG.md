# Changelog

All notable changes to this project are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Added
- **Text-AI provider switch.** Settings → Story AI selects **Gemini** (API key) or **local Ollama**; Ollama Cloud remains available through the same setting. One OpenAI-compatible client serves every provider, with provider-aware error messages.
- **Gemini voice engine** (`TTS_ENGINE=gemini`). Natural Bangla narration. Only the narration is sent (style prompts were sometimes read aloud), audio that is implausibly long is rejected, speed is applied with FFmpeg, and a used-up daily quota fails fast with a clear message.
- **Narration fitter agent.** After the Scene Director, narration over a scene's word budget is rewritten by one small request, checked by counting words, instead of failing Story QA and regenerating the whole storyboard.
- **Live narration word budget.** The scene editor counts narration words as you type against the scene's budget: amber when the voice may be sped up, red when Story QA will fail and the video would overrun. Each storyboard card shows its count, and the Approval tab warns (without blocking) when a scene is over its limit. Scene payloads carry `word_count`, `word_budget_min`, `word_budget_max` and `word_hard_limit`; Story QA and the editor use the same limit (`narration_hard_limit`), so they cannot disagree.
- **Per-step timings.** Every pipeline step stores its wall-clock duration in its audit entry (`details.duration_s`), with sub-timings in `details.timings`: scene director vs. narration fitter, per-scene image and voice seconds, and render stages (narration mix, per-scene clips, final compose). A new `render.completed` audit entry records the render. `GET /projects/{id}/timings` returns the latest run of each step plus a total; the Overview tab shows a **Time breakdown** card and the History tab shows a duration chip on timed entries. Each step also logs a one-line `timing step=…` summary.
- **Edit & re-approve** (`POST /projects/{id}/reopen`). Reopens a finished or failed approved story as a new unapproved version. Voices and images of unchanged scenes are carried over.
- Clearer Video QA failure message that names the scenes which overran their slot.
- `docs/TECHNICAL_INFOGRAPHIC.html`, a one-page visual overview.
- `CONTRIBUTING.md`, `SECURITY.md` and this changelog.
- Dashboard shows the active text AI; Settings shows the provider choice and the Gemini voice option.
- **Lint and pre-commit hooks.** `ruff` and `pre-commit` are pinned in `backend/requirements-dev.txt`, and the lint rules live in `backend/pyproject.toml`. `.pre-commit-config.yaml` runs file-hygiene checks, private-key detection, `ruff check` on `backend/` and gitleaks secret scanning. `.gitleaks.toml` allows only the test suite's throwaway login password. See CONTRIBUTING.md.
- **Continuous integration.** `.github/workflows/ci.yml` runs on every push to `main` and every pull request, on Ubuntu: `ruff check` and the full pytest suite on Python 3.12 and 3.14 against a PostgreSQL 16 service with FFmpeg and Noto Sans Bengali installed (MMS voice tests skip without torch), the frontend `npm ci` + `npm run build` on Node 24, and a gitleaks scan with the repository's `.gitleaks.toml`. Each failing test, and the tail of any other failing step, becomes an error annotation (`.github/scripts/run-annotated.sh`), so a failure can be diagnosed without signing in to read the logs. A newer push to a pull request cancels its superseded run; pushes to `main` are never cancelled, so the gitleaks scan (which covers only the commits of its own push) runs for every push. The workflow token is read-only. The README shows the CI badge.
- **Parallel voice synthesis.** Media production now makes all scene images first, then voices the scenes on a thread pool bounded by the engine's declared `max_concurrency`: Gemini (network-bound) runs 3 scenes at a time, while MMS, espeak-ng and Piper stay at 1. `TTS_MAX_CONCURRENCY` (1–8, `0` = engine default) replaces the engine value; MMS must stay at 1. Voice reuse is unchanged (hash of engine, voice, speed and text), and each voice is saved in its own short transaction. On a failure no new scene is started, running scenes finish and are kept for **Retry**, and the error names the lowest failed scene. With a test engine that takes 0.3 s per scene, the voice phase for 7 scenes dropped from 2.14 s to 0.92 s.
- **Parallel scene clips.** The renderer can encode several Ken Burns scene clips at the same time, because `zoompan` is single-threaded. `RENDER_CLIP_WORKERS` (`auto` or 1–8) sets how many; `auto` uses logical CPUs ÷ 4, from 1 to 3, so machines with fewer than 8 logical CPUs render one clip at a time as before. Parallel clips split the CPUs between their x264 encoders (`-threads`). Clips keep their own files and scene order, progress never moves backwards, and a failed clip stops new clips and reports the lowest failed scene. On a 12-thread laptop CPU (3 clips) the clip stage dropped from 14.5 s to 11.0 s for `final` and from 2.6 s to 1.7 s for `preview`; a whole `final` render from 40.0 s to 36.1 s. The `render.completed` audit entry records `clip_workers`. See docs/FFMPEG_SETUP.md.
- **Dependabot** (`.github/dependabot.yml`): weekly update pull requests for pip (`backend/`), npm (`frontend/`) and GitHub Actions, at most five open per ecosystem. `torch` and `transformers` (the optional MMS voice stack, not installed in CI) are ignored and bumped by hand.
- **Facebook post copy.** A new *Social Copy* agent (`agents/social_copy.py`) writes the post for an approved Reel: a Bangla title (≤ 80 characters), a Bangla caption of 2–5 lines with an emotional hook first and a gentle call to action last (no hashtags, ≤ 600 characters), and 5–12 hashtags mixing Bangla and English. `SocialCopyOutput` validates the reply. Cosmetic hashtag problems are normalised (missing `#` added, spaces and punctuation removed, case-insensitive duplicates dropped, extras beyond 12 cut off); content problems are rejected and sent back to the model. `POST /projects/{id}/social-copy` (editor, AI rate limit) returns 202 once the current story version is approved, and 409 before approval or while a copy is already being written. It is side work: it never changes the project status, also not when the AI call fails. The result is stored in the new nullable JSONB column `story_drafts.social_copy` (Alembic migration `0002`) and returned as `story.social_copy`, with `pending` while the job runs (`social_copy_pending` on `/status`). A failure stores `{error, generated_at}`, or adds `error` to an earlier copy, which stays visible and copyable. The call is logged in `ai_generation_logs`, and `available_actions` gains `social_copy`. The Video tab has a **Facebook post** card with Generate / Regenerate, a Copy button for the title, the caption and the hashtags, and *Copy all* (caption, blank line, hashtags). Copy uses the Clipboard API and falls back to selecting the text. The Overview tab links to it.

### Changed
- The backend passes `ruff check`. Long lines were wrapped and missing type annotations added, with no behaviour change. New Alembic migrations use `str | None` annotations.
- README rewritten with features, configuration, usage, project structure and limitations.
- Test suite grew from 100 to 144 tests (2 of them opt-in live tests).
- `media.generated` timings: `voices_s` is now the wall-clock time of the voice phase (scenes can be voiced in parallel), not the sum of per-scene `voice_s`; the audit details also record `voice_concurrency`.
- Project progress writes are thread-safe and never move backwards.
- Tests pin their environment so a developer's local Ollama server or keys are never called.

### Fixed
- The OpenAI client could not be constructed outside tests with `openai` 3.x (it rejected the `httpx.Timeout` object).
- An approved story could not be edited after its video failed QA (resolved by Edit & re-approve).
- The default subtitle font was *Nirmala UI* on every platform, but only Windows ships it. Linux and macOS now default to *Noto Sans Bengali*; `SUBTITLE_FONT` still overrides it, and `.env.example` no longer sets it.

## [1.0.0] - 2026-12-05

First complete version of the pipeline.

### Added
- FastAPI backend, PostgreSQL schema (12 tables, Alembic migration) and React/Vite/Tailwind dashboard.
- LangGraph workflow with durable PostgresSaver checkpoints: story → scenes → story QA → human approval → media → render → video QA.
- Story Generator, Scene Director (exactly 7 scenes, code-assigned timing), Story QA (rules + LLM review) and Final Video QA (13 checks).
- Mandatory human approval: approve, reject, or request a revision of the whole story or only the scenes.
- Media production: placeholder images, ComfyUI adapter, validated image uploads, Meta MMS Bangla TTS, SRT and burned ASS subtitles, optional music with side-chain ducking.
- FFmpeg renderer: Ken Burns clips, xfade transitions, 1080×1920 H.264/AAC output, fast preview mode.
- JWT authentication, roles, owner scoping, rate limiting, audit log and AI call log.
- Recovery: restart-safe pending approvals, crash recovery on startup and a Retry action.
- PowerShell setup scripts, database backup and restore, and eleven documents.
