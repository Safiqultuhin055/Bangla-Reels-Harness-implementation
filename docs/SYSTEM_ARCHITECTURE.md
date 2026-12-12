# System Architecture

## Components

```
┌──────────────────────────┐   REST/JSON (Bearer JWT)    ┌──────────────────────────────────────────────┐
│ React + TS + Vite (5173) │ ──────────────────────────► │ FastAPI (uvicorn, 8000)                      │
│ dashboard, editors,      │ ◄── media via short-lived ── │  api/routes  → services → agents/workflows   │
│ approval center, player  │     scoped token URLs        │  BackgroundTasks run long jobs (2 slots)     │
└──────────────────────────┘                              └───────┬───────────────┬──────────────┬───────┘
                                                                  │               │              │
                                       SQLAlchemy 2 (psycopg 3)   │   LangGraph   │  subprocess  │ HTTPS
                                                                  ▼   PostgresSaver▼              ▼
                                            ┌───────────────────────────┐  ┌──────────────┐  ┌──────────────┐
                                            │ PostgreSQL 16+            │  │ FFmpeg/ffprobe│  │ LLM provider │
                                            │  public: app tables       │  │ local TTS     │  │ Gemini/Ollama│
                                            │  langgraph: checkpoints   │  │ ComfyUI (opt) │  └──────────────┘
                                            └───────────────────────────┘  └──────────────┘
                                                         media/ (filesystem): images, audio, subtitles, renders, music, temp
```

## Backend layout (`backend/app`)

| Package | Responsibility |
|---|---|
| `core/` | settings (env + `.env`), logging, JWT/bcrypt, error handlers, rate limiter |
| `database/` | declarative base (UUID PK, timestamps, naming convention), engine/session (pooling, `session_scope`) |
| `models/` | 12 ORM tables (see DATABASE_DESIGN.md) |
| `schemas/` | `ai_outputs.py` (LLM output contracts), `api.py` (REST request/response models) |
| `agents/` | Story Generator, Scene Director, Narration Fitter, Story QA, Final Video QA + prompts (pure: input → validated output) |
| `workflows/` | LangGraph graph, PostgresSaver setup, runner (start/resume/retry/recovery, job slots) |
| `services/` | LLM client (Gemini / Ollama), pipeline steps, TTS engines, image providers, renderer, subtitles, uploads, storage, runtime settings |
| `api/` | auth/role dependencies, route modules |
| `cli.py` | create-user, seed-dev-data, tts-eval, ollama-test |

## Key design decisions

1. **Database is the source of truth for content; graph state is tiny.** LangGraph state holds only IDs and control flags. Nodes read/write PostgreSQL. A human can edit the story and scenes while the graph is paused, and the resumed graph uses the edited content.
2. **Durable human-in-the-loop.** `human_approval` calls `interrupt()`. PostgresSaver checkpoints after every node in the `langgraph` schema, so a pending approval survives restarts. If a thread can no longer accept a decision, `ensure_pending_approval` creates a new thread positioned right after QA (`update_state(as_node="story_qa")`). This takes milliseconds and makes no LLM calls.
3. **Short transactions around slow work.** Every pipeline step follows the same pattern: a short DB transaction, then the LLM, TTS or FFmpeg work outside any transaction, then another short DB transaction to save results. Row-level locks (`SELECT … FOR UPDATE`) plus status checks stop double-clicks from starting duplicate jobs.
4. **Replaceable media services.** `services/deps.py` holds factories for the LLM, TTS and image provider. Production uses the real implementations; tests inject fakes. Image generation, TTS and rendering are separate modules.
5. **No silent substitution.** If the configured Bangla TTS engine is unavailable, the job fails with a clear message. The system never switches to another voice. Placeholder images are always labelled and counted.
6. **Approval gate enforced server-side.** `step_media_production` and `step_render` check that the *current* draft has an `approved` decision. The API checks this as well. Drafts cannot be edited after approval, because editing is only allowed while `awaiting_approval`.
7. **Background jobs.** FastAPI `BackgroundTasks` plus a semaphore limiting CPU-heavy jobs to 2 at a time, as the brief asked ("start with background tasks"). On startup, jobs left running by a crash are marked `failed` with a *Retry* action, which resumes from the last LangGraph checkpoint. A separate worker (RQ/Celery/Arq) is only worth adding for multi-user or multi-machine deployments.

## Request lifecycle example: approve

1. `POST /projects/{id}/approve`: the route checks ownership and status, then makes sure an approval interrupt is pending.
2. It locks the row, re-checks status, inserts an `approvals` row, sets status to `approved`, writes an audit entry and commits.
3. A background task runs `graph.invoke(Command(resume={"decision": "approved", ...}))`.
4. The graph then runs `media_production` → `render_video` → `video_qa`. Each node updates `projects.progress` and `status_message`.
5. The frontend polls `GET /projects/{id}/status` every 2.5 s.

## Security model

- JWT (HS256) bearer auth. Roles are `admin`, `editor` and `viewer`. Projects are scoped to their owner: other users get 404, admins see everything.
- Media files are served only via URLs that carry a token. Each token is signed, valid for one resource (`render:<id>`), and expires after 30 minutes by default.
- Secrets live only in `backend/.env`. The settings API reports only whether each provider key is configured (a boolean) and never the key itself. Responses never contain filesystem paths, only relative media URLs.
- Uploads are checked by size, content-sniffed with Pillow/ffprobe, guarded against decompression bombs, and saved under server-generated file names inside `MEDIA_ROOT`. Path-traversal checks are applied on every file resolve.
- All SQL goes through SQLAlchemy with bound parameters. FFmpeg and TTS are run with argument lists, never a shell.
- Login rate limit is 10/min per IP. AI actions are limited to 60/hour per user. Failed logins are audited and return generic messages, and a dummy bcrypt check keeps response timing the same for unknown users.
- CORS is restricted to `CORS_ORIGINS`. Security headers are set: `nosniff`, `X-Frame-Options: DENY` and `Referrer-Policy`.

## Performance on the target PC (measured)

| Operation | Time |
|---|---|
| Preview render (540×960, 60 s, 7 scenes) | ~5.7–6.6 s: 7 scene clips ~1.7–2.6 s, narration mix + final compose ~4 s |
| Final render (1080×1920) | ~36–40 s: 7 scene clips ~11–14.5 s, final compose ~23–26 s |
| Video QA (includes a full decode) | preview ~1–1.7 s, final ~3.6–4.7 s |
| Placeholder image | ~0.65 s per scene |
| MMS Bangla TTS (cached model, CPU) | 3–8.5 s per scene, ≈ 0.8 s of compute per second of audio; model load 10–57 s |
| Full test suite (144 tests, 2 of them opt-in live tests) | ~2.5–6 min, depending on machine load |

Every step records its own wall-clock time (see *Per-step timings* below), so these numbers can be re-checked on any machine from **Overview → Time breakdown**. The render times are the 2026-12-12 measurement in docs/FFMPEG_SETUP.md (three scene clips at a time vs. one). The final compose (xfade + burned subtitles + x264 `medium`) is the largest single cost, followed by the per-scene Ken Burns clips.

### Per-step timings

Each pipeline step writes `details.duration_s` (seconds, 1 decimal) into the audit entry it already records (`story.generated`, `storyboard.generated`, `qa.completed`, `media.generated`, `render.completed`, `video.validated`); sub-timings (2 decimals) are in `details.timings`. Timing uses `time.perf_counter()` only, so no database session is held during the measured work. `GET /projects/{id}/timings` returns the latest run of each step, and each step logs one `timing step=… duration_s=…` line. In media production, images are made one scene at a time and voices run on a thread pool bounded by the TTS engine's `max_concurrency` (Gemini 3, local engines 1; `TTS_MAX_CONCURRENCY` overrides), so `voices_s` is the wall-clock time of the voice phase rather than the sum of the per-scene `voice_s` values. Each voice worker saves its row in its own short transaction; no session is held during synthesis. In rendering, up to `RENDER_CLIP_WORKERS` scene clips are encoded at the same time (`auto`: logical CPUs ÷ 4, from 1 to 3), so `clips_s` is the wall-clock time of the clip stage; see docs/FFMPEG_SETUP.md.
