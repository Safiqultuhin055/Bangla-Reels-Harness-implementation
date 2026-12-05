# Installation on Windows 11

Target machine: Windows 11, 16 GB RAM, Intel Iris Xe, SSD. All commands are **Windows PowerShell**.
Run them from the repository root unless stated otherwise:

```powershell
cd "E:\Python Project\Bangla Reels Harness"
```

## 1. Prerequisites

| Tool | Version | Install (winget) | Check |
|---|---|---|---|
| Python | 3.12+ (3.14 tested) | `winget install Python.Python.3.12` | `py -0` |
| Node.js | 20+ (24 tested) | `winget install OpenJS.NodeJS.LTS` | `node -v` |
| PostgreSQL | 16+ (18 tested) | `winget install PostgreSQL.PostgreSQL.16` | `Get-Service postgresql*` |
| FFmpeg | 6+ full build (8.1 tested) | `winget install Gyan.FFmpeg` | `ffmpeg -version` |
| Git | any | `winget install Git.Git` | `git --version` |

Open a **new** PowerShell window after installing so `PATH` changes apply.
Remember the PostgreSQL superuser (`postgres`) password chosen during installation.

> Docker is **not** required. If you prefer a container database, see `docker-compose.yml` (PostgreSQL 16 on port 5433).

If script execution is blocked, either prefix scripts with `powershell -ExecutionPolicy Bypass -File`, or allow local scripts for your user once:

```powershell
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
```

## 2. Database

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\setup-database.ps1
```

The script:
1. finds `psql.exe` (or pass `-PgBin "C:\Program Files\PostgreSQL\16\bin"`),
2. asks for the `postgres` password (hidden input, never stored),
3. creates role `bangla_reels` with a random 32-character password,
4. creates databases `bangla_reels` and `bangla_reels_test`,
5. writes `DATABASE_URL`, `TEST_DATABASE_URL` and a random `JWT_SECRET` into `backend\.env` (other keys preserved).

Re-running is safe; it rotates the role password and rewrites the two URLs.

## 3. Backend

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\setup-backend.ps1 -WithTTS
```

Creates `backend\.venv`, installs `requirements-dev.txt`, optionally the TTS stack (`requirements-tts.txt`: CPU PyTorch + transformers, ~1 GB), then runs `alembic upgrade head`.

Manual equivalent:

```powershell
cd backend
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pip install -r requirements-tts.txt     # optional, local Bangla voice
.\.venv\Scripts\alembic.exe upgrade head
```

## 4. Configure Ollama Cloud

Edit `backend\.env`:

```ini
OLLAMA_API_KEY=your-key-here
OLLAMA_MODEL=gpt-oss:120b
```

See [OLLAMA_SETUP.md](OLLAMA_SETUP.md) for choosing a model. Verify:

```powershell
cd backend
.\.venv\Scripts\python.exe -m app.cli ollama-test
```

## 5. Create the first user

```powershell
cd backend
.\.venv\Scripts\python.exe -m app.cli create-user --email you@example.com --name "Your Name" --role admin
```

(You are prompted for a password, minimum 10 characters.) Roles: `admin` (settings, users), `editor` (create, generate, approve), `viewer` (read-only).

Optional sample data (two users + three draft projects, no AI calls):

```powershell
.\.venv\Scripts\python.exe -m app.cli seed-dev-data --password "Choose-A-Dev-Password-1"
```

## 6. Check the Bangla voice

```powershell
.\.venv\Scripts\python.exe -m app.cli tts-eval
```

First run downloads `facebook/mms-tts-ben` (~150 MB) into your Hugging Face cache. The WAV is written to `media\temp\tts_eval_mms.wav` — listen to it. See [TTS_SETUP.md](TTS_SETUP.md).

## 7. Run

Terminal 1:

```powershell
.\scripts\start-backend.ps1            # add -Reload while developing
```

Terminal 2:

```powershell
.\scripts\start-frontend.ps1
```

Open http://localhost:5173 and sign in. API docs: http://127.0.0.1:8000/docs.

## 8. Run the tests

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest
```

The suite uses `TEST_DATABASE_URL` (its database name must end in `_test`; all tables there are truncated) and a mocked LLM. It renders real videos with FFmpeg and, if installed, synthesizes real Bangla audio with MMS.

## 9. Production notes

- Set `APP_ENV=production` (the app then refuses to start with a placeholder `JWT_SECRET`).
- Serve the built frontend (`cd frontend; npm run build` → `frontend\dist`) behind a reverse proxy (IIS/Caddy/nginx) with HTTPS, proxying `/api` to uvicorn.
- Keep a single uvicorn worker (in-process job runner and rate limiter). Use `scripts\backup-database.ps1 -IncludeMedia` on a schedule.
- Restrict `CORS_ORIGINS` to your real frontend origin.
