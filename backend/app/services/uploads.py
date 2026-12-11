"""Validated user uploads: per-scene images and background music.

Defences: size limit, content sniffing (Pillow / ffprobe - the client's filename and MIME type are
not trusted), decompression-bomb guard, server-generated file names, storage confined to MEDIA_ROOT.
"""

from __future__ import annotations

import io
import uuid
from pathlib import Path

from PIL import Image, UnidentifiedImageError
from sqlalchemy import update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError
from app.models import MediaAsset, Project, Scene
from app.models.enums import AssetStatus, AssetType
from app.services import audit, ffmpeg, storage
from app.services.images import fit_to_vertical

ALLOWED_IMAGE_FORMATS = {"PNG", "JPEG", "WEBP"}
ALLOWED_AUDIO_SUFFIXES = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac"}
MAX_IMAGE_PIXELS = 50_000_000
MIN_IMAGE_SIDE = 480


class UploadError(AppError):
    status_code = 422
    code = "invalid_upload"


def _check_size(data: bytes) -> None:
    limit = get_settings().max_upload_bytes
    if not data:
        raise UploadError("Uploaded file is empty")
    if len(data) > limit:
        raise UploadError(f"File too large (max {limit // (1024 * 1024)} MB)", status_code=413, code="file_too_large")


def save_scene_image(db: Session, project: Project, scene: Scene, data: bytes, original_name: str,
                     user_id: uuid.UUID) -> MediaAsset:
    _check_size(data)
    Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS
    try:
        with Image.open(io.BytesIO(data)) as probe:
            fmt = probe.format
            probe.verify()
        img = Image.open(io.BytesIO(data))
        img.load()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise UploadError("File is not a valid PNG, JPEG or WebP image") from exc
    if fmt not in ALLOWED_IMAGE_FORMATS:
        raise UploadError(f"Unsupported image format '{fmt}'. Use PNG, JPEG or WebP.")
    if min(img.size) < MIN_IMAGE_SIDE:
        raise UploadError(f"Image too small ({img.width}x{img.height}); minimum side is {MIN_IMAGE_SIDE}px")

    fitted = fit_to_vertical(img)
    out = (storage.project_dir("images", project.id)
           / f"scene_{scene.scene_number:02d}_upload_{uuid.uuid4().hex[:8]}.png")
    fitted.save(out, "PNG", optimize=True)

    db.execute(update(MediaAsset).where(MediaAsset.scene_id == scene.id, MediaAsset.asset_type == AssetType.IMAGE.value)
               .values(is_active=False))
    asset = MediaAsset(
        project_id=project.id, scene_id=scene.id, asset_type=AssetType.IMAGE.value, provider="upload",
        status=AssetStatus.READY.value, relative_path=storage.to_relative(out), mime_type="image/png",
        size_bytes=out.stat().st_size, width=fitted.width, height=fitted.height,
        checksum_sha256=storage.sha256_file(out),
        details={"original_name": Path(original_name or "upload").name[:200], "original_size": [img.width, img.height]},
    )
    db.add(asset)
    audit.record(db, "image.uploaded", f"Custom image uploaded for scene {scene.scene_number}", actor_id=user_id,
                 project_id=project.id)
    return asset


def save_music(db: Session, project: Project, data: bytes, original_name: str, user_id: uuid.UUID) -> MediaAsset:
    _check_size(data)
    suffix = Path(original_name or "").suffix.lower()
    if suffix not in ALLOWED_AUDIO_SUFFIXES:
        raise UploadError(f"Unsupported audio type. Allowed: {', '.join(sorted(ALLOWED_AUDIO_SUFFIXES))}")
    out = storage.project_dir("music", project.id) / f"music_{uuid.uuid4().hex[:8]}{suffix}"
    out.write_bytes(data)
    try:
        info = ffmpeg.media_info(out)
    except ffmpeg.FFmpegError as exc:
        out.unlink(missing_ok=True)
        raise UploadError("File is not a readable audio file") from exc
    if (not info.has_audio) or (info.has_video and info.video_codec not in ("mjpeg", "png")):  # cover art is fine
        out.unlink(missing_ok=True)
        raise UploadError("File must contain an audio stream (video files are not accepted)")
    if info.duration < 5:
        out.unlink(missing_ok=True)
        raise UploadError("Music must be at least 5 seconds long")

    db.execute(update(MediaAsset)
               .where(MediaAsset.project_id == project.id, MediaAsset.asset_type == AssetType.MUSIC.value)
               .values(is_active=False))
    asset = MediaAsset(
        project_id=project.id, asset_type=AssetType.MUSIC.value, provider="upload", status=AssetStatus.READY.value,
        relative_path=storage.to_relative(out), mime_type=f"audio/{suffix.lstrip('.')}", size_bytes=len(data),
        duration_seconds=info.duration, checksum_sha256=storage.sha256_file(out),
        details={"original_name": Path(original_name).name[:200],
                 "license_note": "User-provided; the uploader is responsible for having the rights to use it."},
    )
    db.add(asset)
    audit.record(db, "music.uploaded", f"Background music uploaded ({info.duration:.0f}s)", actor_id=user_id,
                 project_id=project.id)
    return asset


def remove_music(db: Session, project: Project, user_id: uuid.UUID) -> int:
    result = db.execute(update(MediaAsset).where(MediaAsset.project_id == project.id,
                                                 MediaAsset.asset_type == AssetType.MUSIC.value,
                                                 MediaAsset.is_active.is_(True)).values(is_active=False))
    audit.record(db, "music.removed", "Background music removed", actor_id=user_id, project_id=project.id)
    return result.rowcount or 0
