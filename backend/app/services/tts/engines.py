"""Local Bangla text-to-speech engines.

All engines synthesize Bangla only. If the configured engine is unavailable the job FAILS with a
clear message - the system never silently substitutes an English (or any other) voice.

Engines
- mms    : Meta MMS-TTS Bengali (facebook/mms-tts-ben, VITS). CPU friendly, natural-ish quality.
           LICENSE: CC-BY-NC 4.0 (non-commercial). Check before monetising content.
- espeak : espeak-ng with the "bn" voice. Fully offline, GPL, intelligible but robotic.
- piper  : Piper TTS with a user-supplied Bangla .onnx voice (no official Bangla voice ships today).
- gemini : Google Gemini TTS (cloud, needs GEMINI_API_KEY). Natural, expressive Bangla
           (reads emotion from the text). Narration text is sent to Google. Usage follows the Gemini API terms.

Each engine declares ``max_concurrency``: how many scenes media production may synthesize at the same
time with one engine instance. Local engines are CPU-bound (MMS is not thread-safe) and use 1; the
network-bound Gemini engine uses 3. ``TTS_MAX_CONCURRENCY`` replaces the engine value (see
``effective_concurrency``).
"""

from __future__ import annotations

import base64
import hashlib
import logging
import shutil
import subprocess
import tempfile
import threading
import time
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import httpx

from app.core.config import get_settings
from app.services import ffmpeg
from app.services.bangla import is_mostly_bangla, normalize, split_sentences

logger = logging.getLogger(__name__)
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class TTSError(RuntimeError):
    pass


class TTSUnavailableError(TTSError):
    pass


@dataclass
class SynthesisResult:
    path: Path
    duration: float
    sample_rate: int
    voice: str


@dataclass
class EngineStatus:
    name: str
    available: bool
    detail: str
    quality: str
    license: str


# Upper bound for parallel synthesize() calls, whatever an engine or TTS_MAX_CONCURRENCY asks for.
MAX_TTS_CONCURRENCY = 8


class TTSEngine(Protocol):
    name: str
    # Parallel synthesize() calls one instance supports; every engine class sets it (default 1).
    max_concurrency: int

    def status(self) -> EngineStatus: ...

    def synthesize(self, text: str, out_path: Path, speed: float = 1.0) -> SynthesisResult: ...


def _check_text(text: str) -> str:
    text = normalize(text)
    if not text:
        raise TTSError("Narration text is empty")
    if not is_mostly_bangla(text, 0.6):
        raise TTSError("Narration is not Bangla text; refusing to synthesize with a Bangla voice")
    return text


def _write_wav(path: Path, samples, sample_rate: int) -> None:  # noqa: ANN001 - numpy array
    import numpy as np

    pcm = np.clip(samples, -1.0, 1.0)
    pcm = (pcm * 32767).astype(np.int16)
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm.tobytes())


# --------------------------------------------------------------------------- MMS (VITS)
class MMSEngine:
    name = "mms"
    max_concurrency = 1  # CPU torch model, not thread-safe (synthesize() serializes on _lock anyway)
    _cache: dict[str, tuple[object, object]] = {}
    _lock = threading.Lock()

    def __init__(self, model_id: str | None = None):
        self.model_id = model_id or get_settings().tts_mms_model

    def status(self) -> EngineStatus:
        try:
            import torch  # noqa: F401
            import transformers  # noqa: F401
        except ImportError:
            return EngineStatus(self.name, False, "Install optional deps: pip install -r requirements-tts.txt",
                                "good (natural, slightly synthetic)", "CC-BY-NC 4.0 (non-commercial)")
        loaded = self.model_id in self._cache
        detail = f"{self.model_id} ({'loaded' if loaded else 'downloads ~150 MB on first use'})"
        return EngineStatus(self.name, True, detail, "good (natural, slightly synthetic)",
                            "CC-BY-NC 4.0 (non-commercial)")

    def _load(self):  # noqa: ANN202
        with self._lock:
            if self.model_id not in self._cache:
                try:
                    from transformers import AutoTokenizer, VitsModel
                except ImportError as exc:
                    raise TTSUnavailableError(
                        "MMS engine needs torch + transformers (pip install -r requirements-tts.txt)"
                    ) from exc
                logger.info("Loading TTS model %s (first run downloads it)", self.model_id)
                try:
                    model = VitsModel.from_pretrained(self.model_id)
                    tokenizer = AutoTokenizer.from_pretrained(self.model_id)
                except Exception as exc:
                    raise TTSUnavailableError(
                        f"Could not load TTS model {self.model_id}: {type(exc).__name__}: {exc}"
                    ) from exc
                model.eval()
                self._cache[self.model_id] = (model, tokenizer)
            return self._cache[self.model_id]

    def synthesize(self, text: str, out_path: Path, speed: float = 1.0) -> SynthesisResult:
        import numpy as np
        import torch

        text = _check_text(text)
        model, tokenizer = self._load()
        sr = int(model.config.sampling_rate)
        pause = np.zeros(int(sr * 0.28), dtype=np.float32)
        pieces: list = []
        with self._lock:  # model object is not thread-safe
            model.speaking_rate = float(speed)
            for sentence in split_sentences(text) or [text]:
                inputs = tokenizer(sentence, return_tensors="pt")
                if inputs["input_ids"].shape[-1] == 0:
                    continue
                seed = int(hashlib.sha256(sentence.encode("utf-8")).hexdigest()[:8], 16)
                torch.manual_seed(seed)  # deterministic output for identical text
                with torch.no_grad():
                    wav = model(**inputs).waveform[0].cpu().numpy().astype(np.float32)
                pieces.extend([wav, pause])
        if not pieces:
            raise TTSError("Tokenizer produced no input for this text")
        audio = np.concatenate(pieces[:-1])
        peak = float(np.max(np.abs(audio))) or 1.0
        audio = audio / peak * 0.92
        _write_wav(out_path, audio, sr)
        return SynthesisResult(out_path, len(audio) / sr, sr, self.model_id)


# --------------------------------------------------------------------------- espeak-ng
def _find_espeak() -> str | None:
    found = shutil.which("espeak-ng") or shutil.which("espeak")
    if found:
        return found
    for candidate in (r"C:\Program Files\eSpeak NG\espeak-ng.exe", r"C:\Program Files (x86)\eSpeak NG\espeak-ng.exe"):
        if Path(candidate).exists():
            return candidate
    return None


class EspeakEngine:
    name = "espeak"
    max_concurrency = 1  # local CPU process and near-instant: parallel calls gain nothing

    def __init__(self, voice: str | None = None):
        self.voice = voice or get_settings().tts_espeak_voice or "bn"

    def status(self) -> EngineStatus:
        exe = _find_espeak()
        if not exe:
            return EngineStatus(self.name, False, "espeak-ng not installed (see docs/TTS_SETUP.md)", "low (robotic)",
                                "GPL-3.0")
        proc = subprocess.run([exe, f"--voices={self.voice}"], capture_output=True, text=True, timeout=15,
                              creationflags=_NO_WINDOW)
        if self.voice not in proc.stdout:
            return EngineStatus(self.name, False, f"espeak-ng has no '{self.voice}' voice", "low (robotic)", "GPL-3.0")
        return EngineStatus(self.name, True, f"{exe} voice={self.voice}", "low (robotic)", "GPL-3.0")

    def synthesize(self, text: str, out_path: Path, speed: float = 1.0) -> SynthesisResult:
        text = _check_text(text)
        exe = _find_espeak()
        if not exe:
            raise TTSUnavailableError("espeak-ng is not installed")
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as fh:
            fh.write(text)
            text_file = fh.name
        try:
            proc = subprocess.run(
                [exe, "-v", self.voice, "-s", str(int(150 * speed)), "-f", text_file, "-w", str(out_path)],
                capture_output=True, text=True, timeout=120, creationflags=_NO_WINDOW,
            )
        finally:
            Path(text_file).unlink(missing_ok=True)
        if proc.returncode != 0 or not out_path.exists():
            raise TTSError(f"espeak-ng failed: {proc.stderr.strip()[:300]}")
        info = ffmpeg.media_info(out_path)
        return SynthesisResult(out_path, info.duration, info.audio_sample_rate or 22050, f"espeak-ng:{self.voice}")


# --------------------------------------------------------------------------- Piper
class PiperEngine:
    name = "piper"
    max_concurrency = 1  # each call loads the .onnx voice in its own CPU-heavy process

    def __init__(self, model_path: str | None = None):
        self.model_path = model_path or get_settings().tts_piper_model_path

    def status(self) -> EngineStatus:
        exe = shutil.which("piper")
        if not exe:
            return EngineStatus(self.name, False, "piper executable not found", "depends on voice",
                                "MIT (engine); voice-specific")
        if not self.model_path or not Path(self.model_path).exists():
            return EngineStatus(self.name, False, "Set TTS_PIPER_MODEL_PATH to a Bangla .onnx voice",
                                "depends on voice", "MIT (engine); voice-specific")
        return EngineStatus(self.name, True, f"voice={Path(self.model_path).name}", "depends on voice",
                            "MIT (engine); voice-specific")

    def synthesize(self, text: str, out_path: Path, speed: float = 1.0) -> SynthesisResult:
        text = _check_text(text)
        exe = shutil.which("piper")
        if not exe or not self.model_path or not Path(self.model_path).exists():
            raise TTSUnavailableError("Piper is not configured with a Bangla voice model")
        out_path.parent.mkdir(parents=True, exist_ok=True)
        proc = subprocess.run(
            [exe, "--model", self.model_path, "--output_file", str(out_path), "--length_scale", f"{1 / speed:.3f}"],
            input=text, capture_output=True, text=True, encoding="utf-8", timeout=180, creationflags=_NO_WINDOW,
        )
        if proc.returncode != 0 or not out_path.exists():
            raise TTSError(f"piper failed: {proc.stderr.strip()[:300]}")
        info = ffmpeg.media_info(out_path)
        return SynthesisResult(out_path, info.duration, info.audio_sample_rate or 22050, Path(self.model_path).name)


# --------------------------------------------------------------------------- Gemini (cloud)
class GeminiTTSEngine:
    """Google Gemini text-to-speech via the native ``generateContent`` API (responseModalities=AUDIO)."""

    # Only the narration is sent. Style instructions ("Say warmly: ...") were tested and are sometimes spoken
    # aloud (2026-12 probe: up to 14 s of English for a 6-word line); the model already reads emotionally from
    # the text itself. systemInstruction is rejected by the TTS models.
    # Thread-safe: settings are read once in __init__ and never mutated; each call uses only locals and its own
    # output files, and a shared httpx.Client is safe for concurrent requests (httpx.post makes its own client).
    name = "gemini"
    max_concurrency = 3  # network-bound: overlap requests (the daily request quota is the same either way)
    LICENSE = "Gemini API terms (cloud service)"
    QUALITY = "high (natural, expressive)"
    MAX_ATTEMPTS = 4
    MAX_RETRY_WAIT = 60.0  # longer server-requested waits mean a daily quota: fail fast instead

    def __init__(self, voice: str | None = None, model: str | None = None, client: httpx.Client | None = None):
        s = get_settings()
        self.voice = voice or s.gemini_tts_voice or "Kore"
        self.model = model or s.gemini_tts_model
        self._key = s.gemini_api_key.get_secret_value().strip()
        self._url = f"{s.gemini_native_base_url}/models/{self.model}:generateContent"
        self._timeout = s.gemini_timeout_seconds
        self._client = client

    def status(self) -> EngineStatus:  # config check only - never calls the network
        if not self._key:
            return EngineStatus(self.name, False, "Set GEMINI_API_KEY in backend/.env", self.QUALITY, self.LICENSE)
        if not self.model:
            return EngineStatus(self.name, False, "Set GEMINI_TTS_MODEL in backend/.env", self.QUALITY, self.LICENSE)
        return EngineStatus(self.name, True, f"{self.model} voice={self.voice} (cloud; narration is sent to Google)",
                            self.QUALITY, self.LICENSE)

    def synthesize(self, text: str, out_path: Path, speed: float = 1.0) -> SynthesisResult:
        text = _check_text(text)
        if not self._key:
            raise TTSUnavailableError("Gemini TTS needs GEMINI_API_KEY in backend/.env")
        result = self._synthesize_once(text, out_path, speed)
        if not self._plausible(text, result.duration, speed):
            out_path.unlink(missing_ok=True)
            raise TTSError(f"Gemini voice is {result.duration:.1f}s for {len(text.split())} words - far too long; "
                           "the model spoke extra text. Click Retry, or choose another voice engine.")
        return result

    @staticmethod
    def _plausible(text: str, duration: float, speed: float) -> bool:
        """Normal Bangla narration is ~0.4 s/word; >3x that means the model spoke something else as well."""
        return duration <= (2.0 + 1.2 * len(text.split())) / max(speed, 0.5)

    def _synthesize_once(self, text: str, out_path: Path, speed: float) -> SynthesisResult:
        body = {
            "contents": [{"parts": [{"text": text}]}],
            "generationConfig": {
                "responseModalities": ["AUDIO"],
                "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": self.voice}}},
            },
        }
        data = self._post(body)
        try:
            parts = data["candidates"][0]["content"]["parts"]
            inline = next(p["inlineData"] for p in parts if "inlineData" in p)
            audio = base64.b64decode(inline["data"])
        except (KeyError, IndexError, StopIteration, ValueError, TypeError) as exc:
            reason = (data.get("candidates") or [{}])[0].get("finishReason", "unknown")
            raise TTSError(f"Gemini returned no audio (finish reason: {reason})") from exc

        out_path.parent.mkdir(parents=True, exist_ok=True)
        raw_path = out_path if abs(speed - 1.0) < 0.01 else out_path.with_suffix(".raw.wav")
        if audio[:4] == b"RIFF":  # already a WAV file
            raw_path.write_bytes(audio)
        else:  # raw 16-bit PCM, e.g. "audio/L16;codec=pcm;rate=24000"
            mime = inline.get("mimeType", "")
            rate = int(mime.split("rate=")[1].split(";")[0]) if "rate=" in mime else 24000
            with wave.open(str(raw_path), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(rate)
                wf.writeframes(audio)
        if raw_path != out_path:  # Gemini has no speed parameter: apply the configured speed with atempo
            try:
                ffmpeg.run_ffmpeg(["-i", str(raw_path), "-filter:a", f"atempo={speed:.3f}", str(out_path)])
            finally:
                raw_path.unlink(missing_ok=True)
        info = ffmpeg.media_info(out_path)
        return SynthesisResult(out_path, info.duration, info.audio_sample_rate or 24000,
                               f"gemini:{self.model}:{self.voice}")

    def _post(self, body: dict) -> dict:
        headers = {"x-goog-api-key": self._key}  # key in a header: never in the URL, so never in access logs
        for attempt in range(1, self.MAX_ATTEMPTS + 1):
            try:
                if self._client is not None:
                    resp = self._client.post(self._url, headers=headers, json=body, timeout=self._timeout)
                else:
                    resp = httpx.post(self._url, headers=headers, json=body, timeout=self._timeout)
            except httpx.TimeoutException as exc:
                if attempt == self.MAX_ATTEMPTS:
                    raise TTSError("Gemini TTS request timed out") from exc
                continue
            except httpx.HTTPError as exc:
                raise TTSError(f"Could not reach Gemini TTS ({type(exc).__name__}); check the network") from exc
            if resp.status_code == 200:
                return resp.json()
            requested = _retry_delay_seconds(resp)
            if (resp.status_code in (429, 500, 502, 503, 504) and attempt < self.MAX_ATTEMPTS
                    and (requested is None or requested <= self.MAX_RETRY_WAIT)):
                delay = requested or 2.0 * 2 ** attempt
                logger.info("Gemini TTS HTTP %s, retrying in %.0fs (attempt %d)", resp.status_code, delay, attempt)
                _sleep(delay)
                continue
            raise TTSError(_gemini_error_message(resp, self.model, requested))
        raise TTSError("Gemini TTS failed")  # pragma: no cover - the loop always returns or raises


def _sleep(seconds: float) -> None:
    """Wait before a retry. Tests patch this hook, not time.sleep, which other threads share."""
    time.sleep(seconds)


def _retry_delay_seconds(resp: httpx.Response) -> float | None:
    """Read google.rpc.RetryInfo ("retryDelay": "17s") from an error body, if present."""
    try:
        for detail in resp.json().get("error", {}).get("details", []):
            delay = str(detail.get("retryDelay", ""))
            if delay.endswith("s"):
                return float(delay[:-1])
    except (ValueError, AttributeError):
        return None
    return None


def _quota_limit(resp: httpx.Response) -> str | None:
    """quotaValue of a google.rpc.QuotaFailure (e.g. "10" requests per day on the free tier)."""
    try:
        for detail in resp.json().get("error", {}).get("details", []):
            for violation in detail.get("violations", []) or []:
                if violation.get("quotaValue"):
                    return str(violation["quotaValue"])
    except (ValueError, AttributeError):
        return None
    return None


def _gemini_error_message(resp: httpx.Response, model: str, retry_after: float | None = None) -> str:
    try:
        message = str(resp.json().get("error", {}).get("message", ""))
    except ValueError:
        message = ""
    if resp.status_code in (401, 403) or (resp.status_code == 400 and "api key" in message.lower()):
        return "Gemini rejected the API key (check GEMINI_API_KEY)"
    if resp.status_code == 404:
        return f"Gemini TTS model '{model}' was not found (check GEMINI_TTS_MODEL)"
    if resp.status_code == 429:
        limit = _quota_limit(resp)
        if retry_after and retry_after > 60:
            hours = max(1, round(retry_after / 3600))
            cap = f" ({limit} requests per day)" if limit else ""
            return (f"Gemini TTS daily quota used up{cap}; it resets in about {hours} h. Voices already made are kept: "
                    "click Retry later, enable billing on the Gemini key, or switch Settings > Voice to MMS.")
        return "Gemini TTS rate limit reached; try again in a minute"
    return f"Gemini TTS returned HTTP {resp.status_code}: {message[:200]}"


def effective_concurrency(engine: TTSEngine) -> int:
    """Scenes to synthesize at the same time with `engine`, clamped to 1..MAX_TTS_CONCURRENCY.

    TTS_MAX_CONCURRENCY (> 0) replaces the engine's own ``max_concurrency``; 0 keeps it. MMS should stay at 1:
    its model is not thread-safe, so calls are serialized and a higher value only adds threads.
    """
    override = get_settings().tts_max_concurrency
    value = override if override > 0 else getattr(engine, "max_concurrency", 1)
    return max(1, min(MAX_TTS_CONCURRENCY, int(value)))


ENGINES = {"mms": MMSEngine, "espeak": EspeakEngine, "piper": PiperEngine, "gemini": GeminiTTSEngine}


def get_engine(name: str, voice: str = "") -> TTSEngine:
    if name == "mms":
        return MMSEngine()
    if name == "espeak":
        return EspeakEngine(voice or None)
    if name == "piper":
        return PiperEngine(voice or None)
    if name == "gemini":
        return GeminiTTSEngine(voice or None)
    raise TTSUnavailableError(f"Unknown TTS engine '{name}'")


def evaluate_engines() -> list[EngineStatus]:
    return [cls().status() for cls in ENGINES.values()]
