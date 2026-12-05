"""Extract a JSON object from imperfect LLM output (code fences, <think> blocks, chatter)."""

from __future__ import annotations

import json
import re

_THINK = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_FENCE = re.compile(r"```(?:json|JSON)?\s*(.*?)```", re.DOTALL)


class JSONExtractionError(ValueError):
    pass


def extract_json_object(text: str) -> dict:
    if not text or not text.strip():
        raise JSONExtractionError("Empty response")
    cleaned = _THINK.sub("", text).strip()

    candidates: list[str] = [cleaned]
    candidates.extend(m.strip() for m in _FENCE.findall(cleaned))
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start != -1 and end > start:
        candidates.append(cleaned[start : end + 1])

    last_error: Exception | None = None
    for candidate in candidates:
        try:
            value = json.loads(candidate)
        except json.JSONDecodeError as exc:
            last_error = exc
            # Tolerate trailing commas, a very common LLM mistake.
            try:
                value = json.loads(re.sub(r",\s*([}\]])", r"\1", candidate))
            except json.JSONDecodeError:
                continue
        if isinstance(value, dict):
            return value
        if isinstance(value, list):
            # e.g. a bare list of scenes -> wrap so schema validation can report precisely
            return {"items": value}
    raise JSONExtractionError(f"No valid JSON object found ({last_error})")
