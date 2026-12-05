# Bangla Reels Harness — Frontend

React 19 + TypeScript + Vite + Tailwind CSS v4 dashboard for the FastAPI backend.

## Development (Windows PowerShell)

```powershell
cd frontend
npm install
npm run dev          # http://localhost:5173
```

The dev server proxies `/api/*` to `http://127.0.0.1:8000`, so start the backend first
(`cd backend; .\.venv\Scripts\uvicorn.exe app.main:app --port 8000`). Media URLs returned by
the API (`/api/v1/media/...?token=`) go through the same proxy.

## Configuration

Copy `.env.example` to `.env.local` if needed:

| Variable | Default | Purpose |
|---|---|---|
| `VITE_API_BASE_URL` | *(empty)* | Empty = use the dev proxy / same origin. Set an absolute origin (e.g. `http://127.0.0.1:8000`) to call the API directly; the backend `CORS_ORIGINS` must then include the frontend origin. |
| `VITE_PROXY_TARGET` | `http://127.0.0.1:8000` | Where the dev proxy forwards `/api`. |

No secrets live in the frontend; the Ollama API key stays in `backend/.env`.

## Build

```powershell
npm run build        # tsc -b (type-check) + vite build -> dist/
npm run preview      # serve dist/ on http://localhost:4173 (no /api proxy: set VITE_API_BASE_URL before building)
```

## Structure

- `src/services/api.ts` – fetch wrapper (Bearer token, error mapping, uploads, TTS preview)
- `src/types/api.ts` – mirrors `backend/app/schemas/api.py`
- `src/hooks/` – auth context, status polling, async helpers
- `src/pages/` – Dashboard, New Project, Projects, Settings, Login
- `src/pages/project/` – Overview, Story, Storyboard, Approval Center, Media Production, Video Preview, History tabs
