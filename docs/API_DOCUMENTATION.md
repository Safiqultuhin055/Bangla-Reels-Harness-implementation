# API Documentation

Base URL: `http://127.0.0.1:8000/api/v1`. Interactive docs are at `http://127.0.0.1:8000/docs` (OpenAPI JSON: `/api/v1/openapi.json`).

## Authentication

```http
POST /api/v1/auth/login
{"email": "you@example.com", "password": "..."}
→ 200 {"access_token": "<jwt>", "token_type": "bearer", "expires_in": 43200, "user": {...}}
```

Send `Authorization: Bearer <jwt>` on every request except `/health`, `/auth/login` and media URLs (those carry their own token).

Roles:
- **viewer** can read everything they own.
- **editor** can also create projects, generate, edit, approve, upload, and render.
- **admin** can do everything, plus change settings, manage users, and see all projects.

Other users' projects return **404**.

## Errors

Every error has the same shape:

```json
{"error": {"code": "invalid_state", "message": "Cannot render while project is 'draft'", "details": {}}}
```

| HTTP | code examples |
|---|---|
| 400 | `llm_not_configured`, `tts_unavailable` |
| 401 | `http_error` (missing, invalid or expired token) |
| 403 | `http_error` (insufficient role) |
| 404 | `not_found` |
| 409 | `invalid_state` (action not allowed in the current status, or the workflow is still running) |
| 413 | `file_too_large` |
| 422 | `validation_error`, `invalid_upload`, `not_bangla` |
| 429 | rate limited (`Retry-After` header) |
| 502 | upstream Ollama errors (`llm_auth_failed`, `llm_rate_limited`, …) |
| 500 | `internal_error` (generic message; details only in the server log) |

## Endpoints

### System

Settings (`PUT /settings`, admin) select the text AI with `llm_provider` (`ollama` | `gemini`) and the model per provider (`ollama_model`, `gemini_model`). `GET /settings` reports `llm_providers.{ollama,gemini}.configured` (never the keys).

| Method | Path | Role | Description |
|---|---|---|---|
| GET | `/health` | public | Liveness, DB/FFmpeg check, whether the text-AI provider is configured (`llm`) |
| GET | `/system/status` | viewer | DB, FFmpeg version, active text-AI provider and model (`llm`), TTS availability, image provider, disk |
| GET | `/ollama/test` | editor | Live test of the **active** provider (Gemini or Ollama, from Settings `llm_provider`): list models, then a tiny completion |
| GET | `/ollama/models` | editor | Models visible to the active provider (Gemini ids without the `models/` prefix) |
| GET | `/dashboard/summary` | viewer | Counts by status, recent activity, system status |

### Auth and users
| Method | Path | Role | Description |
|---|---|---|---|
| POST | `/auth/login` | public | Rate limited to 10/min per IP |
| GET | `/auth/me` | any | Current user |
| GET / POST | `/users` | admin | List users or create one |

### Projects
| Method | Path | Role | Status required | Description |
|---|---|---|---|---|
| POST | `/projects` | editor | – | Create a brief. `language` must be `"bn"`; `duration_seconds` 30–90 (default 60) |
| GET | `/projects?status=&q=&page=&page_size=` | viewer | – | List with search and pagination |
| GET | `/projects/{id}` | viewer | – | Full detail: story (with its Facebook post copy, `story.social_copy`), 7 scenes with media URLs, approvals, renders, media progress, `available_actions` |
| PATCH | `/projects/{id}` | editor | draft, rejected | Edit the brief |
| POST | `/projects/{id}/duplicate?include_story=true` | editor | – | Copy the project. With a story, the copy waits for its own approval |
| GET | `/projects/{id}/status` | viewer | – | Lightweight poll: status, progress, workflow node, media counts, latest render, actions, `social_copy_pending` |
| GET | `/projects/{id}/history` | viewer | – | Story versions, AI generation logs, audit trail, approvals. Audit entries of pipeline steps carry `duration_s` |
| GET | `/projects/{id}/timings` | viewer | – | Seconds spent in the most recent run of each pipeline step: `{steps: [{step, label, duration_s, at, details}], total_s}` in pipeline order (`story`, `scenes`, `story_qa`, `media`, `render`, `video_qa`). Steps not run yet are omitted. `details.timings` holds sub-timings: `scene_director_s` / `narration_fitter_s`; `images_s` / `voices_s` (wall-clock of the voice phase; scenes may be voiced in parallel, so it can be less than the sum of per-scene values) and per-scene `image_s` / `voice_s` (`null` = reused); `media.generated` details also carry `voice_concurrency`; `narration_s` / `clips_s` (wall-clock of the clip stage; clips may be encoded in parallel) / `compose_s` and per-scene `clip_s`; `render.completed` details also carry `clip_workers` |

### Workflow actions (return **202** + `JobAccepted`; poll `/status`)
| Method | Path | Status required | Description |
|---|---|---|---|
| POST | `/projects/{id}/generate-story` | draft, rejected, failed (no story) | Starts the LangGraph workflow: story → 7 scenes → QA → pauses for approval |
| POST | `/projects/{id}/generate-storyboard` | awaiting_approval | Regenerates the scenes from the current story (body `{"feedback": "..."}` optional), then re-runs QA |
| POST | `/projects/{id}/qa` | awaiting_approval | Re-runs QA, e.g. after manual edits |
| POST | `/projects/{id}/approve` | awaiting_approval | Body `{"feedback": ""}`. Resumes the graph: media → render → video QA |
| POST | `/projects/{id}/reject` | awaiting_approval | Ends the workflow |
| POST | `/projects/{id}/request-revision` | awaiting_approval | Body `{"feedback": "...", "target": "story"\|"scenes"}`. Creates a new draft version and pauses again |
| POST | `/projects/{id}/generate-media` | media_ready, completed, failed (+ approved draft, workflow idle) | Body `{"regenerate_images": false, "regenerate_voice": false, "render_after": true, "quality": "preview"\|"final"\|null}` |
| POST | `/projects/{id}/render` | media_ready, completed, failed (+ all media ready) | Body `{"quality": "preview"\|"final"\|null}`. Renders, then validates |
| POST | `/projects/{id}/retry` | failed | Resumes from the last checkpoint, or picks the right recovery step |
| POST | `/projects/{id}/reopen` | failed / media_ready / completed, current story approved | Copies the approved story into a new version (scenes, QA report, and active images/voices are carried over) and sets `awaiting_approval`. The approved version is kept. The new version must be approved again; only edited narration is re-voiced |
| POST | `/projects/{id}/social-copy` | any, once the current story is approved | Writes the Facebook post copy for the Reel (see below). Editor role and the AI rate limit. Side work: the project status is never changed |

### Facebook post copy

`POST /projects/{id}/social-copy` returns **202** `JobAccepted` (its `status` is the unchanged project status). It is refused with **409** `invalid_state` when the current story version has no approval (draft, awaiting approval, after *Edit & re-approve*) or when a copy is already being written. It is accepted while media or a render is running; `available_actions` lists `social_copy` only when the project is idle (`media_ready`, `completed`, `failed`) and no copy job is pending.

The result is stored on the story version and returned in `GET /projects/{id}` as `story.social_copy`:

```json
{"title": "মায়ের না-পাঠানো চিঠি",
 "caption": "একটি চিঠি, যা মা কখনো পাঠাননি।\nপ্রবাসে থাকা রাহাত জানত না…\nআপনার মায়ের সাথে শেষ কবে মন খুলে কথা বলেছেন? কমেন্টে লিখুন।",
 "hashtags": ["#মায়েরভালোবাসা", "#বাংলাগল্প", "#BanglaStory", "#reels", "#MotherLove"],
 "generated_at": "2026-12-12T10:00:00+00:00", "model": "gemini-flash-latest", "error": null, "pending": false}
```

- `title`: Bangla, at most 80 characters. `caption`: Bangla, 2–5 lines separated by `\n` (hook first, gentle call to action last), no hashtags, at most 600 characters. `hashtags`: 5–12, each `#` + one word without spaces, at least one Bangla and one English tag.
- `pending` is `true` while the job is queued or running; the previous copy, if any, is still returned. `GET /status` carries the same flag as `social_copy_pending`, so a client can poll it and reload the detail when it turns `false`.
- If the AI call fails, `error` is set. An earlier copy is kept next to it (its `generated_at` still dates that copy), so a failed *Regenerate* never removes a usable post; with no earlier copy only `error` and `generated_at` (the time of the failure) are set. The next successful run clears `error`. The project status, its video and `status_message` are untouched. The call (success or error) is logged in `ai_generation_logs` (agent `social_copy`), and the audit trail gets `social_copy.generated` (with `duration_s`) or `social_copy.failed`.
- `social_copy` is `null` until the first generation. A new story version (revision, *Edit & re-approve*) starts without one.

### Human edits (only while `awaiting_approval`)
| Method | Path | Description |
|---|---|---|
| PATCH | `/projects/{id}/story` | Any of title, hook, summary, full_story, emotional_climax, ending, moral_message, visual_style. Bangla is enforced on viewer-facing fields. Marks QA as stale |
| PATCH | `/projects/{id}/scenes/{scene_id}` | Any scene field. Narration and subtitle must be Bangla. Subtitle ≤ 80 characters. Returns the updated scene |

Every scene in a response also carries its narration word budget, computed from `narration` and `duration`: `word_count`, `word_budget_min` / `word_budget_max` (recommended range) and `word_hard_limit` (Story QA fails the scene above it, and the voice-over would overrun the video). The dashboard shows these values; it does not recompute the budget.

### Uploads (multipart `file`)
| Method | Path | Rules |
|---|---|---|
| POST | `/projects/{id}/scenes/{scene_id}/image` | PNG, JPEG or WebP. Shortest side ≥ 480 px, ≤ 50 MP, ≤ `MAX_UPLOAD_MB`. Content is sniffed, then the image is centre-cropped to 1080×1920 |
| POST / DELETE | `/projects/{id}/music` | mp3, wav, m4a, aac, ogg or flac. Must have an audio stream and be ≥ 5 s. You are responsible for having the licence |

### Media and download
| Method | Path | Description |
|---|---|---|
| GET | `/media/{asset\|voice\|render}/{id}?token=…[&download=1]` | URLs come ready-made in API responses. The token is valid for that single resource for 4 h |
| GET | `/projects/{id}/download[?quality=final]` | Bearer auth. Latest **validated** MP4 as an attachment |

### Settings and TTS
| Method | Path | Role | Description |
|---|---|---|---|
| GET | `/settings` | viewer | Runtime settings, public environment values, `ollama_api_key_configured` (boolean only), TTS engine table, FFmpeg and storage info |
| PUT | `/settings` | admin | Partial update. Unknown keys (e.g. `ollama_api_key`) → 422 |
| GET | `/tts/engines` | viewer | Availability, quality and licence of each engine |
| POST | `/tts/preview` | editor | `{"text": "বাংলা লেখা", "engine": "mms", "speed": 1.0}` → `audio/wav` |

## Example session (PowerShell)

```powershell
$B = "http://127.0.0.1:8000/api/v1"
$tok = (Invoke-RestMethod -Method Post "$B/auth/login" -ContentType "application/json" `
        -Body '{"email":"you@example.com","password":"YOUR-PASSWORD"}').access_token
$H = @{ Authorization = "Bearer $tok" }
$p = Invoke-RestMethod -Method Post "$B/projects" -Headers $H -ContentType "application/json; charset=utf-8" `
     -Body ([Text.Encoding]::UTF8.GetBytes('{"title":"মায়ের শেষ চিঠি","topic":"A son abroad finds his late mother''s unsent letter"}'))
Invoke-RestMethod -Method Post "$B/projects/$($p.id)/generate-story" -Headers $H
Invoke-RestMethod "$B/projects/$($p.id)/status" -Headers $H          # repeat until awaiting_approval
Invoke-RestMethod -Method Post "$B/projects/$($p.id)/approve" -Headers $H -ContentType "application/json" -Body '{"feedback":""}'
Invoke-WebRequest "$B/projects/$($p.id)/download" -Headers $H -OutFile reel.mp4   # once completed
```
