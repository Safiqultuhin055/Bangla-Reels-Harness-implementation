"""Password hashing (bcrypt) and JWT helpers (access tokens + short-lived media tokens)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import bcrypt
import jwt

from app.core.config import get_settings

ALGORITHM = "HS256"
ACCESS_PURPOSE = "access"
MEDIA_PURPOSE = "media"


def hash_password(password: str) -> str:
    # bcrypt only uses the first 72 bytes; reject longer inputs explicitly instead of truncating silently.
    raw = password.encode("utf-8")
    if len(raw) > 72:
        raise ValueError("Password too long (max 72 bytes)")
    return bcrypt.hashpw(raw, bcrypt.gensalt(rounds=12)).decode("ascii")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("ascii"))
    except ValueError:
        return False


def _secret() -> str:
    return get_settings().jwt_secret.get_secret_value()


def create_access_token(user_id: uuid.UUID, role: str) -> tuple[str, int]:
    settings = get_settings()
    expires_in = settings.jwt_expire_minutes * 60
    now = datetime.now(UTC)
    payload = {
        "sub": str(user_id),
        "role": role,
        "purpose": ACCESS_PURPOSE,
        "iat": now,
        "exp": now + timedelta(seconds=expires_in),
    }
    return jwt.encode(payload, _secret(), algorithm=ALGORITHM), expires_in


def create_media_token(user_id: uuid.UUID, resource: str) -> str:
    """Token embedded in media URLs (<video src>, <img src>) which cannot carry an Authorization header.

    Scoped to a single resource ("render:<id>", "asset:<id>", "voice:<id>") and short-lived.
    """
    now = datetime.now(UTC)
    payload = {
        "sub": str(user_id),
        "res": resource,
        "purpose": MEDIA_PURPOSE,
        "iat": now,
        "exp": now + timedelta(minutes=get_settings().media_token_expire_minutes),
    }
    return jwt.encode(payload, _secret(), algorithm=ALGORITHM)


def decode_token(token: str, purpose: str) -> dict:
    """Raises jwt.PyJWTError on any problem (expired, bad signature, wrong purpose)."""
    payload = jwt.decode(token, _secret(), algorithms=[ALGORITHM], options={"require": ["exp", "sub"]})
    if payload.get("purpose") != purpose:
        raise jwt.InvalidTokenError("Wrong token purpose")
    return payload
