"""Local Bangla text-to-speech engines.

All engines synthesize Bangla only. If the configured engine is unavailable the job FAILS with a
clear message - the system never silently substitutes an English (or any other) voice.

Engines
- mms    : Meta MMS-TTS Bengali (facebook/mms-tts-ben, VITS). CPU friendly, natural-ish quality.
           LICENSE: CC-BY-NC 4.0 (non-commercial). Check before monetising content.
- espeak : espeak-ng with the "bn" voice. Fully offline, GPL, intelligible but robotic.
- piper  : Piper TTS with a user-supplied Bangla .onnx voice (no official Bangla voice ships today).
"""

from __future__ import annotations

import hashlib
import logging
import shutil
import subprocess
import tempfile
import threading
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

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


class TTSEngine(Protocol):
    name: str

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
        return EngineStatus(self.name, True, detail, "good (natural, slightly synthetic)", "CC-BY-NC 4.0 (non-commercial)")

    def _load(self):  # noqa: ANN202
        with self._lock:
            if self.model_id not in self._cache:
                try:
                    from transformers import AutoTokenizer, VitsModel
                except ImportError as exc:
                    raise TTSUnavailableError("MMS engine needs torch + transformers (pip install -r requirements-tts.txt)") from exc
                logger.info("Loading TTS model %s (first run downloads it)", self.model_id)
                try:
                    model = VitsModel.from_pretrained(self.model_id)
                    tokenizer = AutoTokenizer.from_pretrained(self.model_id)
                except Exception as exc:  # noqa: BLE001
                    raise TTSUnavailableError(f"Could not load TTS model {self.model_id}: {type(exc).__name__}: {exc}") from exc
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

    def __init__(self, voice: str | None = None):
        self.voice = voice or get_settings().tts_espeak_voice or "bn"

    def status(self) -> EngineStatus:
        exe = _find_espeak()
        if not exe:
            return EngineStatus(self.name, False, "espeak-ng not installed (see docs/TTS_SETUP.md)", "low (robotic)", "GPL-3.0")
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

    def __init__(self, model_path: str | None = None):
        self.model_path = model_path or get_settings().tts_piper_model_path

    def status(self) -> EngineStatus:
        exe = shutil.which("piper")
        if not exe:
            return EngineStatus(self.name, False, "piper executable not found", "depends on voice", "MIT (engine); voice-specific")
        if not self.model_path or not Path(self.model_path).exists():
            return EngineStatus(self.name, False, "Set TTS_PIPER_MODEL_PATH to a Bangla .onnx voice", "depends on voice",
                                "MIT (engine); voice-specific")
        return EngineStatus(self.name, True, f"voice={Path(self.model_path).name}", "depends on voice", "MIT (engine); voice-specific")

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


ENGINES = {"mms": MMSEngine, "espeak": EspeakEngine, "piper": PiperEngine}


def get_engine(name: str, voice: str = "") -> TTSEngine:
    if name == "mms":
        return MMSEngine()
    if name == "espeak":
        return EspeakEngine(voice or None)
    if name == "piper":
        return PiperEngine(voice or None)
    raise TTSUnavailableError(f"Unknown TTS engine '{name}'")


def evaluate_engines() -> list[EngineStatus]:
    return [cls().status() for cls in ENGINES.values()]
