"""Replaceable factories for external services (LLM, TTS, images).

Production uses the real implementations; tests swap them for fakes via ``set_dependencies``.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from app.services.images import ImageProvider, get_image_provider
from app.services.llm.ollama_client import build_client
from app.services.runtime_settings import RuntimeSettings
from app.services.tts.engines import TTSEngine, get_engine


@dataclass
class Dependencies:
    llm_factory: Callable[[RuntimeSettings], object]
    tts_factory: Callable[[RuntimeSettings], TTSEngine]
    image_factory: Callable[[RuntimeSettings], ImageProvider]


def _default_llm(rt: RuntimeSettings):  # noqa: ANN202
    return build_client(provider=rt.llm_provider, model=rt.llm_model)


def _default_tts(rt: RuntimeSettings) -> TTSEngine:
    return get_engine(rt.tts_engine, rt.tts_voice)


def _default_images(rt: RuntimeSettings) -> ImageProvider:
    return get_image_provider(rt.image_provider)


_deps = Dependencies(llm_factory=_default_llm, tts_factory=_default_tts, image_factory=_default_images)


def get_dependencies() -> Dependencies:
    return _deps


def set_dependencies(deps: Dependencies) -> None:
    global _deps
    _deps = deps


def reset_dependencies() -> None:
    set_dependencies(Dependencies(llm_factory=_default_llm, tts_factory=_default_tts, image_factory=_default_images))
