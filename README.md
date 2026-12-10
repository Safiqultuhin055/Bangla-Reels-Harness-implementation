# Bangla Reels Harness

AI-powered platform that produces **60-second emotional Bangla Facebook Reels** (1080×1920, 9:16, H.264/AAC MP4) with a mandatory **human approval** step before any media is generated.

```
Brief ─► Story Agent ─► Scene Director (7 scenes) ─► Story QA ─► ⏸ HUMAN APPROVAL ─► Media Agent ─► FFmpeg render ─► Video QA ─► MP4
           (Ollama Cloud)        (Ollama Cloud)       (rules + LLM)    approve / reject /     (images, local      (Ken Burns, xfade,   (ffprobe,
                                                                         request revision      Bangla TTS, subs)   burned Bangla subs)  decode check)
```

| Layer | Technology |
|---|---|
| Backend | Python 3.12+ · FastAPI · Pydantic v2 · SQLAlchemy 2 · Alembic |
| Agents | LangGraph (interrupt/resume, PostgresSaver checkpoints) |
| LLM | OpenAI-compatible API, selectable in Settings: **Gemini** (API key), **Ollama Cloud**, or **local Ollama** (free, offline, slow on CPU) |
| Database | PostgreSQL 16+ (UUID keys, JSONB, partial unique indexes) |
| Voice | Local Bangla TTS — Meta MMS `facebook/mms-tts-ben` (CPU) · espeak-ng · Piper |
| Images | Placeholder cards (built-in) · ComfyUI adapter · user uploads |
| Video | FFmpeg (zoompan, xfade, libass with HarfBuzz Bangla shaping, side-chain music ducking) |
| Frontend | React · TypeScript · Vite · Tailwind CSS |

## Quick start (Windows 11, PowerShell)

```powershell
cd "E:\Python Project\Bangla Reels Harness"

# 1. Database role + databases + backend\.env  (prompts for the postgres superuser password)
powershell -ExecutionPolicy Bypass -File .\scripts\setup-database.ps1

# 2. Backend venv, dependencies (+ local Bangla TTS), migrations
powershell -ExecutionPolicy Bypass -File .\scripts\setup-backend.ps1 -WithTTS

# 3. Choose the text AI in backend\.env (see docs/OLLAMA_SETUP.md)
notepad .\backend\.env        # LLM_PROVIDER=gemini + GEMINI_API_KEY=...   or   LLM_PROVIDER=ollama + OLLAMA_*

# 4. Admin user, then verify integrations
cd backend
.\.venv\Scripts\python.exe -m app.cli create-user --email you@example.com --role admin
.\.venv\Scripts\python.exe -m app.cli ollama-test
.\.venv\Scripts\python.exe -m app.cli tts-eval
cd ..

# 5. Run (two terminals)
.\scripts\start-backend.ps1          # http://127.0.0.1:8000  (API docs: /docs)
.\scripts\start-frontend.ps1         # http://localhost:5173
```

Full step-by-step guide: [docs/INSTALLATION_WINDOWS.md](docs/INSTALLATION_WINDOWS.md).

## Tests

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest                       # mocked LLM, real PostgreSQL + FFmpeg (+ MMS TTS if installed)
$env:RUN_LIVE_OLLAMA="1"; .\.venv\Scripts\python.exe -m pytest tests/integration -m live -s   # real Ollama Cloud calls
```

## Documentation

| Document | Contents |
|---|---|
| [docs/TECHNICAL_INFOGRAPHIC.html](docs/TECHNICAL_INFOGRAPHIC.html) | One-page visual overview: pipeline, LangGraph map, scene timing, agents, engines, usage steps, API (open in a browser) |
| [PROJECT_STATUS.md](PROJECT_STATUS.md) | What is implemented, mocked, pending; test results |
| [docs/SYSTEM_ARCHITECTURE.md](docs/SYSTEM_ARCHITECTURE.md) | Components, data flow, design decisions |
| [docs/AGENT_WORKFLOW.md](docs/AGENT_WORKFLOW.md) | The six agents, LangGraph graph, approval & recovery |
| [docs/DATABASE_DESIGN.md](docs/DATABASE_DESIGN.md) | Tables, indexes, migrations, backup/restore |
| [docs/API_DOCUMENTATION.md](docs/API_DOCUMENTATION.md) | REST endpoints, auth, examples |
| [docs/INSTALLATION_WINDOWS.md](docs/INSTALLATION_WINDOWS.md) | Windows 11 install, step by step |
| [docs/OLLAMA_SETUP.md](docs/OLLAMA_SETUP.md) | Text-AI providers (Gemini, Ollama Cloud, local Ollama), model choice, connection test |
| [docs/TTS_SETUP.md](docs/TTS_SETUP.md) | Bangla voice evaluation, engines, licensing |
| [docs/FFMPEG_SETUP.md](docs/FFMPEG_SETUP.md) | FFmpeg install and render pipeline |
| [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) | Common problems and fixes |

## Important limitations

- **Images**: no local GPU image model is assumed (Intel Iris Xe). Out of the box, scenes use clearly labelled *placeholder* cards; upload your own images per scene or connect ComfyUI. The UI and render manifest always report how many placeholders a video contains.
- **Voice licensing**: the default Bangla voice (Meta MMS) is **CC-BY-NC 4.0 — non-commercial**. For monetised Reels, use a voice with a commercial licence (see [docs/TTS_SETUP.md](docs/TTS_SETUP.md)).
- **Music**: only user-provided audio is mixed; you are responsible for having the rights.
