"""FFmpeg video renderer for vertical (9:16) Bangla reels.

Pipeline
1. plan      - fit each scene's narration audio into its time slot (gentle speed-up, max 1.25x;
               the scene is extended only if speech still does not fit, which video QA reports).
2. narration - per-scene audio padded/trimmed to the exact scene length, concatenated (48 kHz stereo).
3. clips     - one H.264 clip per scene from its still image with a Ken Burns move (zoompan).
4. compose   - xfade transitions, burned-in ASS subtitles (libass, Bangla shaping via HarfBuzz),
               narration + optional background music with side-chain ducking, H.264/AAC MP4.
Wall-clock seconds of stages 2-4 (and of each scene clip) are returned in RenderResult.timings.
"""

from __future__ import annotations

import json
import logging
import shutil
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path

from app.core.config import DEFAULT_SUBTITLE_FONT
from app.services import ffmpeg
from app.services.subtitles import SceneTimeline, build_cues, write_ass, write_srt

logger = logging.getLogger(__name__)

ProgressFn = Callable[[int, str], None]

QUALITY_PRESETS = {
    "preview": {"width": 540, "height": 960, "fps": 24, "prescale": 1.5, "crf": 28, "preset": "veryfast",
                "clip_crf": 22, "clip_preset": "ultrafast", "audio_bitrate": "128k"},
    "final": {"width": 1080, "height": 1920, "fps": 30, "prescale": 1.5, "crf": 20, "preset": "medium",
              "clip_crf": 16, "clip_preset": "veryfast", "audio_bitrate": "192k"},
}

XFADE_MAP = [
    ("black", "fadeblack"),
    ("white", "fadewhite"),
    ("dissolve", "dissolve"),
    ("slide left", "slideleft"),
    ("slide right", "slideright"),
    ("wipe up", "wipeup"),
    ("wipe", "wipeleft"),
    ("circle", "circleopen"),
]


class RenderError(RuntimeError):
    pass


@dataclass
class RenderScene:
    scene_number: int
    image_path: Path
    planned_duration: float
    voice_path: Path | None
    voice_duration: float
    camera_direction: str = ""
    transition: str = "fade"
    narration: str = ""
    onscreen_text: str = ""


@dataclass
class RenderOptions:
    quality: str = "final"
    transition_seconds: float = 0.5
    music_path: Path | None = None
    music_volume: float = 0.15
    font: str = DEFAULT_SUBTITLE_FONT
    font_size: int = 62
    show_onscreen_text: bool = True
    lead_in: float = 0.25
    tail: float = 0.35
    max_tempo: float = 1.25

    @property
    def preset(self) -> dict:
        return QUALITY_PRESETS[self.quality]


@dataclass
class PlannedScene:
    scene_number: int
    start: float
    duration: float
    tempo: float
    speech_start: float
    speech_duration: float
    extended_by: float = 0.0


@dataclass
class RenderResult:
    output_path: Path
    srt_path: Path
    ass_path: Path
    total_duration: float
    manifest: dict = field(default_factory=dict)
    timings: dict = field(default_factory=dict)  # wall-clock seconds per stage (see render())


def _since(start: float) -> float:
    return round(time.perf_counter() - start, 2)


def xfade_name(transition: str) -> str:
    t = (transition or "").lower()
    for key, name in XFADE_MAP:
        if key in t:
            return name
    return "fade"


def plan_timeline(scenes: list[RenderScene], options: RenderOptions) -> list[PlannedScene]:
    planned: list[PlannedScene] = []
    start = 0.0
    for s in sorted(scenes, key=lambda x: x.scene_number):
        usable = max(s.planned_duration - options.lead_in - options.tail, 0.5)
        tempo = 1.0
        duration = s.planned_duration
        speech = s.voice_duration
        if s.voice_path and speech > usable:
            tempo = min(speech / usable, options.max_tempo)
            speech = speech / tempo
            duration = max(s.planned_duration, round(options.lead_in + speech + options.tail, 3))
        planned.append(
            PlannedScene(
                scene_number=s.scene_number,
                start=round(start, 3),
                duration=round(duration, 3),
                tempo=round(tempo, 4),
                speech_start=round(start + options.lead_in, 3),
                speech_duration=round(speech if s.voice_path else 0.0, 3),
                extended_by=round(duration - s.planned_duration, 3),
            )
        )
        start += duration
    return planned


def _atempo_chain(tempo: float) -> str:
    # atempo accepts 0.5..2.0 per instance; our range (1.0..1.25) needs a single filter.
    return f"atempo={tempo:.4f}" if abs(tempo - 1.0) > 1e-3 else ""


def _zoompan(camera: str, frames: int, w: int, h: int, fps: int) -> str:
    c = (camera or "").lower()
    n = max(frames - 1, 1)
    center_x, center_y = "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)"
    if "zoom out" in c:
        z, x, y = f"1.12-0.12*on/{n}", center_x, center_y
    elif "pan left" in c:
        z, x, y = "1.10", f"(iw-iw/zoom)*(1-on/{n})", center_y
    elif "pan right" in c:
        z, x, y = "1.10", f"(iw-iw/zoom)*on/{n}", center_y
    elif "tilt" in c or "pan up" in c:
        z, x, y = "1.10", center_x, f"(ih-ih/zoom)*(1-on/{n})"
    elif "static" in c:
        z, x, y = f"1+0.03*on/{n}", center_x, center_y
    else:  # default: slow zoom in
        z, x, y = f"1+0.12*on/{n}", center_x, center_y
    return f"zoompan=z='{z}':x='{x}':y='{y}':d={frames}:s={w}x{h}:fps={fps}"


class VideoRenderer:
    def __init__(self, work_dir: Path):
        self.work_dir = work_dir
        self.work_dir.mkdir(parents=True, exist_ok=True)

    def render(
        self,
        scenes: list[RenderScene],
        options: RenderOptions,
        output_path: Path,
        on_progress: ProgressFn | None = None,
    ) -> RenderResult:
        progress = on_progress or (lambda pct, msg: None)
        if not scenes:
            raise RenderError("No scenes to render")
        for s in scenes:
            if not s.image_path.exists():
                raise RenderError(f"Scene {s.scene_number} image is missing")
            if s.voice_path is not None and not s.voice_path.exists():
                raise RenderError(f"Scene {s.scene_number} narration audio is missing")
        if options.music_path is not None and not options.music_path.exists():
            raise RenderError("Background music file is missing")

        scenes = sorted(scenes, key=lambda x: x.scene_number)
        p = options.preset
        w, h, fps = p["width"], p["height"], p["fps"]
        T = options.transition_seconds if len(scenes) > 1 else 0.0

        progress(3, "Planning timeline")
        plan = plan_timeline(scenes, options)
        total = round(sum(ps.duration for ps in plan), 3)

        # ---- subtitles -------------------------------------------------------------
        timeline = [
            SceneTimeline(
                scene_number=s.scene_number, start=ps.start, duration=ps.duration, narration=s.narration,
                onscreen_text=s.onscreen_text, speech_start=ps.speech_start, speech_duration=ps.speech_duration,
            )
            for s, ps in zip(scenes, plan, strict=True)
        ]
        cues = build_cues(timeline, include_onscreen=options.show_onscreen_text)
        ass_path = write_ass(cues, self.work_dir / "subs.ass", font=options.font, font_size=options.font_size,
                             width=1080, height=1920)
        srt_path = write_srt(cues, self.work_dir / "subs.srt")

        # ---- narration track -------------------------------------------------------
        progress(6, "Preparing narration audio")
        t_stage = time.perf_counter()
        scene_audio: list[Path] = []
        for s, ps in zip(scenes, plan, strict=True):
            out = self.work_dir / f"audio_{s.scene_number:02d}.wav"
            if s.voice_path is None:
                ffmpeg.run_ffmpeg(["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", f"{ps.duration:.3f}",
                                   "-c:a", "pcm_s16le", str(out)])
            else:
                filters = [f for f in (
                    "aresample=48000",
                    _atempo_chain(ps.tempo),
                    f"adelay={int(options.lead_in * 1000)}:all=1",
                    "apad",
                    f"atrim=0:{ps.duration:.3f}",
                    "aformat=sample_rates=48000:channel_layouts=stereo",
                ) if f]
                ffmpeg.run_ffmpeg(["-i", str(s.voice_path), "-af", ",".join(filters), "-c:a", "pcm_s16le", str(out)])
            scene_audio.append(out)
        narration_path = self.work_dir / "narration.wav"
        concat_inputs: list[str] = []
        for a in scene_audio:
            concat_inputs += ["-i", str(a)]
        ffmpeg.run_ffmpeg(
            concat_inputs
            + ["-filter_complex",
               "".join(f"[{i}:a]" for i in range(len(scene_audio))) + f"concat=n={len(scene_audio)}:v=0:a=1[a]",
               "-map", "[a]", "-c:a", "pcm_s16le", str(narration_path)]
        )
        timings: dict = {"narration_s": _since(t_stage)}
        progress(15, "Narration ready")

        # ---- per-scene clips ---------------------------------------------------------
        t_stage = time.perf_counter()
        clips: list[Path] = []
        clip_timings: list[dict] = []
        sw, sh = int(w * p["prescale"]) // 2 * 2, int(h * p["prescale"]) // 2 * 2
        for idx, (s, ps) in enumerate(zip(scenes, plan, strict=True)):
            clip_len = ps.duration + (T if idx < len(scenes) - 1 else 0.0)
            frames = max(int(round(clip_len * fps)), 1)
            vf = ",".join([
                f"scale={sw}:{sh}:force_original_aspect_ratio=increase",
                f"crop={sw}:{sh}",
                _zoompan(s.camera_direction, frames, w, h, fps),
                "setsar=1",
                "format=yuv420p",
            ])
            clip = self.work_dir / f"clip_{s.scene_number:02d}.mp4"
            t_clip = time.perf_counter()
            ffmpeg.run_ffmpeg([
                "-i", str(s.image_path), "-vf", vf, "-frames:v", str(frames), "-r", str(fps),
                "-c:v", "libx264", "-preset", p["clip_preset"], "-crf", str(p["clip_crf"]), "-an", str(clip),
            ])
            clips.append(clip)
            clip_timings.append({"scene": s.scene_number, "clip_s": _since(t_clip)})
            progress(15 + int(55 * (idx + 1) / len(scenes)), f"Rendered scene {s.scene_number}/{len(scenes)}")

        timings["clips_s"] = _since(t_stage)

        # ---- final composition ----------------------------------------------------------
        t_stage = time.perf_counter()
        inputs: list[str] = []
        for c in clips:
            inputs += ["-i", str(c)]
        inputs += ["-i", str(narration_path)]
        narr_idx = len(clips)
        music_idx = None
        if options.music_path is not None:
            inputs += ["-stream_loop", "-1", "-i", str(options.music_path)]
            music_idx = narr_idx + 1

        graph: list[str] = []
        if T > 0:
            prev = "[0:v]"
            offset = 0.0
            for i in range(1, len(clips)):
                offset += plan[i - 1].duration
                label = f"[x{i}]"
                graph.append(
                    f"{prev}[{i}:v]xfade=transition={xfade_name(scenes[i - 1].transition)}"
                    f":duration={T:.3f}:offset={offset:.3f}{label}"
                )
                prev = label
            vlast = prev
        else:
            graph.append("".join(f"[{i}:v]" for i in range(len(clips))) + f"concat=n={len(clips)}:v=1:a=0[x0]")
            vlast = "[x0]"
        # ass filter path is relative: ffmpeg runs with cwd=work_dir (avoids Windows drive-letter escaping)
        graph.append(f"{vlast}ass=subs.ass,format=yuv420p[vout]")

        if music_idx is not None:
            fade_start = max(total - 2.0, 0)
            graph.append(f"[{narr_idx}:a]asplit=2[narr][narrsc]")
            graph.append(
                f"[{music_idx}:a]aresample=48000,aformat=sample_rates=48000:channel_layouts=stereo,"
                f"atrim=0:{total:.3f},volume={options.music_volume:.3f},afade=t=in:d=1.5,"
                f"afade=t=out:st={fade_start:.3f}:d=2[music]"
            )
            graph.append("[music][narrsc]sidechaincompress=threshold=0.03:ratio=6:attack=20:release=400[ducked]")
            graph.append("[narr][ducked]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.95[aout]")
        else:
            graph.append(f"[{narr_idx}:a]anull[aout]")

        progress(72, "Composing final video")
        tmp_out = self.work_dir / "final.mp4"
        ffmpeg.run_ffmpeg(
            inputs
            + [
                "-filter_complex", ";".join(graph),
                "-map", "[vout]", "-map", "[aout]",
                "-c:v", "libx264", "-preset", p["preset"], "-crf", str(p["crf"]), "-pix_fmt", "yuv420p",
                "-r", str(fps), "-profile:v", "high",
                "-c:a", "aac", "-b:a", p["audio_bitrate"], "-ar", "48000", "-ac", "2",
                "-t", f"{total:.3f}", "-movflags", "+faststart",
                str(tmp_out),
            ],
            cwd=self.work_dir,
            progress_total_seconds=total,
            on_progress=lambda f: progress(72 + int(24 * f), "Composing final video"),
        )
        output_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(tmp_out), output_path)
        timings["compose_s"] = _since(t_stage)
        timings["scenes"] = clip_timings
        progress(97, "Render complete")

        manifest = {
            "quality": options.quality,
            "width": w,
            "height": h,
            "fps": fps,
            "total_duration": total,
            "transition_seconds": T,
            "scene_order": [s.scene_number for s in scenes],
            "scenes": [
                {**asdict(ps), "transition": xfade_name(s.transition), "camera": s.camera_direction,
                 "has_voice": s.voice_path is not None}
                for s, ps in zip(scenes, plan, strict=True)
            ],
            "caption_cues": sum(1 for c in cues if c.style == "Caption"),
            "onscreen_cues": sum(1 for c in cues if c.style == "OnScreen"),
            "subtitles_burned": bool(cues),
            "has_music": music_idx is not None,
        }
        (self.work_dir / "manifest.json").write_text(
            json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        return RenderResult(output_path=output_path, srt_path=srt_path, ass_path=ass_path, total_duration=total,
                            manifest=manifest, timings=timings)
