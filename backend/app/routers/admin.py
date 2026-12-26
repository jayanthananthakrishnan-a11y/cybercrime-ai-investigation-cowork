"""Administrator-only routes: user management, settings, model registry, and append-only audit view/export (FR-1.3, FR-13.2, FR-13.3, FR-15.9)."""

from __future__ import annotations

import csv
import io
import json
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import Response
from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from app.auth.rbac import AuthContext, require_admin
from app.auth.security import hash_password, revoke_all_user_sessions
from app.db.models import AppSetting, AuditLog, Case, ModelRelease, User
from app.db.session import get_db
from app.routers.cases import build_case_summary
from app.schemas import (
    AnonymizedExportRequest,
    AuditLogItem,
    AuditLogPage,
    CaseSummaryItem,
    CreateUserRequest,
    ModelReleaseItem,
    ResetPasswordRequest,
    SettingsUpdateRequest,
    UpdateUserRequest,
    UserSummary,
)
from app.services.anonymizer import build_anonymized_export
from app.services.audit import record_event

router = APIRouter(prefix="/api/admin", tags=["admin"])


@router.get("/users", response_model=list[UserSummary])
def list_users(
    ctx: AuthContext = Depends(require_admin),
    db: Session = Depends(get_db),
) -> list[UserSummary]:
    users = db.execute(select(User).order_by(User.created_at.asc())).scalars().all()
    return [UserSummary.model_validate(u) for u in users]


@router.post("/users", response_model=UserSummary, status_code=status.HTTP_201_CREATED)
def create_user(
    payload: CreateUserRequest,
    ctx: AuthContext = Depends(require_admin),
    db: Session = Depends(get_db),
) -> UserSummary:
    username = payload.username.strip()
    exists = db.execute(select(User).where(User.username == username)).scalar_one_or_none()
    if exists is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Username '{username}' already exists",
        )
    new_user = User(
        username=username,
        full_name=payload.full_name.strip(),
        badge_no=payload.badge_no.strip() if payload.badge_no else None,
        role=payload.role,
        password_hash=hash_password(payload.password),
        is_active=True,
        inactivity_timeout_min=payload.inactivity_timeout_min,
    )
    db.add(new_user)
    db.commit()
    db.refresh(new_user)
    record_event(
        db,
        "USER_CREATED",
        user=ctx.user,
        details={
            "target_user_id": str(new_user.id),
            "target_username": new_user.username,
            "target_role": new_user.role,
        },
    )
    return UserSummary.model_validate(new_user)


@router.patch("/users/{user_id}", response_model=UserSummary)
def update_user(
    user_id: uuid.UUID,
    payload: UpdateUserRequest,
    ctx: AuthContext = Depends(require_admin),
    db: Session = Depends(get_db),
) -> UserSummary:
    target = db.get(User, user_id)
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    if target.id == ctx.user.id and payload.is_active is False:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Administrator cannot disable their own account",
        )

    changed: dict[str, object] = {}
    if payload.full_name is not None:
        target.full_name = payload.full_name.strip()
        changed["full_name"] = target.full_name
    if payload.badge_no is not None:
        target.badge_no = payload.badge_no.strip() or None
        changed["badge_no"] = target.badge_no
    if payload.inactivity_timeout_min is not None:
        target.inactivity_timeout_min = payload.inactivity_timeout_min
        changed["inactivity_timeout_min"] = target.inactivity_timeout_min
    if payload.is_active is not None:
        target.is_active = payload.is_active
        changed["is_active"] = target.is_active
        if not payload.is_active:
            revoke_all_user_sessions(db, target.id)

    db.commit()
    db.refresh(target)
    record_event(
        db,
        "USER_UPDATED",
        user=ctx.user,
        details={"target_user_id": str(target.id), "target_username": target.username, "changes": changed},
    )
    return UserSummary.model_validate(target)


@router.post("/users/{user_id}/reset-password")
def reset_password(
    user_id: uuid.UUID,
    payload: ResetPasswordRequest,
    ctx: AuthContext = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    target = db.get(User, user_id)
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    target.password_hash = hash_password(payload.new_password)
    db.commit()
    revoke_all_user_sessions(db, target.id)
    record_event(
        db,
        "PASSWORD_RESET",
        user=ctx.user,
        details={"target_user_id": str(target.id), "target_username": target.username},
    )
    return {"status": "password_reset"}


@router.get("/settings")
def get_settings_map(
    ctx: AuthContext = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    rows = db.execute(select(AppSetting)).scalars().all()
    return {row.key: row.value_json.get("value") for row in rows}


@router.put("/settings")
def update_settings_map(
    payload: SettingsUpdateRequest,
    ctx: AuthContext = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    mapping = {
        "inactivity_timeout_min": payload.default_inactivity_timeout_min,
        "ocr_min_confidence": payload.ocr_min_confidence,
        "call_bank_window_min": payload.call_bank_window_min,
        "night_start_hour": payload.night_start_hour,
        "night_end_hour": payload.night_end_hour,
    }
    updated_keys: list[str] = []
    for key, val in mapping.items():
        if val is None:
            continue
        row = db.get(AppSetting, key)
        if row is None:
            db.add(AppSetting(key=key, value_json={"value": val}, updated_by=ctx.user.id))
        else:
            row.value_json = {"value": val}
            row.updated_by = ctx.user.id
        updated_keys.append(key)
    db.commit()
    record_event(db, "SETTINGS_UPDATED", user=ctx.user, details={"updated_keys": updated_keys})
    return get_settings_map(ctx=ctx, db=db)


def _apply_audit_filters(
    stmt,
    event_type: str | None,
    username: str | None,
    role: str | None,
    case_id: uuid.UUID | None,
    date_from: datetime | None,
    date_to: datetime | None,
):
    if event_type:
        stmt = stmt.where(AuditLog.event_type == event_type.strip().upper())
    if username:
        stmt = stmt.where(AuditLog.username == username.strip())
    if role:
        stmt = stmt.where(AuditLog.role == role.strip().upper())
    if case_id:
        stmt = stmt.where(AuditLog.case_id == case_id)
    if date_from:
        stmt = stmt.where(AuditLog.created_at >= date_from)
    if date_to:
        stmt = stmt.where(AuditLog.created_at <= date_to)
    return stmt


@router.get("/audit", response_model=AuditLogPage)
def list_audit_logs(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    event_type: str | None = None,
    username: str | None = None,
    role: str | None = None,
    case_id: uuid.UUID | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    ctx: AuthContext = Depends(require_admin),
    db: Session = Depends(get_db),
) -> AuditLogPage:
    # NOTE: Strictly NO PUT/PATCH/DELETE endpoints exist on /audit (FR-13.2).
    count_stmt = _apply_audit_filters(
        select(func.count(AuditLog.id)), event_type, username, role, case_id, date_from, date_to
    )
    total = db.execute(count_stmt).scalar() or 0

    data_stmt = _apply_audit_filters(
        select(AuditLog), event_type, username, role, case_id, date_from, date_to
    )
    data_stmt = (
        data_stmt.order_by(desc(AuditLog.created_at), desc(AuditLog.id))
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    rows = db.execute(data_stmt).scalars().all()
    return AuditLogPage(
        total=total,
        page=page,
        page_size=page_size,
        items=[AuditLogItem.model_validate(r) for r in rows],
    )


@router.get("/audit/export")
def export_audit_logs(
    export_format: str = Query(default="csv", alias="format", pattern=r"^(csv|json)$"),
    event_type: str | None = None,
    username: str | None = None,
    role: str | None = None,
    case_id: uuid.UUID | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    ctx: AuthContext = Depends(require_admin),
    db: Session = Depends(get_db),
) -> Response:
    stmt = _apply_audit_filters(
        select(AuditLog), event_type, username, role, case_id, date_from, date_to
    ).order_by(desc(AuditLog.created_at), desc(AuditLog.id))
    rows = db.execute(stmt).scalars().all()

    record_event(
        db,
        "AUDIT_EXPORT",
        user=ctx.user,
        details={"format": export_format, "row_count": len(rows)},
    )

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    if export_format == "json":
        payload = [
            AuditLogItem.model_validate(r).model_dump(mode="json")
            for r in rows
        ]
        return Response(
            content=json.dumps(payload, indent=2, ensure_ascii=False),
            media_type="application/json; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="audit_log_{stamp}.json"'},
        )

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "id",
            "created_at",
            "event_type",
            "username",
            "role",
            "computer_name",
            "case_id",
            "source_file_ref",
            "model_version",
            "details_json",
        ]
    )
    for r in rows:
        writer.writerow(
            [
                r.id,
                r.created_at.isoformat(),
                r.event_type,
                r.username or "",
                r.role or "",
                r.computer_name,
                str(r.case_id) if r.case_id else "",
                r.source_file_ref or "",
                r.model_version or "",
                json.dumps(r.details_json, ensure_ascii=False),
            ]
        )
    return Response(
        content="\ufeff" + buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="audit_log_{stamp}.csv"'},
    )


@router.get("/models", response_model=list[ModelReleaseItem])
def list_models(
    ctx: AuthContext = Depends(require_admin),
    db: Session = Depends(get_db),
) -> list[ModelReleaseItem]:
    rows = db.execute(select(ModelRelease).order_by(desc(ModelRelease.created_at))).scalars().all()
    return [ModelReleaseItem.model_validate(r) for r in rows]


@router.get("/cases", response_model=list[CaseSummaryItem])
def admin_list_cases(
    ctx: AuthContext = Depends(require_admin),
    db: Session = Depends(get_db),
) -> list[CaseSummaryItem]:
    """Read-only management visibility into case metadata (no parsing, chat, or doc generation — FR-1.3)."""
    rows = db.execute(
        select(Case, User.username)
        .join(User, User.id == Case.owner_user_id)
        .order_by(desc(Case.last_activity_at), desc(Case.created_at))
    ).all()
    return [build_case_summary(db, case, owner_username=uname) for case, uname in rows]


@router.post("/exports/anonymized")
def export_anonymized_dataset(
    payload: AnonymizedExportRequest = AnonymizedExportRequest(),
    ctx: AuthContext = Depends(require_admin),
    db: Session = Depends(get_db),
) -> Response:
    """Admin-only irreversible PII-redacted export for offline evaluation/research (FR-15.6)."""
    bundle = build_anonymized_export(
        db,
        include_chat_stats=payload.include_chat_stats,
        include_record_aggregates=payload.include_record_aggregates,
    )
    record_event(
        db,
        "ANONYMIZED_EXPORT",
        user=ctx.user,
        details={
            "case_count": bundle["case_count"],
            "include_chat_stats": payload.include_chat_stats,
            "include_record_aggregates": payload.include_record_aggregates,
        },
    )
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    return Response(
        content=json.dumps(bundle, indent=2, ensure_ascii=False),
        media_type="application/json; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="anonymized_export_{stamp}.json"'},
    )
