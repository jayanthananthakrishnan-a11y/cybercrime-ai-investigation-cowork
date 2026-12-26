"""Backend-enforced RBAC dependencies (FR-1.1, FR-1.2, FR-1.3, FR-1.4)."""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy.orm import Session

from app.auth.security import check_and_apply_inactivity_lock, get_session_by_token
from app.db.models import User, UserSession
from app.db.session import get_db


@dataclass(frozen=True)
class AuthContext:
    user: User
    session: UserSession


def _extract_bearer_token(authorization: str | None) -> str:
    if not authorization:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
        )
    parts = authorization.strip().split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authorization header",
        )
    return parts[1].strip()


def get_auth_context_allow_locked(
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> AuthContext:
    """Resolve authenticated user even when the session is currently locked (for /me, /unlock, /logout)."""
    raw_token = _extract_bearer_token(authorization)
    session_row = get_session_by_token(db, raw_token)
    if session_row is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session is invalid or expired",
        )
    user = db.get(User, session_row.user_id)
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account is inactive",
        )
    check_and_apply_inactivity_lock(db, session_row, user)
    return AuthContext(user=user, session=session_row)


def get_auth_context(ctx: AuthContext = Depends(get_auth_context_allow_locked)) -> AuthContext:
    """Require an authenticated AND unlocked session."""
    if ctx.session.is_locked:
        raise HTTPException(
            status_code=status.HTTP_423_LOCKED,
            detail="Application screen is locked due to inactivity. Please unlock with your password.",
        )
    return ctx


def require_io(ctx: AuthContext = Depends(get_auth_context)) -> AuthContext:
    """Restrict route strictly to Investigating Officers (FR-1.3: Admins denied 403)."""
    if ctx.user.role != "IO":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Investigating Officer (IO) role required. Administrators cannot access investigation actions.",
        )
    return ctx


def require_admin(ctx: AuthContext = Depends(get_auth_context)) -> AuthContext:
    """Restrict route strictly to Administrators (FR-1.3: IOs denied 403)."""
    if ctx.user.role != "ADMIN":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator role required.",
        )
    return ctx
