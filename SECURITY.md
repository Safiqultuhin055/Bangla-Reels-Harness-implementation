# Security Policy

## Reporting a vulnerability

Please **do not open a public issue** for a security problem.

Use GitHub's private reporting instead: open the repository's **Security** tab and choose **Report a vulnerability**
(`https://github.com/Safiqultuhin055/Bangla-Reels-Harness-implementation/security/advisories/new`).

Include the affected version or commit, the steps to reproduce, and the impact you expect. Never include real API keys, passwords or personal data in a report. You can expect an acknowledgement within a few days. This is a small project run on a best-effort basis, so fix times depend on severity and maintainer availability.

## Supported versions

Only the latest commit on `main` is supported.

## Built-in protections

| Area | Control |
|---|---|
| Authentication | JWT (HS256) bearer tokens, bcrypt password hashing, roles `admin` / `editor` / `viewer` |
| Authorisation | Projects are scoped to their owner (other users get 404); admins see everything; write actions need `editor` or above |
| Approval gate | Enforced server-side in both the API and the pipeline; media cannot be produced from an unapproved story |
| Secrets | Read from environment / `backend/.env` only. The settings API reports whether a key is configured, never its value |
| Media access | Files are served only through signed, single-resource, short-lived URLs (30 minutes by default) |
| Uploads | Size limits, content sniffing (Pillow / ffprobe), decompression-bomb guard, server-generated file names, path-traversal checks |
| Injection | All SQL uses bound parameters through SQLAlchemy. FFmpeg and TTS run with argument lists, never a shell |
| Abuse | Per-client rate limits (in memory), idempotency guards against double clicks, audit log of approvals and edits |

## Handling secrets

- Real keys belong only in `backend/.env`, which is git-ignored. [backend/.env.example](backend/.env.example) contains placeholders only.
- Before committing, check the staged diff for keys, tokens and passwords. If a secret was ever committed, **rotate it immediately**; removing it from a later commit does not remove it from history.
- Delete any plain-text files you used to hand over credentials once the values are in `.env`.
- Do not paste keys into issues, pull requests, logs or test fixtures.

## Deployment checklist

Local development defaults are not safe for a shared or internet-facing server. Before exposing the app:

1. Set a long random `JWT_SECRET` and a strong database password. Create the admin user with a unique password.
2. Restrict `CORS_ORIGINS` to your real front-end origin.
3. Serve over HTTPS behind a reverse proxy and bind uvicorn to localhost.
4. Run a single uvicorn worker. The rate limiter and job slots are in memory.
5. Keep PostgreSQL off the public network and back it up (`scripts/backup-database.ps1`).
6. Remember that story and narration text is sent to the text-AI and voice providers you configure. Choose local providers if content must not leave the machine.
7. Respect third-party licences: the default MMS voice is CC-BY-NC 4.0 (non-commercial), and you are responsible for the rights to any music you upload.

## Known limitations

- The rate limiter and background job runner are single-process.
- There is no built-in password reset flow. Use `python -m app.cli create-user` to set a new password for an existing account.
- Uploaded music and images are checked for type and size, not for copyright or content.
