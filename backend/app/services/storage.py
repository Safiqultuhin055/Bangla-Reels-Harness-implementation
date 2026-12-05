"""Filesystem storage under MEDIA_ROOT.

The database only stores *relative* POSIX paths (e.g. "images/<project>/scene_01.png").
Absolute paths are resolved here and never returned through the API.
"""

from __future__ import annotations

import hashlib
import shutil
import uuid
from pathlib import Path

from app.core.config import get_settings

SUBDIRS = ("images", "audio", "subtitles", "renders", "temp", "music")


class StorageError(ValueError):
    pass


def media_root() -> Path:
    root = get_settings().media_path
    root.mkdir(parents=True, exist_ok=True)
    return root


def ensure_layout() -> None:
    root = media_root()
    for sub in SUBDIRS:
        (root / sub).mkdir(parents=True, exist_ok=True)


def project_dir(kind: str, project_id: uuid.UUID) -> Path:
    if kind not in SUBDIRS:
        raise StorageError(f"Unknown media kind '{kind}'")
    path = media_root() / kind / str(project_id)
    path.mkdir(parents=True, exist_ok=True)
    return path


def to_relative(path: Path) -> str:
    resolved = path.resolve()
    root = media_root()
    try:
        return resolved.relative_to(root).as_posix()
    except ValueError as exc:
        raise StorageError("Path is outside MEDIA_ROOT") from exc


def resolve(relative_path: str) -> Path:
    """Resolve a stored relative path, refusing anything that escapes MEDIA_ROOT."""
    if not relative_path or relative_path.startswith(("/", "\\")) or ":" in relative_path:
        raise StorageError("Invalid media path")
    root = media_root()
    candidate = (root / relative_path).resolve()
    if root != candidate and root not in candidate.parents:
        raise StorageError("Path traversal detected")
    return candidate


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def remove_project_temp(project_id: uuid.UUID) -> None:
    path = media_root() / "temp" / str(project_id)
    if path.exists():
        shutil.rmtree(path, ignore_errors=True)


def disk_usage() -> dict:
    total, used, free = shutil.disk_usage(media_root())
    return {"total_gb": round(total / 1e9, 1), "free_gb": round(free / 1e9, 1)}
