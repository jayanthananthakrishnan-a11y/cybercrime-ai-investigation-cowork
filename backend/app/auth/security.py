"""Authentication primitives: bcrypt (cost 12) + server-side revocable sessions with inactivity lock (FR-1.1, FR-1.4)."""

from __future__ import annotations

import hashlib
import secrets
import socket
from datetime import datetime, timedelta, timezone
from typing import Optional

import bcrypt
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models import User, UserSession

BCRYPT_ROUNDS = 12


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def hash_password(plain_password: str) -> str:
    """Hash a plaintext password using bcrypt (cost 12)."""
    if len(plain_password.encode("utf-8")) > 72:
        raise ValueError("Password exceeds bcrypt 72-byte limit")
    salt = bcrypt.gensalt(rounds=BCRYPT_ROUNDS)
    return bcrypt.hashpw(plain_password.encode("utf-8"), salt).decode("utf-8")


def verify_password(plain_password: str, password_hash: str) -> bool:
    """Verify a plaintext password against a stored bcrypt hash."""
    try:
        return bcrypt.checkpw(plain_password.encode("utf-8"), password_hash.encode("utf-8"))
    except (ValueError, TypeError):
        return False


def hash_session_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def get_computer_name() -> str:
    return socket.gethostname()


def create_session(db: Session, user: User) -> tuple[str, UserSession]:
    """Create a new server-side session and return (raw_token, session_row)."""
    settings = get_settings()
    raw_token = secrets.token_urlsafe(32)
    now = _utcnow()
    session_row = UserSession(
        user_id=user.id,
        token_hash=hash_session_token(raw_token),
        computer_name=get_computer_name(),
        is_locked=False,
        is_revoked=False,
        created_at=now,
        last_activity_at=now,
        expires_at=now + timedelta(hours=settings.session_max_age_hours),
    )
    user.last_login_at = now
    db.add(session_row)
    db.commit()
    db.refresh(session_row)
    return raw_token, session_row


def get_session_by_token(db: Session, raw_token: str) -> Optional[UserSession]:
    token_hash = hash_session_token(raw_token)
    row = db.execute(
        select(UserSession).where(UserSession.token_hash == token_hash)
    ).scalar_one_or_none()
    if row is None or row.is_revoked:
        return None
    now = _utcnow()
    expires = row.expires_at if row.expires_at.tzinfo else row.expires_at.replace(tzinfo=timezone.utc)
    if expires <= now:
        row.is_revoked = True
        db.commit()
        return None
    return row


def check_and_apply_inactivity_lock(db: Session, session_row: UserSession, user: User) -> bool:
    """Lock session automatically if inactivity exceeds user's configured timeout (FR-1.4)."""
    if session_row.is_locked:
        return True
    now = _utcnow()
    last = (
        session_row.last_activity_at
        if session_row.last_activity_at.tzinfo
        else session_row.last_activity_at.replace(tzinfo=timezone.utc)
    )
    timeout = timedelta(minutes=user.inactivity_timeout_min)
    if now - last >= timeout:
        session_row.is_locked = True
        db.commit()
        return True
    return False


def touch_session(db: Session, session_row: UserSession) -> None:
    session_row.last_activity_at = _utcnow()
    db.commit()


def lock_session(db: Session, session_row: UserSession) -> None:
    session_row.is_locked = True
    db.commit()


def unlock_session(db: Session, session_row: UserSession, user: User, password: str) -> bool:
    if not verify_password(password, user.password_hash):
        return False
    session_row.is_locked = False
    session_row.last_activity_at = _utcnow()
    db.commit()
    return True


def revoke_session(db: Session, session_row: UserSession) -> None:
    session_row.is_revoked = True
    db.commit()


def revoke_all_user_sessions(db: Session, user_id) -> None:
    rows = db.execute(
        select(UserSession).where(UserSession.user_id == user_id, UserSession.is_revoked.is_(False))
    ).scalars().all()
    for row in rows:
        row.is_revoked = True
    db.commit()
