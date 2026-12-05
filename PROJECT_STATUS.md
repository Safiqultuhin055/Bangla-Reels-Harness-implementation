# Project Status: Bangla Reels Harness

_Last updated: 2026-12-05_

## Summary

The whole pipeline is built and tested end to end: brief → story → 7 scenes → QA → human approval → images + Bangla TTS → FFmpeg render → video QA → download. It runs on PostgreSQL, LangGraph with durable checkpoints, FastAPI and the React dashboard.

**Database: done.** Your local PostgreSQL 18 (port 5432) now has a dedicated `bangla_reels` role, the `bangla_reels` and `bangla_reels_test` databases, and migration `0001` applied. `backend/.env` was written, and the test suite passes against your real test database.

**Text AI: Gemini active, local Ollama kept as an option (2026-12-05).** Settings → Story AI switches between **Local (Ollama)** and **Gemini API key** (`LLM_PROVIDER`, runtime override `llm_provider`). The Gemini key is in `backend/.env` (`GEMINI_API_KEY`, model `gemini-flash-latest`). Live chain (story → 7 scenes → QA) on Gemini: **86 s**, every step valid on the first attempt, QA score 8.6. On this key, Pro models return 429 (free tier) and `gemini-2.5-*` returns 404 (retired).

**Improvements on 2026-12-05 (after the provider switch):**
- **Git:** repository initialised with an initial commit. All secrets are excluded, checked by scanning the staged files for the real values in `.env`.
- **Gemini voice** (`TTS_ENGINE=gemini`): natural, emotional Bangla. A transcription check returned the input text almost exactly (rated 8/10, Bangladeshi accent).
  - The free key allows 10 TTS requests per day, so MMS stays the default.
  - Only the narration is sent, because style prompts were sometimes read aloud. A length guard and a fail-fast daily-quota message are in place.
- **Gemini images:** not possible on this key. Every image model returns 429 (free-tier quota 0), so images stay placeholders until billing is enabled.
- **Narration fitter:** after the Scene Director, any line over its word budget is rewritten by one small request. This avoids failed QA, full storyboard rewrites (≈9 min locally) and videos that overrun the target length.

**Local mode (free, slow).** The cloud account has no credits, so `backend/.env` points to a local Ollama server (`http://localhost:11434/v1`, model `bangla-gemma4-12b`). That model was built from the Gemma-4-12B QAT GGUF already on disk (LM Studio, `E:\Ollama\Models`), with `num_ctx 16384` and `OLLAMA_REASONING_EFFORT=none` (6× faster).
- On this CPU one full story takes about 30 minutes: story ~3 min, 7 scenes ~8 min, QA ~5 min, plus one automatic revision.
- Bangla grammar scored 9/10. Story logic and the 5-second word budget are weaker than a large cloud model.
- First real run ("বাবার পুরোনো জুতা"): the scene-7 narration needed 8.4 s in a 5 s slot, so the video came out at 64.7 s and Video QA correctly failed it. That exposed a dead end: an approved story could not be edited. Fixed with **Edit & re-approve** (`POST /projects/{id}/reopen`) and a clearer Video QA message.
- Also fixed: tests now pin `OLLAMA_BASE_URL` to the cloud default, so a developer's local server is never called.
- A partial `gemma4:e4b` download blob may remain in `E:\Ollama\Models` and can be removed with `ollama rm` or by deleting the partial file.

**Ollama Cloud key: added. Account has no credits.** The key authenticates correctly and lists 27 models. Every chat call, including small and "flash" models, returns **HTTP 402**: "Add usage credits or subscribe: https://ollama.com/plans". The app now reports this clearly (`llm_payment_required`). `OLLAMA_MODEL` is set to `gpt-oss:120b` as a starting point; its Bangla quality is not yet verified. Once credits are added: run the Bangla model comparison, run the live test, then click **Retry** on the failed project.

Bug found during live setup and fixed: openai 3.x rejected the `httpx.Timeout` object, so the client could not be constructed outside tests. Regression tests now cover the default construction path and the 402 mapping.

## Environment found

| Item | Status |
|---|---|
| OS / hardware | Windows 11 Pro, Intel Iris Xe, 32 GB RAM |
| Python | 3.14.4 works. The 3.12 registration is broken (points to a missing `E:\Python\python.exe`), so the venv uses 3.14 |
| Node.js / npm | 24.19 / 11.17 |
| PostgreSQL | 18 service running on 5432 (scram auth; superuser password needed, see above) |
| FFmpeg | 8.1.1 full build (libx264, libass + HarfBuzz, xfade, zoompan) |
| Docker | Installed, daemon not running. Not required |
| Bangla TTS | No Bangla voices on Windows (English only). MMS installed in the venv and working |
| Design prototype | None found in the repository. The UI follows the brief's page list |

## Phase status

| Phase | Status | Notes |
|---|---|---|
| 1. Foundation | ✅ Done | Folder structure, FastAPI, settings, SQLAlchemy 2, Alembic initial migration (12 tables + `langgraph` schema), health check, React/Vite/Tailwind app |
| 2. Ollama Cloud | ✅ Implemented, ⏳ live test pending | OpenAI-compatible client, JSON mode with fallback, validation with feedback and retry, error mapping, connection test, model listing. Live test needs your key |
| 3. Agentic AI | ✅ Done | Story Generator, Scene Director (exactly 7 scenes, code-assigned timing), Story QA (rules + LLM), LangGraph graph with automatic QA revision |
| 4. Human approval | ✅ Done | `interrupt()`/`Command(resume)`, approve / reject / revise (story or scenes), approval history, edits while paused, PostgresSaver persistence, restart-safe, crash recovery and retry |
| 5. Media generation | ✅ Done (images: placeholder) | Placeholder images, ComfyUI adapter (not live-tested, no ComfyUI here), validated per-scene uploads, MMS Bangla TTS (tested), SRT + ASS subtitles, music upload |
| 6. Video rendering | ✅ Done | Ken Burns clips, xfade, burned Bangla subtitles, narration fitting, ducked music, H.264/AAC 1080×1920, preview mode, Final Video QA |
| 7. Finalization | ✅ Mostly done | 112 automated tests passing, security controls, 11 documents, PowerShell scripts. Pending: live Ollama run, your own listening review of the TTS voice |

## Feature matrix

| Feature | State |
|---|---|
| Project CRUD, search, pagination, duplicate | Implemented |
| Story generation (Bangla, validated) | Implemented; tested with mocked LLM |
| Storyboard, 7 scenes, 5/10/10/10/10/10/5 s timing (30–90 s scaling) | Implemented |
| QA report (scores, checks, issues, safety) | Implemented |
| Automatic QA revision (max configurable, default 1) | Implemented |
| Human approval gate (enforced in the API and the pipeline) | Implemented |
| Approval survives restart | Implemented and tested (`test_pending_approval_survives_restart`) |
| Scene image generation | **Placeholder cards** (labelled "PLACEHOLDER IMAGE", counted in the UI and the render). ComfyUI adapter implemented but **not live-tested**. Uploads implemented |
| Local Bangla TTS | Implemented (MMS); espeak-ng and Piper adapters implemented, not installed |
| Subtitles (SRT + burned ASS) | Implemented. Timing is proportional within the measured speech; Whisper forced alignment is **not implemented** (see below) |
| Background music | User upload + side-chain ducking. No bundled music, because of licensing |
| FFmpeg MP4 render (preview/final) | Implemented; real 1080×1920 render produced and validated |
| Final Video QA | Implemented (13 checks) |
| Auth (JWT), roles, owner scoping, rate limits, audit log | Implemented |
| Settings UI (model, TTS, render, subtitles) | Implemented; API key shown only as configured yes/no |
| Publishing to Facebook | **Not implemented** (not in this phase; would also need an approval gate) |

## Test results (actually executed)

`cd backend; .\.venv\Scripts\python.exe -m pytest` on 2026-12-05, against your PostgreSQL 18 (`bangla_reels_test`):

```
112 passed, 2 skipped in 135.91s
```

Live (`RUN_LIVE_OLLAMA=1`, provider Gemini): `2 passed in 86.60s`.

(An earlier run on a temporary cluster gave the same result.)

- **Skipped:** the 2 live Ollama tests (opt-in with `RUN_LIVE_OLLAMA=1`; no key yet).
- **Coverage:**
  - API, auth, roles and ownership
  - validation
  - Ollama client errors and retries (mocked HTTP)
  - JSON extraction
  - AI schema rules
  - timing
  - QA rules
  - full workflow: revision → approval → media → render → video QA → download
  - reject path
  - automatic QA revision
  - storyboard-only revision
  - LLM failure → retry
  - TTS unavailable → no substitution
  - duplicate → re-arm approval
  - Video QA too long → reopen → edit → re-approve (only the edited scene is re-voiced)
  - provider switch (Gemini / Ollama): client construction, request shape, Gemini error mapping, settings API
  - Gemini TTS (mocked HTTP): WAV and raw PCM output, speed, key handling, daily-quota fail-fast, short retry, length guard
  - narration fitter: only overlong scenes are rewritten, partial fixes, second round, fallback to QA revision
  - double-decision guard
  - busy-workflow guard
  - crash after approval → recovery
  - checkpoint persistence across a restart
  - startup recovery
  - upload validation
  - path traversal
  - renderer
  - video QA on good, corrupt and missing files
  - migrations (downgrade/upgrade cycle, model/schema parity, circular FK)
  - real MMS Bangla synthesis
- **Frontend:** `npm run build` (TypeScript typecheck + Vite) passes. Checked against the running backend with headless Edge: no console errors, no horizontal overflow on any page at 390 px.

### Manual verification

- Real run on the temp DB: graph → MMS Bangla voice → **final** render → QA took 54.6 s. The output was a valid 1080×1920 H.264 / AAC 48 kHz file, 60.0 s long, 17 MB, mean narration loudness −20 dB.
- Frames were extracted and inspected. Bangla conjuncts render correctly, and captions are in sync with the scene narration.

## Known limitations and decisions

1. **MMS voice licence is CC-BY-NC 4.0 (non-commercial).** Monetised Reels need another voice (see docs/TTS_SETUP.md). The quality of the voice has not been judged by a human listener; please listen to `media/temp/tts_eval_mms.wav` after running `python -m app.cli tts-eval`.
2. **No GPU image generation** on Intel Iris Xe. The options are placeholder cards, uploads, or a ComfyUI server (CPU ComfyUI takes minutes per image).
3. **Whisper alignment is not used.** Captions are timed proportionally within each scene's measured speech span. Bangla ASR on synthetic speech is unreliable, and Whisper would add 1–3 GB of dependencies on this hardware.
4. **Single-process job runner** (FastAPI BackgroundTasks + 2 slots) and an in-memory rate limiter. Run one uvicorn worker. Switch to a dedicated worker (RQ/Arq) if you need multi-machine scale.
5. **Python 3.14 venv.** All dependencies installed cleanly. Use 3.12 or 3.13 if a future package lacks 3.14 wheels.

## Next steps for you

1. ~~Database setup~~ Done. The admin login `admin@local.test` was created. To reset its password: `python -m app.cli create-user --email admin@local.test --role admin`.
2. Add `OLLAMA_API_KEY` and `OLLAMA_MODEL` to `backend\.env`, then restart the backend.
3. Verify: `.\.venv\Scripts\python.exe -m app.cli ollama-test`, then `$env:RUN_LIVE_OLLAMA="1"; .\.venv\Scripts\python.exe -m pytest tests/integration -m live -s`
4. Start (after a reboot): `.\scripts\start-backend.ps1` and `.\scripts\start-frontend.ps1`, then open http://localhost:5173.
5. Security: `Postgres User pass port.txt` holds the superuser password, `Olama key.txt` the Ollama key and `Google Gimini Key .txt` the Gemini key, all in plain text. Both are git-ignored, but consider deleting them or moving them out of the project folder. The app itself uses only the separate `bangla_reels` role.
