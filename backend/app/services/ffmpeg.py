"""Thin, safe wrappers around ffmpeg / ffprobe.

Commands are always passed as argument lists (never through a shell) to avoid injection.
"""

from __future__ import annotations

import json
import logging
import re
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from app.core.config import get_settings

logger = logging.getLogger(__name__)

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class FFmpegError(RuntimeError):
    def __init__(self, message: str, stderr: str = ""):
        super().__init__(message)
        self.message = message
        self.stderr = stderr[-4000:]


class FFmpegNotFoundError(FFmpegError):
    pass


def ffmpeg_bin() -> str:
    path = get_settings().resolve_ffmpeg()
    if not path:
        raise FFmpegNotFoundError("ffmpeg not found. Install it (see docs/FFMPEG_SETUP.md) or set FFMPEG_PATH.")
    return path


def ffprobe_bin() -> str:
    path = get_settings().resolve_ffprobe()
    if not path:
        raise FFmpegNotFoundError("ffprobe not found. Install FFmpeg (see docs/FFMPEG_SETUP.md) or set FFPROBE_PATH.")
    return path


def version() -> str | None:
    try:
        out = subprocess.run(
            [ffmpeg_bin(), "-hide_banner", "-version"], capture_output=True, text=True, timeout=15,
            creationflags=_NO_WINDOW,
        )
        first = out.stdout.splitlines()[0] if out.stdout else ""
        m = re.search(r"ffmpeg version (\S+)", first)
        return m.group(1) if m else first or None
    except (FFmpegError, OSError, subprocess.SubprocessError):
        return None


def run_ffmpeg(
    args: list[str],
    *,
    cwd: Path | None = None,
    timeout: float = 1800,
    progress_total_seconds: float | None = None,
    on_progress: Callable[[float], None] | None = None,
) -> None:
    """Run ffmpeg with the given arguments. Reports fractional progress (0..1) when requested."""
    cmd = [ffmpeg_bin(), "-hide_banner", "-nostdin", "-y", "-loglevel", "error"]
    if on_progress and progress_total_seconds:
        cmd += ["-progress", "pipe:1", "-nostats"]
    cmd += args
    logger.debug("ffmpeg %s", " ".join(args))

    if not (on_progress and progress_total_seconds):
        try:
            proc = subprocess.run(
                cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=timeout, creationflags=_NO_WINDOW,
            )
        except subprocess.TimeoutExpired as exc:
            raise FFmpegError(f"ffmpeg timed out after {timeout}s") from exc
        if proc.returncode != 0:
            raise FFmpegError(f"ffmpeg failed (exit {proc.returncode}): {_last_line(proc.stderr)}", proc.stderr)
        return

    proc = subprocess.Popen(
        cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
        errors="replace", creationflags=_NO_WINDOW,
    )
    assert proc.stdout is not None
    try:
        for line in proc.stdout:
            if line.startswith("out_time_us=") or line.startswith("out_time_ms="):
                try:
                    micros = int(line.split("=", 1)[1].strip())
                except ValueError:
                    continue
                on_progress(min(1.0, max(0.0, micros / 1_000_000 / progress_total_seconds)))
        stderr = proc.stderr.read() if proc.stderr else ""
        returncode = proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        proc.kill()
        raise FFmpegError(f"ffmpeg timed out after {timeout}s") from exc
    if returncode != 0:
        raise FFmpegError(f"ffmpeg failed (exit {returncode}): {_last_line(stderr)}", stderr)


def _last_line(stderr: str) -> str:
    lines = [ln for ln in (stderr or "").strip().splitlines() if ln.strip()]
    return lines[-1][:400] if lines else "no error output"


def probe(path: Path) -> dict:
    try:
        proc = subprocess.run(
            [ffprobe_bin(), "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
            creationflags=_NO_WINDOW,
        )
    except subprocess.TimeoutExpired as exc:
        raise FFmpegError("ffprobe timed out") from exc
    if proc.returncode != 0:
        raise FFmpegError(f"ffprobe could not read file: {_last_line(proc.stderr)}", proc.stderr)
    return json.loads(proc.stdout or "{}")


@dataclass
class MediaInfo:
    duration: float
    width: int | None
    height: int | None
    video_codec: str | None
    audio_codec: str | None
    audio_sample_rate: int | None
    audio_channels: int | None
    pix_fmt: str | None
    frame_rate: float | None
    size_bytes: int | None

    @property
    def has_video(self) -> bool:
        return self.video_codec is not None

    @property
    def has_audio(self) -> bool:
        return self.audio_codec is not None


def media_info(path: Path) -> MediaInfo:
    data = probe(path)
    fmt = data.get("format", {})
    video = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), None)
    audio = next((s for s in data.get("streams", []) if s.get("codec_type") == "audio"), None)
    fps = None
    if video and video.get("avg_frame_rate") and video["avg_frame_rate"] != "0/0":
        num, _, den = video["avg_frame_rate"].partition("/")
        try:
            fps = float(num) / float(den or 1)
        except (ValueError, ZeroDivisionError):
            fps = None
    return MediaInfo(
        duration=float(fmt.get("duration") or (audio or video or {}).get("duration") or 0.0),
        width=video.get("width") if video else None,
        height=video.get("height") if video else None,
        video_codec=video.get("codec_name") if video else None,
        audio_codec=audio.get("codec_name") if audio else None,
        audio_sample_rate=int(audio["sample_rate"]) if audio and audio.get("sample_rate") else None,
        audio_channels=audio.get("channels") if audio else None,
        pix_fmt=video.get("pix_fmt") if video else None,
        frame_rate=fps,
        size_bytes=int(fmt["size"]) if fmt.get("size") else None,
    )


def audio_duration(path: Path) -> float:
    return media_info(path).duration


def decode_check(path: Path, timeout: float = 600) -> list[str]:
    """Fully decode the file; returns decoder error lines (empty list == clean)."""
    proc = subprocess.run(
        [ffmpeg_bin(), "-hide_banner", "-nostdin", "-v", "error", "-i", str(path), "-f", "null", "-"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
        creationflags=_NO_WINDOW,
    )
    errors = [ln for ln in proc.stderr.splitlines() if ln.strip()]
    if proc.returncode != 0 and not errors:
        errors = [f"decoder exited with code {proc.returncode}"]
    return errors


def mean_volume_db(path: Path, timeout: float = 300) -> float | None:
    proc = subprocess.run(
        [ffmpeg_bin(), "-hide_banner", "-nostdin", "-i", str(path), "-vn", "-af", "volumedetect", "-f", "null", "-"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
        creationflags=_NO_WINDOW,
    )
    m = re.search(r"mean_volume:\s*(-?[\d.]+|-inf) dB", proc.stderr)
    if not m:
        return None
    return float("-inf") if m.group(1) == "-inf" else float(m.group(1))
