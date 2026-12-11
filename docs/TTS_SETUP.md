# Bangla Text-to-Speech

## Evaluation on the target PC (December 2026)

| Engine | Bangla support | Installed here | Quality (expected) | Speed on Intel Iris Xe / CPU | Licence | Verdict |
|---|---|---|---|---|---|---|
| **Meta MMS-TTS `facebook/mms-tts-ben`** (VITS, via `transformers`) | Native Bengali script | ✅ (`requirements-tts.txt`) | Natural, clear, slightly synthetic; single female voice | **RTF ≈ 0.27** (13 s of audio in ~3.5 s); first load ~50 s including the ~150 MB download | **CC-BY-NC 4.0, non-commercial** | **Default.** Works offline, tested. |
| espeak-ng (`bn` voice) | Yes | ❌ not installed | Robotic, intelligible | Instant | GPL-3.0 | Fallback for testing pipelines only |
| Piper | Engine yes; **no official Bangla voice** | ❌ | Depends on the voice you supply | Fast | MIT engine; voice licence varies | Use if you obtain or train a Bangla `.onnx` voice |
| **Google Gemini TTS `gemini-3.8-flash-tts`** (cloud, `TTS_ENGINE=gemini`) | Native Bengali; Bangladeshi accent | ✅ (uses `GEMINI_API_KEY`) | **Natural and emotional.** A transcription check returned the input text almost word for word (rated 8/10) | ~3–8 s per scene, network-bound | Gemini API terms; narration text is sent to Google | **Best quality**, but a free key allows only **10 requests per day** (one Reel = 7). Needs billing for regular use |
| Windows SAPI / OneCore | Only English voices on this PC (David, Zira, Mark) | – | – | – | – | **Rejected:** would mean an English voice reading Bangla |
| Coqui XTTS-v2 | No Bengali | – | – | – | – | Not usable |
| AI4Bharat Indic Parler-TTS | Yes (Bengali) | ❌ | High, controllable | Very slow on CPU (0.9B parameters) | Apache-2.0 | Possible future engine on better hardware |

The test suite synthesizes real Bangla with MMS (`tests/test_tts_mms.py`). It checks that the WAV is 16 kHz PCM, has a plausible duration, is audible, that a higher speed gives shorter audio, that output is deterministic, and that non-Bangla text is refused.

**Listen before you decide.** Automated tests cannot judge how natural a voice sounds. Generate samples and listen:

```powershell
cd backend
.\.venv\Scripts\python.exe -m app.cli tts-eval --text "মা প্রতিদিন ভোরে উঠে রান্না করতেন। কেউ জানত না, তিনি নিজে কী খেতেন।"
# -> ..\media\temp\tts_eval_mms.wav
```

Or use **Settings → Preview voice** in the UI.

## ⚠ Licensing

`facebook/mms-tts-ben` is released under **CC-BY-NC 4.0**. You **may not use it for commercial purposes**, and that includes monetised Facebook pages or Reels. For commercial use, choose one of these:

1. A Piper or VITS Bangla voice whose licence allows commercial use (train one, or license one), configured through the `piper` engine.
2. A commercial cloud TTS with Bangla voices (for example Azure `bn-BD` neural voices or Google Cloud TTS `bn-IN`). This is **not implemented**. It would be a paid service, and you would need to approve it. The `TTSEngine` interface (`services/tts/engines.py`) is designed so that a new engine is one small class.

## Gemini voice (cloud)

```ini
TTS_ENGINE=gemini            # or choose "Gemini" in Settings > Voice
GEMINI_API_KEY=...           # same key as the text AI
GEMINI_TTS_MODEL=gemini-3.8-flash-tts
GEMINI_TTS_VOICE=Kore        # prebuilt voice; Settings > Voice override can change it (e.g. Puck, Charon)
```

How the engine behaves (tested on 2026-12-05):
- **Only the narration text is sent.** Style instructions such as "Say warmly: ..." were sometimes spoken aloud (up to 14 s of English before a 6-word line). The model already reads emotionally from the text itself. `systemInstruction` is rejected by the TTS models.
- **Guard:** audio longer than about 3× normal Bangla pace is rejected, so it never reaches a video.
- **Speed:** Gemini has no speed parameter, so `TTS_SPEED` is applied afterwards with FFmpeg `atempo`.
- **Quotas:**
  - A short rate limit (a few seconds) is retried automatically.
  - When the **daily** quota runs out, the job fails immediately with a clear message. Voices already made are kept, so **Retry** continues with the remaining scenes.
- **Parallel requests:** up to 3 scenes are requested at the same time (the engine is network-bound), so the voice step takes roughly a third of the sequential time. The number of requests, and so the daily quota used, is unchanged. `TTS_MAX_CONCURRENCY` changes the limit.
- **Fallback:** the app never switches to another voice on its own. Choose MMS in Settings if you need offline or unlimited synthesis.

## Install

```powershell
cd backend
.\.venv\Scripts\python.exe -m pip install -r requirements-tts.txt     # CPU PyTorch + transformers (~1 GB)
```

The model downloads into the Hugging Face cache (`%USERPROFILE%\.cache\huggingface`) on first use. To pre-download it, run `tts-eval` once.

### espeak-ng (optional)

Download the `.msi` from https://github.com/espeak-ng/espeak-ng/releases, install it, then set:

```ini
TTS_ENGINE=espeak
TTS_ESPEAK_VOICE=bn
```

### Piper (optional)

Install `piper` so it is on `PATH`, then set:

```ini
TTS_ENGINE=piper
TTS_PIPER_MODEL_PATH=C:\voices\bn_BD-voice.onnx
```

## Configuration

| Setting | Where | Default |
|---|---|---|
| Engine | `TTS_ENGINE` or Settings | `mms` |
| Speed | `TTS_SPEED` or Settings (0.7–1.3) | 1.0 |
| Voice override | Settings → Voice (Gemini voice name, espeak voice name or Piper model path) | engine default |
| MMS model id | `TTS_MMS_MODEL` | `facebook/mms-tts-ben` |
| Scenes voiced at the same time | `TTS_MAX_CONCURRENCY` (`0` = engine default, otherwise 1–8; it replaces the engine value) | `0`: Gemini 3, MMS / espeak-ng / Piper 1 |

**Keep MMS at 1.** Its model is not thread-safe, so the engine runs one sentence at a time behind a lock. A higher value only adds idle threads. espeak-ng and Piper are local CPU processes and gain little from parallel runs.

## How narration is produced

1. Narration is split into sentences at `।`, `?` or `!`. Each sentence is synthesized separately with a fixed seed, so the same text always gives the same audio. Sentences are joined with 0.28 s pauses and peak-normalised. Output is a 16 kHz mono WAV.
2. Audio duration is validated: under 0.3 s fails, and audio longer than 1.25× the scene slot produces a warning.
3. Audio is cached by `sha256(engine | voice | speed | text)`. Re-renders reuse it, and changing the narration regenerates it.
4. Media production makes all scene images first, then voices the scenes that need it on a thread pool bounded by the engine's concurrency (see the table above). Each voice is saved in its own short database transaction as soon as it is ready. If one scene fails, no further scene is started, scenes already running finish and are kept, and the job fails with the error of the lowest failed scene number. **Retry** reuses the voices already made.
5. The renderer fits each clip into its scene slot. It speeds audio up by at most 1.25× without changing pitch (`atempo`). If the clip still does not fit, it extends the scene, and Final Video QA reports any overrun beyond the duration tolerance.

**No silent substitution:** if the configured engine is unavailable, media production fails with "TTS engine 'x' is not available … No other voice is substituted automatically."
