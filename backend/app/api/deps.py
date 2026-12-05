"""Authentication / authorization dependencies."""

from __future__ import annotations

import uuid
from collections.abc import Callable

import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.rate_limit import limiter
from app.core.security import ACCESS_PURPOSE, decode_token
from app.database.session import get_db
from app.models import Project, User
from app.models.enums import UserRole

bearer = HTTPBearer(auto_error=False)

ROLE_RANK = {UserRole.VIEWER.value: 0, UserRole.EDITOR.value: 1, UserRole.ADMIN.value: 2}


def _unauthorized(message: str = "Not authenticated") -> HTTPException:
    return HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=message,
                         headers={"WWW-Authenticate": "Bearer"})


def get_current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: Session = Depends(get_db),
) -> User:
    if creds is None or creds.scheme.lower() != "bearer":
        raise _unauthorized()
    try:
        payload = decode_token(creds.credentials, ACCESS_PURPOSE)
        user_id = uuid.UUID(payload["sub"])
    except (jwt.PyJWTError, ValueError, KeyError):
        raise _unauthorized("Invalid or expired token") from None
    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise _unauthorized("User inactive or not found")
    return user


def require_role(minimum: UserRole) -> Callable[..., User]:
    def checker(user: User = Depends(get_current_user)) -> User:
        if ROLE_RANK.get(user.role, -1) < ROLE_RANK[minimum.value]:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient permissions")
        return user

    return checker


require_viewer = require_role(UserRole.VIEWER)
require_editor = require_role(UserRole.EDITOR)
require_admin = require_role(UserRole.ADMIN)


def ai_rate_limit(request: Request, user: User = Depends(require_editor)) -> User:
    limiter.check(f"ai:{user.id}", get_settings().rate_limit_ai_per_hour, 3600)
    return user


def get_project_for_user(project_id: uuid.UUID, db: Session, user: User, *, lock: bool = False) -> Project:
    """Owner-scoped access: admins see everything, others only their own projects.
    Returns 404 (not 403) for foreign projects to avoid leaking existence."""
    from app.core.errors import NotFoundError
    from app.services.pipeline import load_project

    try:
        project = load_project(db, project_id, lock=lock)
    except NotFoundError:
        raise HTTPException(status_code=404, detail="Project not found") from None
    if user.role != UserRole.ADMIN.value and project.owner_id != user.id:
        raise HTTPException(status_code=404, detail="Project not found")
    return project
