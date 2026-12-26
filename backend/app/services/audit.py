"""Append-only audit trail service (FR-13.1, FR-13.2, FR-15.9)."""

from __future__ import annotations

import logging
import socket
import uuid
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import AuditLog, ModelRelease, User

logger = logging.getLogger("tnp_cowork.audit")


def get_active_model_version(db: Session) -> str | None:
    release = db.execute(
        select(ModelRelease).where(ModelRelease.is_active.is_(True)).limit(1)
    ).scalar_one_or_none()
    if release is None:
        return None
    return f"{release.ollama_tag}@{release.version}"


def record_event(
    db: Session,
    event_type: str,
    *,
    user: Optional[User] = None,
    username: Optional[str] = None,
    role: Optional[str] = None,
    case_id: Optional[uuid.UUID] = None,
    source_file_ref: Optional[str] = None,
    model_version: Optional[str] = None,
    details: Optional[dict[str, Any]] = None,
    commit: bool = True,
) -> AuditLog:
    """Insert an immutable row into audit_logs. Never updates or deletes."""
    resolved_model_version = model_version if model_version is not None else get_active_model_version(db)
    entry = AuditLog(
        event_type=event_type,
        user_id=user.id if user else None,
        username=user.username if user else username,
        role=user.role if user else role,
        computer_name=socket.gethostname(),
        case_id=case_id,
        source_file_ref=source_file_ref,
        model_version=resolved_model_version,
        details_json=details or {},
    )
    db.add(entry)
    if commit:
        db.commit()
        db.refresh(entry)
    else:
        db.flush()

    logger.info(
        "Audit event recorded",
        extra={
            "safe_extra": {
                "event_type": event_type,
                "role": entry.role,
                "model_version": resolved_model_version,
            }
        },
    )
    return entry
