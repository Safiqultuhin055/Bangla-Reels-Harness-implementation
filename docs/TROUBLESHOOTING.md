# Troubleshooting

## Setup

| Symptom | Cause / fix |
|---|---|
| `running scripts is disabled on this system` | Run with `powershell -ExecutionPolicy Bypass -File .\scripts\x.ps1`, or `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` |
| `py -3.12` → "Unable to create process using 'E:\Python\python.exe'" | A stale Python registration. Use an installed version (`py -0` lists them; 3.14 works), or reinstall 3.12 |
| `psql.exe not found` in setup-database.ps1 | Pass `-PgBin "C:\Program Files\PostgreSQL\<ver>\bin"` |
| `fe_sendauth: no password supplied` / `password authentication failed` | Wrong `postgres` password. Re-run `setup-database.ps1` |
| Health shows `"database": {"ok": false, "detail": "Database is not configured…"}` | `backend\.env` is missing or still has `CHANGE_ME`. Run `setup-database.ps1` |
| `alembic upgrade head` → `RuntimeError: DATABASE_URL is not configured` | Same as above |
| `UnicodeEncodeError: 'charmap' codec` in your own scripts | The Windows console code page can't encode Bangla. The app's CLI and logs force UTF-8; for your own scripts run `$env:PYTHONIOENCODING="utf-8"` |

## Ollama Cloud

| Symptom | Fix |
|---|---|
| Project fails: "OLLAMA_API_KEY is not set in backend/.env" | Add the key and restart the backend, then click **Retry** |
| "Ollama Cloud rejected the API key" | Key revoked or mistyped. Create a new one at https://ollama.com/settings/keys |
| "Model 'x' was not found or is not available to this account" | Use **Settings → List models** and choose one from the list |
| "rate limit / usage quota reached" | Wait, or upgrade your plan. Then **Retry**, which resumes from the last checkpoint |
| "Model output failed validation after 3 attempts" | The model kept producing non-Bangla text, too few scenes, or broken JSON. Use a larger multilingual model. The failing output is in **History → AI generation logs** |
| Requests time out | Raise `OLLAMA_TIMEOUT_SECONDS` (e.g. 240) for slow, large models |

## Voice (TTS)

| Symptom | Fix |
|---|---|
| "TTS engine 'mms' is not available: Install optional deps" | `.\.venv\Scripts\pip.exe install -r requirements-tts.txt` |
| First media generation is slow | MMS downloads about 150 MB once. Pre-load it with `python -m app.cli tts-eval` |
| "Narration is not Bangla text; refusing to synthesize" | Narration was edited into English or transliteration. Write it in Bengali script |
| Warning: narration exceeds the slot | Shorten that scene's narration (the Storyboard tab shows the word budget), or lower the speed setting |
| Video QA fails `duration_target` | Narration could not fit even at 1.25×. Shorten the narration (the scene editor turns red above a scene's limit, and the Approval tab warns before you approve) or raise **Duration tolerance** |

## Rendering

| Symptom | Fix |
|---|---|
| "ffmpeg not found" | Install it (`winget install Gyan.FFmpeg`) and open a new terminal, or set `FFMPEG_PATH`/`FFPROBE_PATH` |
| Bangla subtitles show boxes or broken conjuncts | The font lacks Bengali glyphs, or it is an ANSI (Bijoy) font. Use *Nirmala UI* or *Noto Sans Bengali* |
| `No such filter: 'ass'` / `'xfade'` | You have an "essentials" or old FFmpeg build. Install the full build (6.0+) |
| Render very slow | Use the `preview` quality while iterating. Close other heavy apps. Only 2 heavy jobs run at once by design |
| Video contains "PLACEHOLDER IMAGE" cards | Expected without an image generator. Upload images per scene (Storyboard tab) or configure ComfyUI |

## Workflow

| Symptom | Fix |
|---|---|
| Project stuck in `generating_*` / `rendering` after a crash | The next backend start marks it `failed` ("server restarted…"). Click **Retry** |
| Approve returns 409 "workflow is still running" | A job is still active. Wait for the status poll to finish |
| Approve/Reject buttons missing | Only shown when status is `awaiting_approval`. Check the Overview tab |
| Media URL returns 401 after a long time | Media links expire after 4 h. Reload the page |

## Tests

| Symptom | Fix |
|---|---|
| `Refusing to run: TEST_DATABASE_URL database name must end with '_test'` | Safety guard: the suite truncates every table. Point it at `bangla_reels_test` |
| `TEST_DATABASE_URL is not configured` | Run `setup-database.ps1`, or set `$env:TEST_DATABASE_URL` |
| MMS tests skipped | The TTS stack is not installed. This is expected and optional |

## Where to look

- **Backend log:** the uvicorn console (one line per request, plus job errors with tracebacks).
- **Project → History tab:** AI calls (tokens, latency, errors), the audit trail (pipeline steps show how long they took), and story versions.
- **Project → Overview → Time breakdown** (or `GET /projects/{id}/timings`): seconds per step, per scene and per render stage. The backend log has the same as one `timing step=…` line per step.
- **Failed render artefacts:** `media\temp\<project>\<render>\` (kept on failure; deleted after a successful validation).
