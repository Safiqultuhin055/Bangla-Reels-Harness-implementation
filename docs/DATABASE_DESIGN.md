# Database Design

PostgreSQL 16+ (tested on 18.4). The connection uses SQLAlchemy 2 with the psycopg 3 driver (`postgresql+psycopg://`). The pool is configured with `pool_size=5`, `max_overflow=10`, `pool_pre_ping` and `pool_recycle=1800`.

## Conventions

- **Primary keys:** UUID (`gen_random_uuid()` server default, plus `uuid.uuid4` client-side).
- **Timestamps:** `created_at` and `updated_at` are `timestamptz`, server default `now()`. Append-only tables (logs, approvals, audit) have only `created_at`.
- **Enumerations:** stored as `varchar` with `CHECK` constraints instead of PostgreSQL `ENUM` types, which makes migrations simpler.
- **Constraint names:** fixed by a naming convention (`pk_`, `fk_`, `uq_`, `ck_`, `ix_`).
- **Media files:** live on disk under `MEDIA_ROOT`. The tables store only the relative path, size, SHA-256 checksum and metadata.

## Tables

| Table | Purpose | Key columns / constraints |
|---|---|---|
| `users` | Accounts | `email` UNIQUE (lower-cased), `password_hash` (bcrypt, cost 12), `role` CHECK in (admin, editor, viewer), `is_active` |
| `projects` | One Reel brief + workflow state | FK `owner_id → users` (RESTRICT); `status` CHECK (11 states); `duration_seconds` CHECK 30–90; `progress` CHECK 0–100; `workflow_thread_id` UNIQUE; FK `current_story_id → story_drafts` (SET NULL, circular, added after both tables exist); FK `duplicated_from_id → projects`. Indexes on `(owner_id, created_at)` and `status` |
| `story_drafts` | Versioned stories | FK `project_id` (CASCADE); UNIQUE `(project_id, version)`; `source` CHECK in (ai, manual); `qa_report` JSONB, `qa_passed`, `qa_stale`; `revision_feedback`; `social_copy` JSONB (nullable, migration 0002): Facebook post copy of an approved version, `{title, caption, hashtags, generated_at, model}`, plus `error` after a failed regeneration (the copy is kept), or `{error, generated_at}` when no copy exists yet, plus `pending_since` while a job runs |
| `scenes` | 7 timed scenes per draft | FK `story_draft_id` (CASCADE); UNIQUE `(story_draft_id, scene_number)`; CHECK `scene_number ≥ 1`, `duration > 0`, `start_time ≥ 0` |
| `ai_generation_logs` | Every LLM call | agent, model, status CHECK (success, error), attempts, prompt/completion tokens, latency, error, response excerpt. Index `(project_id, created_at)` |
| `approvals` | Human decisions (append-only) | FK `project_id`, `story_draft_id`, `decided_by_id`; `decision` CHECK (approved, rejected, revision_requested); feedback. Index `(project_id, created_at)` |
| `media_assets` | Images, music, subtitle files | `asset_type` CHECK (image, music, subtitle_srt, subtitle_ass); `provider` (placeholder, comfyui, upload, generated); `status`; size, dimensions, duration, checksum, `details` JSONB. **Partial unique index** `(scene_id, asset_type) WHERE is_active AND scene_id IS NOT NULL` allows one active image per scene |
| `voice_assets` | TTS narration per scene | engine, voice, speed, duration, sample rate, `text_sha256` (cache key). **Partial unique index** `(scene_id) WHERE is_active` |
| `video_renders` | Render attempts + QA results | `quality` CHECK (preview, final); `status` CHECK (queued, rendering, validating, completed, failed); `progress`; codecs, resolution, duration, size; `validation_report` and `render_manifest` JSONB. Index `(project_id, created_at)` |
| `workflow_checkpoints` | Index of LangGraph threads per project | `thread_id` UNIQUE; `status` CHECK (running, awaiting_approval, completed, failed, interrupted, cancelled); `current_node`; `last_error` |
| `application_settings` | Non-secret runtime overrides | `key` UNIQUE, `value` JSONB, `updated_by_id`. **Never contains secrets** |
| `audit_logs` | Audit trail (logins, edits, decisions, jobs) | `actor_id`, `project_id`, `action`, `message`, `details` JSONB. Indexes on `created_at` and `(project_id, created_at)` |

### LangGraph checkpoint tables (schema `langgraph`)

LangGraph's `PostgresSaver` creates and migrates `checkpoints`, `checkpoint_blobs`, `checkpoint_writes` and `checkpoint_migrations` by calling `setup()` on first use. They live in their own schema: the connection pool sets `search_path=langgraph`. Alembic excludes them from autogenerate. The initial migration only runs `CREATE SCHEMA IF NOT EXISTS langgraph`.

## Entity relationships

```
users 1─* projects 1─* story_drafts 1─* scenes 1─* media_assets (images)
                │            │                  └─* voice_assets
                │            └─(current_story_id)
                ├─* approvals ─* story_drafts
                ├─* video_renders
                ├─* workflow_checkpoints ── thread_id ──► langgraph.checkpoints
                ├─* ai_generation_logs
                └─* audit_logs
```

## Transactions

- API routes commit explicitly. Background steps use `session_scope()`, which commits on success and rolls back on any exception.
- State-changing actions lock the project row first (`SELECT … FOR UPDATE` with `populate_existing`), then check the status. This means a double-click cannot start two jobs.
- Long operations (LLM, TTS, FFmpeg) never run inside an open transaction.

## Migrations

```powershell
cd backend
.\.venv\Scripts\alembic.exe upgrade head                     # apply
.\.venv\Scripts\alembic.exe current                          # show revision
.\.venv\Scripts\alembic.exe revision --autogenerate -m "add x"   # after model changes (review the file!)
.\.venv\Scripts\alembic.exe downgrade -1                     # roll back one
```

The test suite runs the full `downgrade base → upgrade head` cycle and checks that the models match the migrations exactly (`compare_metadata` must return an empty diff).

## Sample development data

```powershell
.\.venv\Scripts\python.exe -m app.cli seed-dev-data --password "Choose-A-Dev-Password-1"
```

This creates `admin@local.test` and `editor@local.test` (with the password you choose) and three Bangla draft projects. It makes no AI calls.

## Backup and restore

```powershell
.\scripts\backup-database.ps1 -IncludeMedia
.\scripts\restore-database.ps1 -DumpFile .\backups\bangla_reels_20261205_120000.dump
```

- The backup is a `pg_dump` custom-format file. It includes the `langgraph` schema, so pending approvals are kept.
- `-IncludeMedia` also writes `media_<stamp>.zip`. Restore the media folder by unzipping it into `media\`.
- Restoring is **destructive** (`pg_restore --clean`). Stop the backend before you restore.

Manual commands:

```powershell
& "C:\Program Files\PostgreSQL\18\bin\pg_dump.exe" --format=custom --no-owner --file bangla.dump "postgresql://bangla_reels:PASSWORD@localhost:5432/bangla_reels"
& "C:\Program Files\PostgreSQL\18\bin\pg_restore.exe" --clean --if-exists --no-owner --dbname "postgresql://bangla_reels:PASSWORD@localhost:5432/bangla_reels" bangla.dump
```
