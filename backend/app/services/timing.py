"""Scene timing templates.

Default 60-second reel = 7 scenes: 5s hook, five 10s body scenes, 5s ending.
Other durations (30-90s) scale the same 1:2:2:2:2:2:1 weighting so the structure is preserved.
"""

from __future__ import annotations

from dataclasses import dataclass

SCENE_COUNT = 7
SCENE_WEIGHTS: tuple[int, ...] = (1, 2, 2, 2, 2, 2, 1)
DEFAULT_DURATION = 60
MIN_DURATION = 30
MAX_DURATION = 90


@dataclass(frozen=True)
class SceneSlot:
    scene_number: int
    start_time: float
    duration: float

    @property
    def end_time(self) -> float:
        return round(self.start_time + self.duration, 3)


def build_timing(total_seconds: int = DEFAULT_DURATION) -> list[SceneSlot]:
    if not MIN_DURATION <= total_seconds <= MAX_DURATION:
        raise ValueError(f"Duration must be between {MIN_DURATION} and {MAX_DURATION} seconds")
    unit = total_seconds / sum(SCENE_WEIGHTS)
    slots: list[SceneSlot] = []
    start = 0.0
    for i, weight in enumerate(SCENE_WEIGHTS, start=1):
        duration = round(unit * weight, 3)
        if i == SCENE_COUNT:  # absorb rounding so the timeline ends exactly at total_seconds
            duration = round(total_seconds - start, 3)
        slots.append(SceneSlot(scene_number=i, start_time=round(start, 3), duration=duration))
        start += duration
    return slots


def validate_timeline(slots: list[tuple[float, float]], total_seconds: float, tolerance: float = 0.01) -> list[str]:
    """Return a list of problems for (start, duration) pairs; empty list == valid."""
    problems: list[str] = []
    expected_start = 0.0
    for idx, (start, duration) in enumerate(slots, start=1):
        if duration <= 0:
            problems.append(f"Scene {idx} has non-positive duration {duration}")
        if abs(start - expected_start) > tolerance:
            problems.append(f"Scene {idx} starts at {start}s, expected {round(expected_start, 3)}s (gap/overlap)")
        expected_start = start + duration
    if abs(expected_start - total_seconds) > tolerance:
        problems.append(f"Timeline ends at {round(expected_start, 3)}s, expected {total_seconds}s")
    return problems
