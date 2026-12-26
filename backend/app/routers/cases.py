"""Investigating Officer Case Management & Read-Only Evidence Folder Scanner API (FR-2, FR-3, FR-4, FR-12.6)."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from app.auth.rbac import AuthContext, require_io
from app.core.config import get_settings
from app.db.models import Case, CaseFile, User
from app.db.session import get_db
from app.schemas import (
    AssignFolderRequest,
    CaseFileItem,
    CaseSummaryItem,
    CreateCaseRequest,
    OverrideRecordTypeRequest,
    ScanSummaryResponse,
    UpdateCaseRequest,
)
from app.services.audit import record_event
from app.services.folder_scanner import get_forbidden_roots, scan_case_evidence_folder
from app.services.integrity import EvidencePathError, validate_evidence_folder

router = APIRouter(prefix="/api/cases", tags=["cases"])


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _to_file_item(row: CaseFile) -> CaseFileItem:
    return CaseFileItem(
        id=row.id,
        case_id=row.case_id,
        relative_path=row.relative_path,
        file_name=row.file_name,
        file_ext=row.file_ext,
        mime_type=row.mime_type,
        file_size_bytes=row.file_size_bytes,
        file_mtime_utc=row.file_mtime_utc,
        detected_file_kind=row.detected_file_kind,
        detected_record_type=row.detected_record_type,
        confirmed_record_type=row.confirmed_record_type,
        effective_record_type=row.confirmed_record_type or row.detected_record_type,
        sha256_hash=row.sha256_hash,
        previous_sha256_hash=row.previous_sha256_hash,
        hashed_at=row.hashed_at,
        status=row.status,
        skip_reason=row.skip_reason,
        is_missing=row.is_missing,
        rows_read=row.rows_read,
        rows_parsed=row.rows_parsed,
        rows_rejected=row.rows_rejected,
        warnings_json=list(row.warnings_json or []),
        last_scanned_at=row.last_scanned_at,
        created_at=row.created_at,
    )


def build_case_summary(db: Session, case: Case, owner_username: str | None = None) -> CaseSummaryItem:
    rows = db.execute(
        select(CaseFile.status, CaseFile.is_missing, func.count(CaseFile.id))
        .where(CaseFile.case_id == case.id)
        .group_by(CaseFile.status, CaseFile.is_missing)
    ).all()

    file_count = 0
    ready_count = 0
    needs_ocr_count = 0
    mismatch_count = 0
    missing_count = 0
    for st_val, is_missing, cnt in rows:
        file_count += cnt
        if st_val == "READY":
            ready_count += cnt
        elif st_val == "NEEDS_OCR":
            needs_ocr_count += cnt
        elif st_val == "HASH_MISMATCH":
            mismatch_count += cnt
        if is_missing or st_val == "MISSING":
            missing_count += cnt

    return CaseSummaryItem(
        id=case.id,
        owner_user_id=case.owner_user_id,
        owner_username=owner_username,
        crime_number=case.crime_number,
        incident_date=case.incident_date,
        station=case.station,
        district=case.district,
        description=case.description,
        evidence_folder_path=case.evidence_folder_path,
        output_folder_path=case.output_folder_path,
        status=case.status,  # type: ignore[arg-type]
        file_count=file_count,
        ready_count=ready_count,
        needs_ocr_count=needs_ocr_count,
        mismatch_count=mismatch_count,
        missing_count=missing_count,
        last_activity_at=case.last_activity_at,
        created_at=case.created_at,
        updated_at=case.updated_at,
    )


def _get_owned_case(db: Session, case_id: uuid.UUID, user: User) -> Case:
    case = db.get(Case, case_id)
    if case is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Case not found.")
    if case.owner_user_id != user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not authorized to access another officer's case.",
        )
    return case


def _check_folder_not_assigned(db: Session, resolved_path: str, exclude_case_id: uuid.UUID | None = None) -> None:
    stmt = select(Case).where(Case.evidence_folder_path == resolved_path)
    if exclude_case_id is not None:
        stmt = stmt.where(Case.id != exclude_case_id)
    existing = db.execute(stmt).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This evidence folder is already assigned to another case (FR-2.2).",
        )


@router.post("", response_model=CaseSummaryItem, status_code=status.HTTP_201_CREATED)
def create_case(
    payload: CreateCaseRequest,
    ctx: AuthContext = Depends(require_io),
    db: Session = Depends(get_db),
) -> CaseSummaryItem:
    crime_number = payload.crime_number.strip()
    station = payload.station.strip()
    district = payload.district.strip()

    dup = db.execute(
        select(Case).where(
            Case.owner_user_id == ctx.user.id,
            Case.crime_number == crime_number,
            Case.station == station,
        )
    ).scalar_one_or_none()
    if dup is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Case '{crime_number}' at '{station}' already exists for your account.",
        )

    resolved_evidence_path: str | None = None
    if payload.evidence_folder_path and payload.evidence_folder_path.strip():
        try:
            validated = validate_evidence_folder(
                payload.evidence_folder_path, get_forbidden_roots()
            )
        except EvidencePathError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
        resolved_evidence_path = str(validated)
        _check_folder_not_assigned(db, resolved_evidence_path)

    case_id = uuid.uuid4()
    settings = get_settings()
    output_dir = (settings.outputs_dir / str(case_id)).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    now = _utcnow()
    case = Case(
        id=case_id,
        owner_user_id=ctx.user.id,
        crime_number=crime_number,
        incident_date=payload.incident_date,
        station=station,
        district=district,
        description=payload.description.strip() if payload.description else None,
        evidence_folder_path=resolved_evidence_path,
        output_folder_path=str(output_dir),
        status="OPEN",
        last_activity_at=now,
        created_at=now,
        updated_at=now,
    )
    db.add(case)
    db.flush()

    record_event(
        db,
        "CASE_CREATED",
        user=ctx.user,
        case_id=case.id,
        details={
            "crime_number": case.crime_number,
            "station": case.station,
            "district": case.district,
            "status": case.status,
        },
        commit=False,
    )
    if resolved_evidence_path:
        record_event(
            db,
            "FOLDER_ASSIGNED",
            user=ctx.user,
            case_id=case.id,
            source_file_ref=resolved_evidence_path,
            details={"assigned_on_create": True},
            commit=False,
        )
    db.commit()
    db.refresh(case)
    return build_case_summary(db, case, owner_username=ctx.user.username)


@router.get("", response_model=list[CaseSummaryItem])
def list_my_cases(
    ctx: AuthContext = Depends(require_io),
    db: Session = Depends(get_db),
) -> list[CaseSummaryItem]:
    cases = db.execute(
        select(Case)
        .where(Case.owner_user_id == ctx.user.id)
        .order_by(desc(Case.last_activity_at), desc(Case.created_at))
    ).scalars().all()
    return [build_case_summary(db, c, owner_username=ctx.user.username) for c in cases]


@router.get("/{case_id}", response_model=CaseSummaryItem)
def get_case_detail(
    case_id: uuid.UUID,
    ctx: AuthContext = Depends(require_io),
    db: Session = Depends(get_db),
) -> CaseSummaryItem:
    case = _get_owned_case(db, case_id, ctx.user)
    record_event(
        db,
        "CASE_ACCESSED",
        user=ctx.user,
        case_id=case.id,
        details={"crime_number": case.crime_number},
    )
    return build_case_summary(db, case, owner_username=ctx.user.username)


@router.patch("/{case_id}", response_model=CaseSummaryItem)
def update_case(
    case_id: uuid.UUID,
    payload: UpdateCaseRequest,
    ctx: AuthContext = Depends(require_io),
    db: Session = Depends(get_db),
) -> CaseSummaryItem:
    case = _get_owned_case(db, case_id, ctx.user)
    changed_fields: list[str] = []

    new_crime = payload.crime_number.strip() if payload.crime_number is not None else case.crime_number
    new_station = payload.station.strip() if payload.station is not None else case.station
    if new_crime != case.crime_number or new_station != case.station:
        dup = db.execute(
            select(Case).where(
                Case.owner_user_id == ctx.user.id,
                Case.crime_number == new_crime,
                Case.station == new_station,
                Case.id != case.id,
            )
        ).scalar_one_or_none()
        if dup is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Case '{new_crime}' at '{new_station}' already exists.",
            )

    if payload.crime_number is not None:
        case.crime_number = new_crime
        changed_fields.append("crime_number")
    if payload.incident_date is not None:
        case.incident_date = payload.incident_date
        changed_fields.append("incident_date")
    if payload.station is not None:
        case.station = new_station
        changed_fields.append("station")
    if payload.district is not None:
        case.district = payload.district.strip()
        changed_fields.append("district")
    if payload.description is not None:
        case.description = payload.description.strip() or None
        changed_fields.append("description")
    if payload.status is not None:
        case.status = payload.status
        changed_fields.append("status")

    case.last_activity_at = _utcnow()
    record_event(
        db,
        "CASE_UPDATED",
        user=ctx.user,
        case_id=case.id,
        details={"changed_fields": changed_fields, "status": case.status},
        commit=False,
    )
    db.commit()
    db.refresh(case)
    return build_case_summary(db, case, owner_username=ctx.user.username)


@router.post("/{case_id}/assign-folder", response_model=CaseSummaryItem)
def assign_evidence_folder(
    case_id: uuid.UUID,
    payload: AssignFolderRequest,
    ctx: AuthContext = Depends(require_io),
    db: Session = Depends(get_db),
) -> CaseSummaryItem:
    case = _get_owned_case(db, case_id, ctx.user)
    if case.evidence_folder_path is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Each case may be linked to exactly one evidence folder (FR-2.2). Folder is already assigned.",
        )

    try:
        validated = validate_evidence_folder(payload.evidence_folder_path, get_forbidden_roots())
    except EvidencePathError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    resolved_str = str(validated)
    _check_folder_not_assigned(db, resolved_str, exclude_case_id=case.id)

    case.evidence_folder_path = resolved_str
    case.last_activity_at = _utcnow()
    record_event(
        db,
        "FOLDER_ASSIGNED",
        user=ctx.user,
        case_id=case.id,
        source_file_ref=resolved_str,
        details={"assigned_on_create": False},
        commit=False,
    )
    db.commit()
    db.refresh(case)
    return build_case_summary(db, case, owner_username=ctx.user.username)


@router.post("/{case_id}/scan", response_model=ScanSummaryResponse)
def scan_case_folder(
    case_id: uuid.UUID,
    ctx: AuthContext = Depends(require_io),
    db: Session = Depends(get_db),
) -> ScanSummaryResponse:
    case = _get_owned_case(db, case_id, ctx.user)
    try:
        stats, files = scan_case_evidence_folder(db, case, ctx.user, mode="SCAN")
    except EvidencePathError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    return ScanSummaryResponse(
        case_id=case.id,
        mode="SCAN",
        scanned_at=_utcnow(),
        files_total=stats.files_total,
        files_new=stats.files_new,
        files_unchanged=stats.files_unchanged,
        files_ready=stats.files_ready,
        files_needs_ocr=stats.files_needs_ocr,
        files_unsupported=stats.files_unsupported,
        files_failed=stats.files_failed,
        files_skipped_symlink=stats.files_skipped_symlink,
        hash_mismatches=stats.hash_mismatches,
        missing_files=stats.missing_files,
        warnings=stats.warnings,
        files=[_to_file_item(f) for f in files],
    )


@router.post("/{case_id}/verify-integrity", response_model=ScanSummaryResponse)
def verify_case_integrity(
    case_id: uuid.UUID,
    ctx: AuthContext = Depends(require_io),
    db: Session = Depends(get_db),
) -> ScanSummaryResponse:
    case = _get_owned_case(db, case_id, ctx.user)
    try:
        stats, files = scan_case_evidence_folder(db, case, ctx.user, mode="VERIFY")
    except EvidencePathError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    return ScanSummaryResponse(
        case_id=case.id,
        mode="VERIFY",
        scanned_at=_utcnow(),
        files_total=stats.files_total,
        files_new=stats.files_new,
        files_unchanged=stats.files_unchanged,
        files_ready=stats.files_ready,
        files_needs_ocr=stats.files_needs_ocr,
        files_unsupported=stats.files_unsupported,
        files_failed=stats.files_failed,
        files_skipped_symlink=stats.files_skipped_symlink,
        hash_mismatches=stats.hash_mismatches,
        missing_files=stats.missing_files,
        warnings=stats.warnings,
        files=[_to_file_item(f) for f in files],
    )


@router.get("/{case_id}/files", response_model=list[CaseFileItem])
def list_case_files(
    case_id: uuid.UUID,
    status_filter: str | None = Query(default=None, alias="status"),
    record_type: str | None = Query(default=None),
    ctx: AuthContext = Depends(require_io),
    db: Session = Depends(get_db),
) -> list[CaseFileItem]:
    case = _get_owned_case(db, case_id, ctx.user)
    stmt = select(CaseFile).where(CaseFile.case_id == case.id)
    if status_filter:
        stmt = stmt.where(CaseFile.status == status_filter.strip().upper())
    if record_type:
        rt = record_type.strip().upper()
        stmt = stmt.where(func.coalesce(CaseFile.confirmed_record_type, CaseFile.detected_record_type) == rt)
    rows = db.execute(stmt.order_by(CaseFile.relative_path.asc())).scalars().all()
    return [_to_file_item(r) for r in rows]


@router.patch("/{case_id}/files/{file_id}", response_model=CaseFileItem)
def override_file_record_type(
    case_id: uuid.UUID,
    file_id: uuid.UUID,
    payload: OverrideRecordTypeRequest,
    ctx: AuthContext = Depends(require_io),
    db: Session = Depends(get_db),
) -> CaseFileItem:
    """Allow IO to correct any record-type misclassification (FR-3.4)."""
    case = _get_owned_case(db, case_id, ctx.user)
    cf = db.get(CaseFile, file_id)
    if cf is None or cf.case_id != case.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Case file not found.")

    previous_effective = cf.confirmed_record_type or cf.detected_record_type
    cf.confirmed_record_type = payload.record_type
    case.last_activity_at = _utcnow()

    record_event(
        db,
        "RECORD_TYPE_OVERRIDDEN",
        user=ctx.user,
        case_id=case.id,
        source_file_ref=cf.relative_path,
        details={
            "previous_type": previous_effective,
            "new_type": payload.record_type,
        },
        commit=False,
    )
    db.commit()
    db.refresh(cf)
    return _to_file_item(cf)
