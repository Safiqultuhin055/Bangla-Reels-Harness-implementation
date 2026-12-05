from __future__ import annotations

import logging
import uuid

from sqlalchemy.orm import Session

from app.models import AuditLog

logger = logging.getLogger("audit")


def record(
    db: Session,
    action: str,
    message: str = "",
    *,
    actor_id: uuid.UUID | None = None,
    project_id: uuid.UUID | None = None,
    details: dict | None = None,
) -> AuditLog:
    entry = AuditLog(actor_id=actor_id, project_id=project_id, action=action, message=message, details=details or {})
    db.add(entry)
    logger.info("%s project=%s actor=%s %s", action, project_id, actor_id, message)
    return entry
