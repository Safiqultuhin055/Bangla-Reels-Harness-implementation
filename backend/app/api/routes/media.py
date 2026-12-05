"""Serve media files referenced by short-lived, resource-scoped tokens.

<img>/<video>/<audio> elements cannot send an Authorization header, so URLs carry a signed token
that is valid for one resource only and expires after MEDIA_TOKEN_EXPIRE_MINUTES.
"""

from __future__ import annotations

import uuid

import jwt
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.core.security import MEDIA_PURPOSE, decode_token
from app.database.session import get_db
from app.models import MediaAsset, Project, User, VideoRender, VoiceAsset
from app.models.enums import UserRole
from app.services import storage

router = APIRouter(prefix="/media", tags=["media"])

MIME_BY_SUFFIX = {
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp",
    ".wav": "audio/wav", ".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".aac": "audio/aac", ".ogg": "audio/ogg",
    ".flac": "audio/flac", ".mp4": "video/mp4", ".srt": "application/x-subrip", ".ass": "text/plain",
}


@router.get("/{kind}/{item_id}")
def serve_media(kind: str, item_id: uuid.UUID, token: str = Query(..., max_length=2000),
                download: bool = Query(default=False), db: Session = Depends(get_db)):
    if kind not in ("asset", "voice", "render"):
        raise HTTPException(status_code=404, detail="Not found")
    try:
        payload = decode_token(token, MEDIA_PURPOSE)
    except jwt.PyJWTError:
        raise HTTPException(status_code=401, detail="Media link expired or invalid") from None
    if payload.get("res") != f"{kind}:{item_id}":
        raise HTTPException(status_code=403, detail="Token not valid for this file")
    user = db.get(User, uuid.UUID(payload["sub"]))
    if user is None or not user.is_active:
        raise HTTPException(status_code=401, detail="User inactive")

    model = {"asset": MediaAsset, "voice": VoiceAsset, "render": VideoRender}[kind]
    item = db.get(model, item_id)
    if item is None or not item.relative_path:
        raise HTTPException(status_code=404, detail="Not found")
    project = db.get(Project, item.project_id)
    if project is None or (user.role != UserRole.ADMIN.value and project.owner_id != user.id):
        raise HTTPException(status_code=404, detail="Not found")
    try:
        path = storage.resolve(item.relative_path)
    except storage.StorageError:
        raise HTTPException(status_code=404, detail="Not found") from None
    if not path.is_file():
        raise HTTPException(status_code=404, detail="File missing")
    media_type = MIME_BY_SUFFIX.get(path.suffix.lower(), "application/octet-stream")
    headers = {"Cache-Control": "private, max-age=300", "X-Content-Type-Options": "nosniff"}
    if download:
        return FileResponse(path, media_type=media_type, filename=path.name, headers=headers)
    return FileResponse(path, media_type=media_type, headers=headers)
