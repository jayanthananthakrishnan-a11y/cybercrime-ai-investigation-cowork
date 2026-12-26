"""IO-only Deterministic Parsing, Import Summary, Rejections & Normalized Record Query API (FR-3.3, FR-5.1–5.6)."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from app.auth.rbac import AuthContext, require_io
from app.db.models import (
    CaseFile,
    IngestionJob,
    IngestionJobItem,
    ParseRejection,
    ParsedBankTxn,
    ParsedCAF,
    ParsedCDR,
    ParsedIPDR,
)
from app.db.session import get_db
from app.routers.cases import _get_owned_case, _to_file_item
from app.schemas import (
    ImportSummaryResponse,
    IngestionJobItemOut,
    IngestionJobOut,
    PaginatedRecordsResponse,
    RejectionItemOut,
    TriggerParseRequest,
)
from app.services.parse_service import parse_case_files

router = APIRouter(prefix="/api/cases/{case_id}", tags=["parsing"])


def _build_job_out(db: Session, job: IngestionJob) -> IngestionJobOut:
    items = db.execute(
        select(IngestionJobItem, CaseFile.file_name, CaseFile.relative_path)
        .join(CaseFile, CaseFile.id == IngestionJobItem.case_file_id)
        .where(IngestionJobItem.job_id == job.id)
        .order_by(CaseFile.relative_path.asc())
    ).all()
    return IngestionJobOut(
        id=job.id,
        case_id=job.case_id,
        job_type=job.job_type,
        status=job.status,
        files_total=job.files_total,
        files_completed=job.files_completed,
        files_failed=job.files_failed,
        rows_read=job.rows_read,
        rows_parsed=job.rows_parsed,
        rows_rejected=job.rows_rejected,
        warnings_count=job.warnings_count,
        duration_ms=job.duration_ms,
        started_at=job.started_at,
        completed_at=job.completed_at,
        items=[
            IngestionJobItemOut(
                id=it.id,
                case_file_id=it.case_file_id,
                file_name=fname,
                relative_path=rpath,
                record_type=it.record_type,
                status=it.status,
                rows_read=it.rows_read,
                rows_parsed=it.rows_parsed,
                rows_rejected=it.rows_rejected,
                duration_ms=it.duration_ms,
                warnings_json=list(it.warnings_json or []),
                error_message=it.error_message,
            )
            for it, fname, rpath in items
        ],
    )


@router.post("/parse", response_model=IngestionJobOut)
def trigger_case_parse(
    case_id: uuid.UUID,
    payload: TriggerParseRequest = TriggerParseRequest(),
    ctx: AuthContext = Depends(require_io),
    db: Session = Depends(get_db),
) -> IngestionJobOut:
    """Explicit IO-confirmed parsing for selected files or all READY files in a case (FR-3.3)."""
    case = _get_owned_case(db, case_id, ctx.user)
    try:
        job = parse_case_files(db, case, ctx.user, file_ids=payload.file_ids)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return _build_job_out(db, job)


@router.post("/files/{file_id}/parse", response_model=IngestionJobOut)
def trigger_single_file_parse(
    case_id: uuid.UUID,
    file_id: uuid.UUID,
    ctx: AuthContext = Depends(require_io),
    db: Session = Depends(get_db),
) -> IngestionJobOut:
    """Explicitly parse or re-parse a single scanned evidence file (FR-3.3)."""
    case = _get_owned_case(db, case_id, ctx.user)
    cf = db.get(CaseFile, file_id)
    if cf is None or cf.case_id != case.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Case file not found.")
    try:
        job = parse_case_files(db, case, ctx.user, file_ids=[file_id])
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return _build_job_out(db, job)


@router.get("/import-summary", response_model=ImportSummaryResponse)
def get_import_summary(
    case_id: uuid.UUID,
    ctx: AuthContext = Depends(require_io),
    db: Session = Depends(get_db),
) -> ImportSummaryResponse:
    case = _get_owned_case(db, case_id, ctx.user)
    files = list(
        db.execute(
            select(CaseFile).where(CaseFile.case_id == case.id).order_by(CaseFile.relative_path.asc())
        ).scalars().all()
    )

    counts_by_type = {
        "CDR": db.execute(select(func.count(ParsedCDR.id)).where(ParsedCDR.case_id == case.id)).scalar() or 0,
        "IPDR": db.execute(select(func.count(ParsedIPDR.id)).where(ParsedIPDR.case_id == case.id)).scalar() or 0,
        "CAF": db.execute(select(func.count(ParsedCAF.id)).where(ParsedCAF.case_id == case.id)).scalar() or 0,
        "BANK": db.execute(select(func.count(ParsedBankTxn.id)).where(ParsedBankTxn.case_id == case.id)).scalar() or 0,
    }

    latest_job_row = db.execute(
        select(IngestionJob)
        .where(IngestionJob.case_id == case.id)
        .order_by(desc(IngestionJob.created_at))
        .limit(1)
    ).scalar_one_or_none()

    return ImportSummaryResponse(
        case_id=case.id,
        total_files=len(files),
        parsed_files=sum(1 for f in files if f.status == "PARSED"),
        needs_ocr_files=sum(1 for f in files if f.status == "NEEDS_OCR"),
        failed_files=sum(1 for f in files if f.status == "FAILED"),
        total_rows_read=sum(f.rows_read for f in files),
        total_rows_parsed=sum(f.rows_parsed for f in files),
        total_rows_rejected=sum(f.rows_rejected for f in files),
        total_warnings=sum(len(f.warnings_json or []) for f in files),
        counts_by_record_type=counts_by_type,
        latest_job=_build_job_out(db, latest_job_row) if latest_job_row else None,
        files=[_to_file_item(f) for f in files],
    )


@router.get("/rejections", response_model=list[RejectionItemOut])
def list_parse_rejections(
    case_id: uuid.UUID,
    file_id: uuid.UUID | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=1000),
    ctx: AuthContext = Depends(require_io),
    db: Session = Depends(get_db),
) -> list[RejectionItemOut]:
    case = _get_owned_case(db, case_id, ctx.user)
    stmt = (
        select(ParseRejection, CaseFile.file_name)
        .join(CaseFile, CaseFile.id == ParseRejection.case_file_id)
        .where(ParseRejection.case_id == case.id)
    )
    if file_id:
        stmt = stmt.where(ParseRejection.case_file_id == file_id)
    rows = db.execute(stmt.order_by(ParseRejection.id.desc()).limit(limit)).all()
    return [
        RejectionItemOut(
            id=r.id,
            case_file_id=r.case_file_id,
            file_name=fname,
            source_row_or_page=r.source_row_or_page,
            reason_code=r.reason_code,
            reason_text=r.reason_text,
            created_at=r.created_at,
        )
        for r, fname in rows
    ]


@router.get("/records/{record_type}", response_model=PaginatedRecordsResponse)
def query_normalized_records(
    case_id: uuid.UUID,
    record_type: str,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    search: str | None = Query(default=None, max_length=120),
    file_id: uuid.UUID | None = Query(default=None),
    ctx: AuthContext = Depends(require_io),
    db: Session = Depends(get_db),
) -> PaginatedRecordsResponse:
    """Query paginated, normalized records with source provenance (returns masked PII by default)."""
    case = _get_owned_case(db, case_id, ctx.user)
    rt = record_type.strip().upper()
    if rt not in {"CDR", "IPDR", "CAF", "BANK"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="record_type must be one of CDR, IPDR, CAF, BANK.",
        )

    offset = (page - 1) * page_size
    items: list[dict[str, Any]] = []

    if rt == "CDR":
        base = select(ParsedCDR, CaseFile.file_name).join(CaseFile, CaseFile.id == ParsedCDR.case_file_id).where(ParsedCDR.case_id == case.id)
        cnt_stmt = select(func.count(ParsedCDR.id)).where(ParsedCDR.case_id == case.id)
        if file_id:
            base = base.where(ParsedCDR.case_file_id == file_id)
            cnt_stmt = cnt_stmt.where(ParsedCDR.case_file_id == file_id)
        if search:
            q = f"%{search.strip()}%"
            cond = (ParsedCDR.calling_number.ilike(q)) | (ParsedCDR.called_number.ilike(q)) | (ParsedCDR.imei.ilike(q))
            base = base.where(cond)
            cnt_stmt = cnt_stmt.where(cond)
        total = db.execute(cnt_stmt).scalar() or 0
        rows = db.execute(base.order_by(ParsedCDR.id.asc()).offset(offset).limit(page_size)).all()
        items = [
            {
                "id": r.id,
                "file_name": fn,
                "source_row": r.source_row,
                "calling_number": r.calling_number,
                "called_number": r.called_number,
                "call_datetime": r.call_datetime.isoformat() if r.call_datetime else None,
                "raw_datetime": r.raw_datetime,
                "duration_sec": r.duration_sec,
                "call_type": r.call_type,
                "is_call_forwarded": r.is_call_forwarded,
                "imei": r.imei,
                "imsi": r.imsi,
                "cell_id": r.cell_id,
                "tower_location": r.tower_location,
            }
            for r, fn in rows
        ]

    elif rt == "IPDR":
        base = select(ParsedIPDR, CaseFile.file_name).join(CaseFile, CaseFile.id == ParsedIPDR.case_file_id).where(ParsedIPDR.case_id == case.id)
        cnt_stmt = select(func.count(ParsedIPDR.id)).where(ParsedIPDR.case_id == case.id)
        if file_id:
            base = base.where(ParsedIPDR.case_file_id == file_id)
            cnt_stmt = cnt_stmt.where(ParsedIPDR.case_file_id == file_id)
        if search:
            q = search.strip()
            cond = (ParsedIPDR.subscriber_number.ilike(f"%{q}%"))
            base = base.where(cond)
            cnt_stmt = cnt_stmt.where(cond)
        total = db.execute(cnt_stmt).scalar() or 0
        rows = db.execute(base.order_by(ParsedIPDR.id.asc()).offset(offset).limit(page_size)).all()
        items = [
            {
                "id": r.id,
                "file_name": fn,
                "source_row": r.source_row,
                "subscriber_number": r.subscriber_number,
                "src_ip": str(r.src_ip) if r.src_ip else None,
                "src_port": r.src_port,
                "dst_ip": str(r.dst_ip) if r.dst_ip else None,
                "dst_port": r.dst_port,
                "session_start": r.session_start.isoformat() if r.session_start else None,
                "session_end": r.session_end.isoformat() if r.session_end else None,
                "data_volume_bytes": r.data_volume_bytes,
                "public_ip": str(r.public_ip) if r.public_ip else None,
                "nat_port": r.nat_port,
            }
            for r, fn in rows
        ]

    elif rt == "CAF":
        base = select(ParsedCAF, CaseFile.file_name).join(CaseFile, CaseFile.id == ParsedCAF.case_file_id).where(ParsedCAF.case_id == case.id)
        cnt_stmt = select(func.count(ParsedCAF.id)).where(ParsedCAF.case_id == case.id)
        if file_id:
            base = base.where(ParsedCAF.case_file_id == file_id)
            cnt_stmt = cnt_stmt.where(ParsedCAF.case_file_id == file_id)
        if search:
            q = f"%{search.strip()}%"
            cond = (ParsedCAF.phone_number.ilike(q)) | (ParsedCAF.subscriber_name.ilike(q)) | (ParsedCAF.imei_at_activation.ilike(q))
            base = base.where(cond)
            cnt_stmt = cnt_stmt.where(cond)
        total = db.execute(cnt_stmt).scalar() or 0
        rows = db.execute(base.order_by(ParsedCAF.id.asc()).offset(offset).limit(page_size)).all()
        items = [
            {
                "id": r.id,
                "file_name": fn,
                "source_row_or_page": r.source_row_or_page,
                "phone_number": r.phone_number,
                "subscriber_name": r.subscriber_name,
                "father_spouse_name": r.father_spouse_name,
                "dob": r.dob.isoformat() if r.dob else None,
                "id_type": r.id_type,
                "id_number_masked": r.id_number_masked,
                "sim_iccid": r.sim_iccid,
                "imei_at_activation": r.imei_at_activation,
                "activation_date": r.activation_date.isoformat() if r.activation_date else None,
                "operator": r.operator,
                "circle": r.circle,
            }
            for r, fn in rows
        ]

    else:  # BANK
        base = select(ParsedBankTxn, CaseFile.file_name).join(CaseFile, CaseFile.id == ParsedBankTxn.case_file_id).where(ParsedBankTxn.case_id == case.id)
        cnt_stmt = select(func.count(ParsedBankTxn.id)).where(ParsedBankTxn.case_id == case.id)
        if file_id:
            base = base.where(ParsedBankTxn.case_file_id == file_id)
            cnt_stmt = cnt_stmt.where(ParsedBankTxn.case_file_id == file_id)
        if search:
            q = f"%{search.strip()}%"
            cond = (ParsedBankTxn.narration.ilike(q)) | (ParsedBankTxn.upi_ref_no.ilike(q)) | (ParsedBankTxn.counterparty.ilike(q))
            base = base.where(cond)
            cnt_stmt = cnt_stmt.where(cond)
        total = db.execute(cnt_stmt).scalar() or 0
        rows = db.execute(base.order_by(ParsedBankTxn.id.asc()).offset(offset).limit(page_size)).all()
        items = [
            {
                "id": r.id,
                "file_name": fn,
                "source_row_or_page": r.source_row_or_page,
                "bank_name": r.bank_name,
                "account_no_masked": r.account_no_masked,
                "txn_date": r.txn_date.isoformat() if r.txn_date else None,
                "txn_datetime": r.txn_datetime.isoformat() if r.txn_datetime else None,
                "narration": r.narration,
                "debit": str(r.debit) if r.debit is not None else None,
                "credit": str(r.credit) if r.credit is not None else None,
                "balance": str(r.balance) if r.balance is not None else None,
                "mode": r.mode,
                "counterparty": r.counterparty,
                "upi_ref_no": r.upi_ref_no,
            }
            for r, fn in rows
        ]

    return PaginatedRecordsResponse(
        record_type=rt,  # type: ignore[arg-type]
        total=total,
        page=page,
        page_size=page_size,
        items=items,
    )
