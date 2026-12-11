"""Bangla subtitle generation (SRT for download/upload, ASS for burning into the video).

Timing: each scene's narration is split into short caption chunks which are distributed over the
*measured* speech span of that scene's TTS audio, proportionally to chunk length. This is accurate
to within a fraction of a second for steady narration. (Word-level forced alignment with Whisper is
an optional future enhancement - Bangla ASR accuracy on synthetic speech is not reliable enough to
justify the extra ~1-3 GB dependency on this hardware.)
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from app.core.config import DEFAULT_SUBTITLE_FONT
from app.services.bangla import split_caption_chunks


@dataclass
class SceneTimeline:
    scene_number: int
    start: float          # scene start on the final timeline (s)
    duration: float       # scene length on the final timeline (s)
    narration: str
    onscreen_text: str
    speech_start: float   # absolute time narration audio starts (s)
    speech_duration: float


@dataclass
class Cue:
    start: float
    end: float
    text: str
    style: str = "Caption"


def build_cues(timeline: list[SceneTimeline], *, include_onscreen: bool = True, max_chars: int = 42) -> list[Cue]:
    cues: list[Cue] = []
    for scene in timeline:
        chunks = split_caption_chunks(scene.narration, max_chars=max_chars)
        if chunks and scene.speech_duration > 0:
            total_chars = sum(len(c) for c in chunks)
            t = scene.speech_start
            scene_end = scene.start + scene.duration
            for chunk in chunks:
                share = scene.speech_duration * (len(chunk) / total_chars)
                start, end = t, min(t + share, scene_end - 0.05)
                if end - start >= 0.3:
                    cues.append(Cue(round(start, 3), round(end, 3), chunk, "Caption"))
                t += share
        if include_onscreen and scene.onscreen_text.strip():
            start = scene.start + 0.25
            end = scene.start + scene.duration - 0.25
            if end - start >= 0.8:
                cues.append(Cue(round(start, 3), round(end, 3), scene.onscreen_text.strip(), "OnScreen"))
    cues.sort(key=lambda c: (c.start, c.style))
    return cues


def _srt_time(t: float) -> str:
    ms = int(round(t * 1000))
    h, rem = divmod(ms, 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def _ass_time(t: float) -> str:
    cs = int(round(t * 100))
    h, rem = divmod(cs, 360_000)
    m, rem = divmod(rem, 6000)
    s, cs = divmod(rem, 100)
    return f"{h:d}:{m:02d}:{s:02d}.{cs:02d}"


def _ass_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("{", "(").replace("}", ")").replace("\n", "\\N")


def write_srt(cues: list[Cue], path: Path) -> Path:
    lines: list[str] = []
    for i, cue in enumerate([c for c in cues if c.style == "Caption"], start=1):
        lines += [str(i), f"{_srt_time(cue.start)} --> {_srt_time(cue.end)}", cue.text, ""]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def write_ass(cues: list[Cue], path: Path, *, font: str = DEFAULT_SUBTITLE_FONT, font_size: int = 62,
              width: int = 1080, height: int = 1920) -> Path:
    onscreen_size = int(font_size * 1.1)
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 0
ScaledBorderAndShadow: yes
YCbCr Matrix: TV.709

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Caption,{font},{font_size},&H00FFFFFF,&H000000FF,&H00101010,&H96000000,-1,0,0,0,100,100,0,0,1,4,2,2,80,80,360,1
Style: OnScreen,{font},{onscreen_size},&H0066DDFF,&H000000FF,&H00101010,&H96000000,-1,0,0,0,100,100,0,0,1,4,3,8,80,80,280,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""  # noqa: E501 - ASS header lines cannot be wrapped
    events = [
        f"Dialogue: {1 if c.style == 'OnScreen' else 0},{_ass_time(c.start)},{_ass_time(c.end)},{c.style},,0,0,0,,"
        f"{{\\fad(250,250)}}{_ass_escape(c.text)}"
        for c in cues
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(header + "\n".join(events) + "\n", encoding="utf-8")
    return path
