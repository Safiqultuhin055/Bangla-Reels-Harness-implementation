# Text AI Setup (Gemini, Ollama Cloud, local Ollama)

The app talks to any **OpenAI-compatible** chat endpoint. Three providers are supported, and an admin can switch between them in **Settings → Story AI**. The switch applies to the next AI step. API keys always stay in `backend\.env`.

| Provider | `LLM_PROVIDER` | Speed (one story: story + 7 scenes + QA) | Cost |
|---|---|---|---|
| Google Gemini | `gemini` | about 1–2 minutes (measured 86 s with `gemini-flash-latest`) | free tier with rate and daily limits; Pro models need billing |
| Ollama Cloud | `ollama` + `OLLAMA_BASE_URL=https://ollama.com/v1` | about 1–3 minutes | needs credits or a plan |
| Local Ollama | `ollama` + `OLLAMA_BASE_URL=http://localhost:11434/v1` | about 30 minutes on a laptop CPU | free, offline |

## Gemini (Google AI API key)

1. Create a key at https://aistudio.google.com/apikey.
2. Add it to `backend\.env` and restart the backend:

```ini
LLM_PROVIDER=gemini
GEMINI_API_KEY=your-key
GEMINI_MODEL=gemini-flash-latest
GEMINI_REASONING_EFFORT=low
```

Notes:
- Endpoint: `https://generativelanguage.googleapis.com/v1beta/openai/`. **List models** shows model ids without the `models/` prefix.
- Free keys work with **Flash** models. Pro models return HTTP 429 ("quota") until billing is enabled, and the app says so.
- On the free tier, Google may use prompts and responses to improve its products. Use a paid key for confidential material.
- Bangla quality was checked with `gemini-flash-latest` (fast) and `gemini-3.8-flash` (slower, very natural).

# Ollama Setup

Ollama Cloud is used **only for text**: the story, the storyboard, and the QA review. It does not generate images, audio, or video. Those are handled by separate local components.

## 1. Create an API key

1. Sign in at https://ollama.com.
2. Open **Settings → Keys** (https://ollama.com/settings/keys) and create a key.
3. Put it in `backend\.env`. Never put it in the frontend or commit it.

```ini
OLLAMA_API_KEY=your-key
OLLAMA_BASE_URL=https://ollama.com/v1
OLLAMA_MODEL=
OLLAMA_TIMEOUT_SECONDS=120
OLLAMA_MAX_RETRIES=3
```

Restart the backend after you edit `.env`.

## 2. Choose a model

The app does **not** assume any model exists in your account. To list what your key can use, run either of these:

```powershell
cd backend
.\.venv\Scripts\python.exe -c "from app.services.llm.ollama_client import build_client; print(build_client(model='').list_models())"
```

or call `GET /api/v1/ollama/models`, or click **Settings → List models** in the UI.

Guidance:
- Pick a **large multilingual model** for good Bangla, such as the larger `gpt-oss`, `deepseek`, `qwen3` or `kimi` cloud variants, if your plan includes them. Small models often mix English into the story or make grammar mistakes; the validators then reject the output and retry, which costs time and quota.
- Set the model in `OLLAMA_MODEL`, or as an admin in **Settings → Model**. The database setting overrides `.env`.
- Thinking or reasoning models work: `<think>` blocks are removed before the JSON is parsed.

## 3. Test the connection

```powershell
.\.venv\Scripts\python.exe -m app.cli ollama-test
```

The test lists your models (this checks the key), confirms the chosen model is listed, and sends a tiny Bangla prompt. You can run the same test from **Settings → Test connection**, or with `GET /api/v1/ollama/test`.

## 4. Live integration test (uses quota)

```powershell
$env:RUN_LIVE_OLLAMA = "1"
.\.venv\Scripts\python.exe -m pytest tests/integration -m live -s
Remove-Item Env:\RUN_LIVE_OLLAMA
```

This runs the real Story → Scene Director → QA chain once and prints the attempts, token usage and QA score.

## Alternative: local Ollama (free, offline, lower quality)

The same OpenAI-compatible client also works with a local Ollama server. Only `.env` changes:

```ini
OLLAMA_BASE_URL=http://localhost:11434/v1
OLLAMA_MODEL=bangla-gemma4          # see below
OLLAMA_TIMEOUT_SECONDS=1200         # CPU generation is slow
OLLAMA_MAX_RETRIES=1
# OLLAMA_API_KEY is not needed for localhost (the cloud key can stay; it is ignored)
```

```powershell
winget install Ollama.Ollama                      # if not installed
ollama pull gemma4:e4b                            # ~small multilingual model that fits 16 GB RAM
# Larger context window so 7-scene JSON is never cut off:
Set-Content -Encoding ascii "$env:TEMP\Modelfile" "FROM gemma4:e4b`nPARAMETER num_ctx 16384"
ollama create bangla-gemma4 -f "$env:TEMP\Modelfile"
```

Restart the backend afterwards. Trade-offs on a laptop CPU without a GPU:
- Each LLM call takes **minutes**, not seconds.
- Small models write weaker Bangla. The validators reject output that mixes in English or breaks the structure, then retry, so some generations fail after 3 attempts.
- Use this for testing. For real Reels, use Ollama Cloud with credits. To switch back, restore `OLLAMA_BASE_URL=https://ollama.com/v1` and a cloud model.

## How calls are made

- The client is the OpenAI Python SDK with `base_url=https://ollama.com/v1` and a Bearer key, using `chat.completions.create`.
- JSON mode (`response_format={"type":"json_object"}`) is requested. If the model rejects it, the app retries without it automatically and remembers that choice for that model.
- **Retries:** the SDK retries 429, 5xx and connection failures with backoff (`OLLAMA_MAX_RETRIES`). Invalid or non-Bangla JSON is retried with the validator's error messages fed back to the model: up to 3 attempts for story and scenes, 2 for QA.
- **Errors** are mapped to clear messages:

| Problem | Message |
|---|---|
| Bad key | "Ollama Cloud rejected the API key" |
| Unknown model | "Model 'x' was not found or is not available to this account" |
| Quota or rate limit | "rate limit / usage quota reached" |
| Timeout | "request timed out" |
| Network or DNS | "Could not reach Ollama Cloud" |

- Every call is recorded in `ai_generation_logs` (model, attempts, tokens, latency) and is visible under **Project → History**.

## Cost control

- Each Reel uses at least 3 LLM calls (story, storyboard, QA). Each revision, and the automatic QA revision, adds more calls.
- Lower **Max automatic QA revisions** (Settings, default 1) to 0 to save quota.
- AI endpoints are rate-limited per user (`RATE_LIMIT_AI_PER_HOUR`, default 60).
- The automated test suite never calls Ollama Cloud. It uses a mocked LLM.
