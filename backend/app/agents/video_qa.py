"""Agent 6 - Final Video QA. Deterministic validation of the rendered MP4 with ffprobe/ffmpeg."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from app.services import ffmpeg


@dataclass
class VideoExpectations:
    width: int
    height: int
    planned_duration: float        # project target (e.g. 60s)
    timeline_duration: float       # what the renderer actually laid out
    tolerance_seconds: float = 2.0
    expected_scene_count: int = 7
    require_subtitles: bool = True
    min_mean_volume_db: float = -55.0
    full_decode: bool = True


class FinalVideoQAAgent:
    name = "video_qa"

    def run(self, video_path: Path, expect: VideoExpectations, manifest: dict, subtitle_path: Path | None) -> dict:
        checks: list[dict] = []

        def check(name: str, passed: bool, detail: str, critical: bool = True) -> None:
            checks.append({"name": name, "passed": bool(passed), "detail": detail, "critical": critical})

        info = None
        if not video_path.exists() or video_path.stat().st_size == 0:
            check("file_exists", False, "Output file missing or empty")
        else:
            check("file_exists", True, f"{video_path.stat().st_size / 1e6:.1f} MB")
            try:
                info = ffmpeg.media_info(video_path)
                check("container_readable", True, "ffprobe parsed the MP4")
            except ffmpeg.FFmpegError as exc:
                check("container_readable", False, exc.message)

        if info is not None:
            check("video_codec", info.video_codec == "h264", f"video codec = {info.video_codec}")
            check("resolution", (info.width, info.height) == (expect.width, expect.height),
                  f"{info.width}x{info.height} (expected {expect.width}x{expect.height})")
            ratio_ok = info.width and info.height and abs(info.width / info.height - 9 / 16) < 0.01
            check("aspect_ratio", bool(ratio_ok), f"{info.width}:{info.height} (expected 9:16)")
            check("pixel_format", info.pix_fmt == "yuv420p", f"pix_fmt = {info.pix_fmt}", critical=False)
            check("audio_present", info.has_audio, f"audio codec = {info.audio_codec}")
            check("audio_codec", info.audio_codec == "aac", f"audio codec = {info.audio_codec}")
            d_timeline = abs(info.duration - expect.timeline_duration)
            check("duration_matches_render", d_timeline <= 0.5,
                  f"{info.duration:.2f}s vs laid-out {expect.timeline_duration:.2f}s")
            d_target = abs(info.duration - expect.planned_duration)
            check("duration_target", d_target <= expect.tolerance_seconds,
                  f"{info.duration:.2f}s vs target {expect.planned_duration:.0f}s (±{expect.tolerance_seconds:g}s)")

            vol = ffmpeg.mean_volume_db(video_path)
            audible = vol is not None and vol > expect.min_mean_volume_db
            check("audio_audible", audible, f"mean volume {vol if vol is not None else 'n/a'} dB")

            if expect.full_decode:
                errors = ffmpeg.decode_check(video_path)
                check("decode_integrity", not errors, "clean full decode" if not errors else "; ".join(errors[:3]))

        order = manifest.get("scene_order", [])
        check("scene_order", order == list(range(1, expect.expected_scene_count + 1)),
              f"scene order {order}")

        if expect.require_subtitles:
            has_file = bool(subtitle_path and subtitle_path.exists() and subtitle_path.stat().st_size > 0)
            cues = manifest.get("caption_cues", 0)
            burned = manifest.get("subtitles_burned", False)
            check("subtitles", has_file and burned and cues >= expect.expected_scene_count,
                  f"{cues} caption cues, burned={burned}, srt={'yes' if has_file else 'no'}")

        passed = all(c["passed"] for c in checks if c["critical"])
        return {
            "passed": passed,
            "checks": checks,
            "duration": info.duration if info else None,
            "width": info.width if info else None,
            "height": info.height if info else None,
            "video_codec": info.video_codec if info else None,
            "audio_codec": info.audio_codec if info else None,
            "has_audio": info.has_audio if info else False,
            "generated_at": datetime.now(UTC).isoformat(),
        }
