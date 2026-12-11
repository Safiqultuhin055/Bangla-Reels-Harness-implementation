"""Bangla (Bengali script) text helpers used by validation, QA and subtitle timing."""

from __future__ import annotations

import re
import unicodedata

BENGALI_RANGE = (0x0980, 0x09FF)
_SENTENCE_SPLIT = re.compile(r"(?<=[।!?\.॥])\s+")
_WS = re.compile(r"\s+")

# Typical calm, emotional Bangla narration pace (words per second).
NARRATION_WPS_TARGET = 2.0
NARRATION_WPS_MIN = 1.0
NARRATION_WPS_MAX = 2.8


def normalize(text: str) -> str:
    return _WS.sub(" ", unicodedata.normalize("NFC", text or "")).strip()


def bengali_ratio(text: str) -> float:
    """Share of letters that are Bengali script (ignores digits, punctuation, whitespace)."""
    letters = [ch for ch in text if ch.isalpha() or BENGALI_RANGE[0] <= ord(ch) <= BENGALI_RANGE[1]]
    if not letters:
        return 0.0
    bengali = sum(1 for ch in letters if BENGALI_RANGE[0] <= ord(ch) <= BENGALI_RANGE[1])
    return bengali / len(letters)


def is_mostly_bangla(text: str, threshold: float = 0.7) -> bool:
    return bengali_ratio(text) >= threshold


def word_count(text: str) -> int:
    return len([w for w in normalize(text).split(" ") if w])


def split_sentences(text: str) -> list[str]:
    text = normalize(text)
    if not text:
        return []
    return [s.strip() for s in _SENTENCE_SPLIT.split(text) if s.strip()]


def split_caption_chunks(text: str, max_chars: int = 42) -> list[str]:
    """Split narration into short caption lines suitable for vertical video.

    Sentences are kept whole when short enough, otherwise broken on word boundaries.
    """
    chunks: list[str] = []
    for sentence in split_sentences(text):
        if len(sentence) <= max_chars:
            chunks.append(sentence)
            continue
        current = ""
        for word in sentence.split(" "):
            candidate = f"{current} {word}".strip()
            if len(candidate) > max_chars and current:
                chunks.append(current)
                current = word
            else:
                current = candidate
        if current:
            chunks.append(current)
    return chunks


def narration_usable_seconds(duration_seconds: float) -> float:
    """Seconds of a scene available for speech (a short breath is kept free)."""
    return max(duration_seconds - 0.6, 1.0)


def recommended_word_range(duration_seconds: float) -> tuple[int, int]:
    """Narration word budget for a scene of the given length."""
    usable = narration_usable_seconds(duration_seconds)
    return max(3, int(usable * 1.4)), max(5, int(usable * NARRATION_WPS_MAX * 0.9))


def narration_hard_limit(duration_seconds: float) -> int:
    """Most narration words a scene can hold before Story QA fails it as too long.

    Story QA fails a scene when ``words / usable_seconds > NARRATION_WPS_MAX``. This is the largest word count that
    still passes, so ``words > narration_hard_limit(d)`` is exactly that rule. The scene editor shows the same number.
    """
    usable = narration_usable_seconds(duration_seconds)
    limit = int(usable * NARRATION_WPS_MAX)
    # Correct float rounding at exact boundaries so the limit always agrees with the division-based rule.
    while (limit + 1) / usable <= NARRATION_WPS_MAX:
        limit += 1
    while limit > 0 and limit / usable > NARRATION_WPS_MAX:
        limit -= 1
    return limit
