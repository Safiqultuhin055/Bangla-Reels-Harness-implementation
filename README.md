# Bangla Reels Harness

[![CI](https://github.com/Safiqultuhin055/Bangla-Reels-Harness-implementation/actions/workflows/ci.yml/badge.svg)](https://github.com/Safiqultuhin055/Bangla-Reels-Harness-implementation/actions/workflows/ci.yml)

> আবেগঘন বাংলা Facebook Reel, ব্রিফ থেকে MP4।

An AI-assisted production pipeline for **60-second emotional Bangla Facebook Reels** (1080×1920, 9:16, H.264/AAC). A short brief goes in. AI agents write the story and exactly seven scenes and check them. **A person must approve** before any voice, image or video work starts. The machine then produces narration, subtitles and a finished MP4, and checks the file itself.

```
Brief ─► Story agent ─► Scene Director ─► Story QA ─► ⏸ HUMAN APPROVAL ─► Media ─► FFmpeg render ─► Video QA ─► MP4
          (LLM)         (7 scenes +       (rules +      approve / reject /   (images,   (Ken Burns,     (ffprobe,
                         narration fit)    LLM review)   request revision     Bangla     xfade, burned   decode,
                                                                              TTS)       Bangla subs)    duration)
```

A one-page visual overview is in [docs/TECHNICAL_INFOGRAPHIC.html](docs/TECHNICAL_INFOGRAPHIC.html) (open it in a browser).

## Contents

- [Key features](#key-features)
- [Tech stack](#tech-stack)
- [Quick start](#quick-start)
- [Configuration](#configuration)
- [Using the app](#using-the-app)
- [Engines and providers](#engines-and-providers)
- [Project structure](#project-structure)
- [Testing](#testing)
- [Documentation](#documentation)
- [Limitations](#limitations)
- [Security](#security)
- [Roadmap](#roadmap)
- [Contributing](#contributing)
- [License](#license)

## Key features

- **Mandatory human approval.** A LangGraph `interrupt()` pauses the workflow. The gate is enforced in the API and again in the pipeline, so media cannot be produced from an unapproved story. A pending approval survives server restarts.
- **Seven scenes, timing set by code.** Scenes are weighted 1 : 2 : 2 : 2 : 2 : 2 : 1 (5 s hook, five 10 s scenes, 5 s ending), scaled for 30–90 s targets. The LLM never decides timing.
- **Bangla-aware validation.** Viewer-facing text must be Bengali script. Narration is checked against a per-scene word budget, and a *narration fitter* rewrites only the lines that are too long.
- **Layered quality checks.** Story QA combines deterministic rules with an LLM review (five scores, safety flag). Video QA runs 13 checks on the MP4 (codec, resolution, audio level, duration, full decode, subtitle cues).
- **Switchable engines.** Text AI (Gemini, Ollama Cloud, local Ollama) and voice (Meta MMS, Gemini TTS, espeak-ng, Piper) are runtime settings stored in the database. Switching needs no restart.
- **Recoverable by design.** Failed jobs keep their completed work. *Retry* resumes from the last checkpoint. *Edit & re-approve* reopens an approved story as a new version when a finished video fails QA for content reasons.
- **Auditable.** Approvals, edits and every AI call (agent, model, attempts, tokens, latency, error) are stored in PostgreSQL.
- **Facebook post copy.** After approval, one click writes a Bangla title, a short caption that ends with a gentle call to action, and 5–12 Bangla and English hashtags, each with a Copy button. It runs on the side and never changes the project's status.
- **No silent substitution.** If the configured voice is unavailable the job fails with a clear message. It never switches voice on its own. Placeholder images are always labelled and counted.

## Tech stack

| Layer | Technology |
|---|---|
| Backend | Python 3.12+ · FastAPI · Pydantic v2 · SQLAlchemy 2 · Alembic |
| Workflow | LangGraph (interrupt/resume, PostgresSaver checkpoints) |
| Text AI | OpenAI-compatible API through the `openai` SDK: Gemini, Ollama Cloud or local Ollama |
| Database | PostgreSQL 16+ (UUID keys, JSONB, partial unique indexes) |
| Voice | Meta MMS `facebook/mms-tts-ben` · Gemini TTS · espeak-ng · Piper |
| Images | Labelled placeholder cards · ComfyUI adapter · user uploads |
| Video | FFmpeg: zoompan, xfade, libass with HarfBuzz Bangla shaping, side-chain music ducking |
| Frontend | React 19 · TypeScript · Vite · Tailwind CSS |

LangGraph runs the workflow. The LangChain library itself is not used; AI calls go through one small client in `backend/app/services/llm/`.

## Quick start

The helper scripts target **Windows 11 + PowerShell**, the platform this project was developed and tested on. The code itself is cross-platform; on Linux or macOS follow the same steps by hand.

**Prerequisites**

| Requirement | Version tested |
|---|---|
| Python | 3.14 (3.12+ required) |
| Node.js / npm | 24 / 11 |
| PostgreSQL | 18 (16+ required) |
| FFmpeg + ffprobe | 8.1, built with libx264, libass and HarfBuzz |
| A text AI | a Gemini API key, an Ollama Cloud key, or a local Ollama install |

```powershell
git clone https://github.com/Safiqultuhin055/Bangla-Reels-Harness-implementation.git
cd Bangla-Reels-Harness-implementation

# 1. Database role + databases + backend\.env (prompts for the postgres superuser password)
powershell -ExecutionPolicy Bypass -File .\scripts\setup-database.ps1

# 2. Backend virtualenv, dependencies (+ local Bangla TTS), migrations
powershell -ExecutionPolicy Bypass -File .\scripts\setup-backend.ps1 -WithTTS

# 3. Choose the text AI in backend\.env (see docs/OLLAMA_SETUP.md)
#      LLM_PROVIDER=gemini  +  GEMINI_API_KEY=...
#      LLM_PROVIDER=ollama  +  OLLAMA_BASE_URL / OLLAMA_API_KEY / OLLAMA_MODEL

# 4. Create an admin user, then verify the integrations
cd backend
.\.venv\Scripts\python.exe -m app.cli create-user --email you@example.com --role admin
.\.venv\Scripts\python.exe -m app.cli ollama-test     # tests the active text AI
.\.venv\Scripts\python.exe -m app.cli tts-eval        # tests the Bangla voices
cd ..

# 5. Run (two terminals)
.\scripts\start-backend.ps1       # API    http://127.0.0.1:8000   (interactive docs at /docs)
.\scripts\start-frontend.ps1      # Web UI http://localhost:5173
```

Full walkthrough, including troubleshooting: [docs/INSTALLATION_WINDOWS.md](docs/INSTALLATION_WINDOWS.md). PostgreSQL can also run in Docker with the optional [docker-compose.yml](docker-compose.yml).

## Configuration

All configuration lives in `backend/.env`, which is **git-ignored**. Copy [backend/.env.example](backend/.env.example) and fill in your own values. Never commit real keys.

| Variable | Purpose |
|---|---|
| `DATABASE_URL`, `TEST_DATABASE_URL` | PostgreSQL connection strings (application and test databases) |
| `JWT_SECRET` | Signing key for login tokens. Use a long random value |
| `LLM_PROVIDER` | `gemini` or `ollama`. Can be overridden later in Settings |
| `GEMINI_API_KEY`, `GEMINI_MODEL` | Gemini text AI |
| `OLLAMA_BASE_URL`, `OLLAMA_API_KEY`, `OLLAMA_MODEL` | Ollama Cloud (`https://ollama.com/v1`) or local (`http://localhost:11434/v1`) |
| `TTS_ENGINE` | `mms`, `gemini`, `espeak` or `piper` |
| `TTS_MAX_CONCURRENCY` | Scenes voiced at the same time. `0` (default) uses the engine's value: Gemini 3, the local engines 1. Keep MMS at 1 |
| `IMAGE_PROVIDER`, `COMFYUI_URL` | `placeholder` (default) or ComfyUI |
| `FFMPEG_PATH`, `FFPROBE_PATH` | Only needed if FFmpeg is not on `PATH` |
| `RENDER_CLIP_WORKERS` | Scene clips encoded at the same time while rendering. `auto` (default): logical CPUs ÷ 4, from 1 to 3; or `1`–`8` |
| `MEDIA_ROOT`, `MAX_UPLOAD_MB` | Where generated files live and the upload size limit |

Most model, voice, render and subtitle options can also be changed at runtime in **Settings**. API keys are never returned by the API; it reports only whether each key is configured.

## Using the app

1. **Sign in** at http://localhost:5173 (roles: `admin`, `editor`, `viewer`).
2. **New project.** Enter the topic, mood, audience and length (30–90 s, default 60).
3. **Generate story.** The story, the seven scenes and the QA report are produced together.
4. **Review.** Read and edit the Story and Storyboard tabs. The scene editor counts narration words as you type; red means the line is too long for its scene (Story QA will fail and the video would overrun). The QA report lists anything it flagged.
5. **Decide** in the Approval tab: *Approve*, *Reject*, or *Request revision* with a note (whole story, or scenes only).
6. **Optional media.** Upload an image per scene and a music track you have the rights to.
7. **Wait for the render.** Media, FFmpeg and Video QA run automatically. The project becomes `completed`. The Overview tab's **Time breakdown** shows how long each step took (per-scene image/voice and render stages included).
8. **Download** the MP4 from the Video tab.
9. **Facebook post.** In the Video tab's *Facebook post* card, click *Generate* (or *Regenerate*). Copy the title, caption and hashtags one by one, or *Copy all* (caption, a blank line, then the hashtags), and paste them into Facebook.

If Video QA fails because of the content (for example a narration longer than its scene), the error names the scenes involved. Use **Edit & re-approve**, shorten them and approve again.

## Engines and providers

| Area | Option | Notes |
|---|---|---|
| Text AI | **Gemini** (API key) | Full story → scenes → QA chain in about 90 s on the free tier |
| | **Ollama Cloud** | OpenAI-compatible API key. Needs account credits |
| | **Local Ollama** | Free and offline. About 30 minutes per story on a CPU-only laptop |
| Voice | **Meta MMS** (default) | Local CPU model. **CC-BY-NC 4.0, non-commercial** |
| | **Gemini TTS** | Most natural. The free tier allows about 10 requests per day, and one Reel needs 7 |
| | **espeak-ng, Piper** | Local and unlimited, more robotic |
| Images | **Placeholder cards** (default) | Clearly labelled, counted in the UI and render manifest |
| | **User uploads** | Per scene, kept across re-renders |
| | **ComfyUI** | Adapter implemented, not live-tested |

Setup guides: [Text AI](docs/OLLAMA_SETUP.md) · [Voice](docs/TTS_SETUP.md) · [FFmpeg](docs/FFMPEG_SETUP.md).

## Project structure

```
.
├── backend/
│   ├── app/
│   │   ├── agents/        Story, Scene Director, Narration Fitter, Story QA, Video QA (input → validated output)
│   │   ├── workflows/     LangGraph graph, PostgresSaver setup, runner (start / resume / retry / recovery)
│   │   ├── services/      pipeline steps, LLM client, TTS engines, renderer, subtitles, uploads, runtime settings
│   │   ├── api/           route modules and auth dependencies
│   │   ├── models/        SQLAlchemy ORM tables
│   │   ├── schemas/       LLM output contracts and REST request/response models
│   │   ├── core/          settings, logging, JWT, error handlers, rate limiter
│   │   ├── database/      engine, sessions, declarative base
│   │   └── cli.py         create-user, seed-dev-data, tts-eval, ollama-test
│   ├── migrations/        Alembic migrations
│   └── tests/             pytest suite (mocked LLM/TTS, real PostgreSQL and FFmpeg)
├── frontend/              React + TypeScript + Vite + Tailwind dashboard
├── scripts/               PowerShell setup, start, backup and restore scripts
├── docs/                  architecture, workflow, API, database, install and troubleshooting guides
├── media/                 generated files (git-ignored; folder skeleton only)
└── docker-compose.yml     optional PostgreSQL container
```

## Testing

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest                       # mocked LLM/TTS, real PostgreSQL and FFmpeg

$env:RUN_LIVE_OLLAMA="1"                                    # opt-in: real calls to the active text AI
.\.venv\Scripts\python.exe -m pytest tests/integration -m live -s

cd ..\frontend
npm run typecheck ; npm run build
```

The last full run passed **142 tests**; the 2 live tests are opt-in and were skipped (144 collected). Tests pin their own environment, so a developer's local Ollama server or API keys are never called. Details are in [PROJECT_STATUS.md](PROJECT_STATUS.md).

**Continuous integration.** [GitHub Actions](.github/workflows/ci.yml) runs on every push to `main` and every pull request, on Ubuntu: `ruff check` and the full pytest suite on Python 3.12 and 3.14 against PostgreSQL 16 and FFmpeg (the MMS voice tests are skipped there because torch is not installed), `npm ci` plus `npm run build` on Node 24, and a gitleaks secret scan. Failures show up as error annotations on the run page, which can be read without signing in. Dependabot opens weekly update pull requests for pip, npm and the workflow's actions (not for `torch`/`transformers`, which CI does not install; see CONTRIBUTING.md).

## Documentation

| Document | Contents |
|---|---|
| [docs/TECHNICAL_INFOGRAPHIC.html](docs/TECHNICAL_INFOGRAPHIC.html) | Visual overview: pipeline, LangGraph map, scene timing, agents, engines, API |
| [docs/SYSTEM_ARCHITECTURE.md](docs/SYSTEM_ARCHITECTURE.md) | Components, data flow, design decisions, security model |
| [docs/AGENT_WORKFLOW.md](docs/AGENT_WORKFLOW.md) | The agents, the LangGraph graph, approval and recovery |
| [docs/DATABASE_DESIGN.md](docs/DATABASE_DESIGN.md) | Tables, indexes, migrations, backup and restore |
| [docs/API_DOCUMENTATION.md](docs/API_DOCUMENTATION.md) | REST endpoints, authentication, examples |
| [docs/INSTALLATION_WINDOWS.md](docs/INSTALLATION_WINDOWS.md) | Step-by-step Windows 11 installation |
| [docs/OLLAMA_SETUP.md](docs/OLLAMA_SETUP.md) | Text AI providers, model choice, connection test |
| [docs/TTS_SETUP.md](docs/TTS_SETUP.md) | Bangla voice evaluation, engines, licensing |
| [docs/FFMPEG_SETUP.md](docs/FFMPEG_SETUP.md) | FFmpeg install and the render pipeline |
| [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) | Common problems and fixes |
| [PROJECT_STATUS.md](PROJECT_STATUS.md) | What is implemented, mocked and pending; test results |
| [CHANGELOG.md](CHANGELOG.md) | Notable changes |
| [CONTRIBUTING.md](CONTRIBUTING.md) · [SECURITY.md](SECURITY.md) | How to contribute; how to report a vulnerability |

## Limitations

- **Images.** No GPU image model is assumed. By default scenes use labelled placeholder cards; upload your own images or connect ComfyUI. Free Gemini keys have no image quota.
- **Voice licensing.** The default voice (Meta MMS) is **CC-BY-NC 4.0, non-commercial**. Use a commercially licensed voice for monetised Reels (see [docs/TTS_SETUP.md](docs/TTS_SETUP.md)). Voice quality has been checked by transcription, not yet by a native listener.
- **Subtitles.** Captions are timed proportionally within each scene's measured speech. Whisper forced alignment is not used.
- **Music.** Only user-provided audio is mixed. You are responsible for having the rights.
- **Scale.** Jobs run in a single process (FastAPI background tasks, two slots) with an in-memory rate limiter. Run one uvicorn worker. A dedicated queue is advisable for multi-user deployments.
- **Publishing.** Posting to Facebook is not implemented. The app writes the post text; you paste it yourself.
- **Platform.** Developed and tested on Windows 11. The setup scripts are PowerShell only.

## Security

- Keep secrets in `backend/.env` only. It is git-ignored; `backend/.env.example` holds placeholders.
- Set a long random `JWT_SECRET` and restrict `CORS_ORIGINS` outside local development.
- Narration text is sent to the configured text-AI and voice providers. Do not use a cloud provider for content that must stay private.

To report a vulnerability, see [SECURITY.md](SECURITY.md).

## Roadmap

Ideas, not commitments:

- Background music chosen automatically by mood (licensed library)
- Posting to Facebook behind its own approval gate (the caption and hashtags are already generated)
- Gemini image generation once billing is enabled on the key
- Predicted video duration shown in the UI before approval
- Dedicated job worker for multi-user deployments
- Linux and macOS setup scripts

## Contributing

Issues and pull requests are welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md) first. In short: run the tests, keep secrets out of commits, and never weaken the human-approval gate.

## License

No license file is included yet. Until the maintainer adds one, default copyright applies and the code is not licensed for reuse. Third-party components keep their own licences; in particular the Meta MMS voice model is CC-BY-NC 4.0.
