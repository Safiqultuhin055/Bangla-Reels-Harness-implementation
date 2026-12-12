# Agent Workflow

## Graph

```
START
  │
  ▼
generate_story ──► direct_scenes ──► story_qa ──┬── passed ──────────────────────────────┐
  ▲                     ▲                       │                                         ▼
  │                     │                       └── failed & auto-revisions left        human_approval  ⏸ interrupt()
  │                revise_scenes ◄── auto_revise ◄┘  (default max 1)                       │
  │                     ▲              (target = story|scenes)                             │
  │                     └──────────── revision_requested (target=scenes) ◄─────────────────┤
  └────────────────────────────────── revision_requested (target=story)  ◄─────────────────┤
                                                                     rejected ──► END ◄────┤
                                                                     approved ─────────────┘
                                                                         ▼
                                              media_production ──► render_video ──► video_qa ──► END
```

Source: `backend/app/workflows/reel_graph.py`. State (`ReelState`) holds only `project_id`, `actor_id`, `story_draft_id`, QA/revision flags, `decision` and `render_id`.

## The six agents

| # | Agent | Code | Input → Output |
|---|---|---|---|
| 1 | **Story Generator** | `agents/story_generator.py` | Project brief (+ revision feedback, previous draft, titles of the user's other stories to avoid repetition) → `StoryOutput`: title, category, audience, hook, summary, full story, climax, ending, moral, shared English `visual_style` |
| 2 | **Scene Director** | `agents/scene_director.py` | Story + timing table with a Bangla word budget per scene → exactly 7 `SceneOutput`s: description, English visual prompt, character description, camera, lighting, mood, Bangla narration, short Bangla on-screen text, transition. **Timing is assigned by code, not by the LLM.** If any narration exceeds its word budget, the **narration fitter** (`agents/narration_fitter.py`) runs right after this agent. It sends one small request that rewrites only those lines; each result is checked by counting words, with up to 2 rounds. This replaces a full storyboard rewrite for the most common QA failure. Gemini took 2.8 s to fix two scenes. |
| 3 | **Story QA** | `agents/story_qa.py` | Story + timed scenes → report. Rule checks: scene count, contiguous timing, Bengali-script ratio, narration words per second (a scene fails above `narration_hard_limit(duration)` words, the same number the scene editor and Approval tab show), duplicate content, on-screen text length. LLM review: 5 scores (0–10), safety flag, issues. **Pass** requires: LLM review available, safe, no critical issue, no major rule issue, average ≥ 6, every score ≥ 4. |
| 4 | **Human Approval** | `reel_graph.human_approval` + `/approve`, `/reject`, `/request-revision` | Pauses the graph with `interrupt()`. Resumed with `Command(resume={decision, feedback, actor_id, target})`. Every decision is stored in `approvals`. |
| 5 | **Media Production** | `services/pipeline.step_media_production` | Images for every scene first (placeholder / ComfyUI; uploads are kept), then the Bangla TTS WAVs (cached by a hash of text, engine, voice and speed) with validation of audio length. Voices run on a thread pool bounded by the engine's `max_concurrency` (Gemini 3, local engines 1; `TTS_MAX_CONCURRENCY` overrides); a failure stops new scenes, keeps finished voices for Retry and reports the lowest failed scene. Fails clearly if TTS is unavailable. |
| 6 | **Final Video QA** | `agents/video_qa.py` | MP4 → checks: file exists, ffprobe readable, H.264, exact resolution, 9:16, yuv420p, AAC audio present, audible (mean volume > −55 dB), duration vs. timeline (±0.5 s) and vs. target (±tolerance, default 2 s), full decode without errors, scene order 1..7, burned subtitles with ≥ 7 caption cues. Project becomes `completed` only if all critical checks pass. |

### Side agent: Facebook post copy

| Agent | Code | Input → Output |
|---|---|---|
| **Social Copy** | `agents/social_copy.py`, run by `pipeline.step_social_copy` | Approved story + its 7 scenes (narration) → `SocialCopyOutput`: Bangla `title` (≤ 80 characters), Bangla `caption` of 2–5 lines (emotional hook first, gentle call to action last, no hashtags, ≤ 600 characters) and 5–12 `hashtags` mixing Bangla and English. |

It is not a graph node. `POST /projects/{id}/social-copy` starts it as a background job (`runner.run_social_copy`, in one of the two job slots) once the current story version is approved, also while media or a render is running. It is side work: it never changes `project.status`. `runner.run_job` would send a failure to `_mark_failed` and mark the whole project failed, so this job has its own wrapper: success stores `{title, caption, hashtags, generated_at, model}` in `story_drafts.social_copy`, a failure adds `error` to an earlier copy (which stays usable) or, with none, stores `{error, generated_at}`, and writes the audit entry `social_copy.failed`. While the job is queued or running the JSON also carries `pending_since`; the API reports it as `pending` / `social_copy_pending` (no extra table). A marker older than 15 minutes is ignored, and startup recovery removes it, so a lost job never blocks the button. The approval gate is checked in the API and again in the step.

Hashtag clean-up is normalising, not rejecting, for cosmetic problems: a missing `#` is added, spaces and punctuation inside a tag are removed (Bangla vowel signs are kept), case-insensitive duplicates are dropped (first spelling kept) and tags beyond the 12th are cut off. Content problems are rejected and fed back to the model: fewer than 5 distinct tags, no Bangla or no English tag, a tag over 40 characters, an English title or caption, hashtags inside the caption, fewer than 2 or more than 5 caption lines (a one-paragraph caption is first split into sentences).

## LLM output validation

- `OllamaCloudClient.generate_structured()` asks for JSON (`response_format=json_object`, with automatic fallback if the model rejects it). It extracts the JSON (strips `<think>` blocks and code fences, tolerates trailing commas) and validates it with Pydantic.
- Viewer-facing fields must be **Bangla script** (Bengali-letter ratio ≥ 60–80 % depending on the field). English answers are rejected.
- If validation fails, the exact validator messages are sent back to the model and the request is retried, up to 3 attempts for story and scenes and 2 for QA, the narration fitter and the Facebook post copy. Truncated output (`finish_reason=length`) is also retried.
- Transport errors (429, 5xx, connection) are retried with backoff by the OpenAI SDK (`OLLAMA_MAX_RETRIES`), then mapped to `LLMAuthError`, `LLMModelNotFoundError`, `LLMRateLimitError`, `LLMTimeoutError`, `LLMConnectionError` or `LLMResponseError`, each with a safe message.
- Every call (success or error) is logged in `ai_generation_logs`: agent, model, attempts, tokens, latency, error, and a response excerpt (≤ 20 kB).

## Project status machine

```
draft ─generate-story─► generating_story ─► awaiting_approval ─approve─► approved ─► generating_media ─► media_ready ─► rendering ─► completed
  ▲                                            │    ▲   │                                                                   │
  │                                            │    │   └─request-revision─► revising ─┘                                    └─ video QA fail ─► failed
  └────────────── generate-story ◄── rejected ◄┘reject                                         any running state ── error ──► failed ─retry─► (resume)
```

The server computes `available_actions` for each status (e.g. `approve`, `edit_story`, `render`, `retry`, `download`, `social_copy`). The UI shows only those buttons. An empty list means a job is running.

## Recovery and retry

| Situation | Behaviour |
|---|---|
| Server restarts while the graph is paused for approval | Nothing is lost. The checkpoint is in PostgreSQL and the next approve/reject resumes it. Covered by `tests/test_persistence.py`. |
| Server restarts mid-job | On startup, `recover_interrupted_jobs()` marks the project `failed` ("server restarted…") and the workflow `interrupted`. **Retry** resumes the graph from the last completed node. A Facebook post copy job in progress only loses its pending marker (the earlier copy is kept, or an error asks to generate again); the project status is not touched. |
| LLM/TTS/FFmpeg error | Project goes to `failed` with the error message. **Retry** chooses one of: resume the graph, restore a pending approval, rerun media and render (if already approved), re-arm the approval checkpoint, or restart. |
| Video QA fails because of content (e.g. narration longer than its scene → `duration_target`) | Retry would render the same content again, so the failure message names the scenes that overran and points to **Edit & re-approve** (`POST /reopen`). It creates a new, unapproved story version; edit it, then approve again. Covered by `test_video_too_long_can_be_reopened_edited_and_reapproved`. |
| Manual re-runs | `generate-storyboard` and `qa` (while awaiting approval); `generate-media` and `render` (after approval). These reuse the same pipeline functions. |
