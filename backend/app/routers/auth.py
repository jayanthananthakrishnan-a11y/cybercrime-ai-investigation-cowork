"""Authentication routes: login, logout, me, heartbeat, manual lock, and unlock (FR-1.1, FR-1.4)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.rbac import AuthContext, get_auth_context, get_auth_context_allow_locked
from app.auth.security import (
    create_session,
    lock_session,
    revoke_session,
    touch_session,
    unlock_session,
    verify_password,
)
from app.db.models import User
from app.db.session import get_db
from app.schemas import LoginRequest, LoginResponse, MeResponse, UnlockRequest, UserSummary
from app.services.audit import record_event

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/login", response_model=LoginResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)) -> LoginResponse:
    username = payload.username.strip()
    user = db.execute(select(User).where(User.username == username)).scalar_one_or_none()
    if user is None or not verify_password(payload.password, user.password_hash):
        record_event(
            db,
            "LOGIN_FAILED",
            username=username,
            role=user.role if user else None,
            details={"reason": "invalid_credentials"},
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password",
        )
    if not user.is_active:
        record_event(
            db,
            "LOGIN_FAILED",
            user=user,
            details={"reason": "account_disabled"},
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is disabled. Contact the Administrator.",
        )

    raw_token, session_row = create_session(db, user)
    record_event(
        db,
        "LOGIN",
        user=user,
        details={"session_id": str(session_row.id)},
    )
    return LoginResponse(
        access_token=raw_token,
        user=UserSummary.model_validate(user),
        is_locked=False,
    )


@router.post("/logout")
def logout(
    ctx: AuthContext = Depends(get_auth_context_allow_locked),
    db: Session = Depends(get_db),
) -> dict:
    revoke_session(db, ctx.session)
    record_event(
        db,
        "LOGOUT",
        user=ctx.user,
        details={"session_id": str(ctx.session.id)},
    )
    return {"status": "logged_out"}


@router.get("/me", response_model=MeResponse)
def me(ctx: AuthContext = Depends(get_auth_context_allow_locked)) -> MeResponse:
    return MeResponse(
        user=UserSummary.model_validate(ctx.user),
        is_locked=ctx.session.is_locked,
        computer_name=ctx.session.computer_name,
        last_activity_at=ctx.session.last_activity_at,
        expires_at=ctx.session.expires_at,
    )


@router.post("/heartbeat")
def heartbeat(
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> dict:
    touch_session(db, ctx.session)
    return {
        "status": "ok",
        "inactivity_timeout_min": ctx.user.inactivity_timeout_min,
        "last_activity_at": ctx.session.last_activity_at.isoformat(),
    }


@router.post("/lock")
def lock(
    ctx: AuthContext = Depends(get_auth_context_allow_locked),
    db: Session = Depends(get_db),
) -> dict:
    if not ctx.session.is_locked:
        lock_session(db, ctx.session)
        record_event(
            db,
            "SESSION_LOCKED",
            user=ctx.user,
            details={"reason": "manual_lock", "session_id": str(ctx.session.id)},
        )
    return {"status": "locked", "is_locked": True}


@router.post("/unlock")
def unlock(
    payload: UnlockRequest,
    ctx: AuthContext = Depends(get_auth_context_allow_locked),
    db: Session = Depends(get_db),
) -> dict:
    ok = unlock_session(db, ctx.session, ctx.user, payload.password)
    if not ok:
        record_event(
            db,
            "UNLOCK_FAILED",
            user=ctx.user,
            details={"session_id": str(ctx.session.id)},
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect password",
        )
    record_event(
        db,
        "SESSION_UNLOCKED",
        user=ctx.user,
        details={"session_id": str(ctx.session.id)},
    )
    return {"status": "unlocked", "is_locked": False}
