"""Logging setup. Secrets must never be passed to log calls."""

from __future__ import annotations

import contextlib
import logging
import sys

_CONFIGURED = False


def force_utf8_console() -> None:
    """Windows consoles default to a legacy code page that cannot encode Bangla; switch to UTF-8."""
    for stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(AttributeError, ValueError):
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]


def configure_logging(level: str = "INFO") -> None:
    global _CONFIGURED
    if _CONFIGURED:
        return
    force_utf8_console()
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(
        logging.Formatter("%(asctime)s | %(levelname)-7s | %(name)s | %(message)s", "%Y-%m-%d %H:%M:%S")
    )
    root = logging.getLogger()
    root.setLevel(level.upper())
    root.handlers = [handler]
    # Quieten chatty libraries
    for noisy in ("httpx", "httpcore", "openai", "urllib3", "multipart"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    _CONFIGURED = True
