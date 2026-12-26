"""Orchestrates deterministic file parsing per case or file subset with job tracking, idempotency,
and zero-PII audit logging (FR-3.3, FR-5.1–5.6, NFR-REL, NFR-SEC)."""

from __future__ import annotations

import logging
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.db.models import (
    Case,
    CaseFile,
    IngestionJob,
    IngestionJobItem,
    ParseRejection,
    ParsedBankTxn,
    ParsedCAF,
    ParsedCDR,
    ParsedIPDR,
    User,
)
from app.db.session import engine
from app.parsers.bank_parser import parse_bank_file
from app.parsers.base import FileParseResult
from app.parsers.cdr_parser import parse_cdr_file
from app.parsers.ipdr_parser import parse_ipdr_file
from app.parsers.caf_parser import parse_caf_file
from app.services.audit import record_event
from app.services.integrity import EvidencePathError, is_symlink_or_reparse, is_within_root

logger = logging.getLogger("tnp_cowork.parser")

_MODEL_BY_TYPE = {
    "CDR": ParsedCDR,
    "IPDR": ParsedIPDR,
    "CAF": ParsedCAF,
    "BANK": ParsedBankTxn,
}

_PARSER_FN_BY_TYPE = {
    "CDR": parse_cdr_file,
    "IPDR": parse_ipdr_file,
    "CAF": parse_caf_file,
    "BANK": parse_bank_file,
}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _clear_previous_file_records(db: Session, case_file_id: uuid.UUID) -> None:
    """Make explicit re-parsing idempotent by removing prior extracted rows for this single file only."""
    for model in (ParsedCDR, ParsedIPDR, ParsedCAF, ParsedBankTxn, ParseRejection):
        db.execute(delete(model).where(model.case_file_id == case_file_id))
    db.commit()


def _resolve_case_file_path(case: Case, cf: CaseFile) -> Path:
    if not case.evidence_folder_path:
        raise EvidencePathError("Case has no assigned evidence folder.")
    root = Path(case.evidence_folder_path).resolve(strict=True)
    target = (root / cf.relative_path).resolve(strict=False)
    if not is_within_root(target, root):
        raise EvidencePathError("Evidence file path escapes assigned case folder.")
    if is_symlink_or_reparse(target):
        raise EvidencePathError("Symbolic links/junctions cannot be parsed.")
    if not target.exists() or not target.is_file():
        raise EvidencePathError("Evidence file is missing from disk.")
    return target


def parse_case_files(
    db: Session,
    case: Case,
    user: User,
    *,
    file_ids: Iterable[uuid.UUID] | None = None,
) -> IngestionJob:
    """Explicitly parse selected files (or all READY files) of a scanned case strictly read-only.

    - A single file failure never aborts remaining files in the batch (NFR-REL).
    - Scanned PDFs/images are flagged NEEDS_OCR rather than failing.
    - All counts and outcomes are written to append-only audit_logs with zero raw PII.
    """
    t_job = time.perf_counter()
    stmt = select(CaseFile).where(CaseFile.case_id == case.id)
    if file_ids is not None:
        id_list = list(file_ids)
        if not id_list:
            raise ValueError("file_ids cannot be empty when specified.")
        stmt = stmt.where(CaseFile.id.in_(id_list))
    else:
        stmt = stmt.where(CaseFile.status.in_(["READY", "PARSED", "FAILED"]))

    candidates = list(db.execute(stmt.order_by(CaseFile.relative_path.asc())).scalars().all())
    if not candidates:
        raise ValueError("No eligible scanned files found to parse.")

    job = IngestionJob(
        case_id=case.id,
        job_type="PARSE",
        status="RUNNING",
        created_by=user.id,
        files_total=len(candidates),
        started_at=_utcnow(),
    )
    db.add(job)
    db.commit()
    db.refresh(job)

    record_event(
        db,
        "PARSE_STARTED",
        user=user,
        case_id=case.id,
        details={"job_id": str(job.id), "files_total": len(candidates)},
    )

    for cf in candidates:
        effective_type = cf.confirmed_record_type or cf.detected_record_type
        item = IngestionJobItem(
            job_id=job.id,
            case_file_id=cf.id,
            record_type=effective_type,
            status="RUNNING",
        )
        db.add(item)
        db.commit()
        db.refresh(item)

        if cf.status in {"NEEDS_OCR", "UNSUPPORTED", "SKIPPED_SYMLINK", "MISSING"}:
            item.status = "SKIPPED"
            item.error_message = cf.skip_reason or f"Skipped due to status {cf.status}."
            db.commit()
            continue

        parser_fn = _PARSER_FN_BY_TYPE.get(effective_type)
        if parser_fn is None:
            item.status = "SKIPPED"
            item.warnings_json = [f"Record type '{effective_type}' has no structured parser; skipped."]
            warnings = list(cf.warnings_json or [])
            warnings.append(f"Skipped structured parse: record type is '{effective_type}'.")
            cf.warnings_json = warnings
            db.commit()
            continue

        try:
            target_path = _resolve_case_file_path(case, cf)
        except EvidencePathError as exc:
            item.status = "FAILED"
            item.error_message = str(exc)
            cf.status = "FAILED"
            cf.skip_reason = str(exc)
            job.files_failed += 1
            record_event(
                db,
                "PARSE_FAILED",
                user=user,
                case_id=case.id,
                source_file_ref=cf.relative_path,
                details={"job_id": str(job.id), "record_type": effective_type, "reason": "path_error"},
                commit=False,
            )
            db.commit()
            continue

        # Clear any prior rows for this exact file so re-parse is idempotent
        _clear_previous_file_records(db, cf.id)
        cf.status = "PARSING"
        db.commit()

        raw_sa_conn = None
        try:
            raw_sa_conn = engine.raw_connection()
            driver_conn = raw_sa_conn.driver_connection
            res: FileParseResult = parser_fn(driver_conn, target_path, case.id, cf.id)
            raw_sa_conn.commit()
        except Exception as exc:
            if raw_sa_conn is not None:
                try:
                    raw_sa_conn.rollback()
                except Exception:
                    pass
            err_cls = type(exc).__name__
            err_msg = f"Parser error ({err_cls}): file could not be parsed cleanly."
            # ValueError from header detection is safe to surface (no raw PII)
            if isinstance(exc, ValueError):
                err_msg = str(exc)
            item.status = "FAILED"
            item.error_message = err_msg
            cf.status = "FAILED"
            cf.skip_reason = err_msg
            job.files_failed += 1
            logger.warning(
                "File parse failed",
                extra={"safe_extra": {"case_id": str(case.id), "record_type": effective_type, "error_type": err_cls}},
            )
            record_event(
                db,
                "PARSE_FAILED",
                user=user,
                case_id=case.id,
                source_file_ref=cf.relative_path,
                details={"job_id": str(job.id), "record_type": effective_type, "error_type": err_cls},
                commit=False,
            )
            db.commit()
            continue
        finally:
            if raw_sa_conn is not None:
                raw_sa_conn.close()

        if res.needs_ocr:
            cf.status = "NEEDS_OCR"
            cf.skip_reason = "PDF lacks an extractable text layer; requires OCR (optional Phase 6 module)."
            cf.warnings_json = res.warnings
            item.status = "SKIPPED"
            item.warnings_json = res.warnings
            item.duration_ms = res.duration_ms
            job.warnings_count += len(res.warnings)
            db.commit()
            continue

        cf.rows_read = res.rows_read
        cf.rows_parsed = res.rows_parsed
        cf.rows_rejected = res.rows_rejected
        cf.warnings_json = res.warnings
        cf.status = "PARSED"
        cf.skip_reason = None

        item.status = "COMPLETED"
        item.checkpoint_row_or_page = res.rows_read
        item.rows_read = res.rows_read
        item.rows_parsed = res.rows_parsed
        item.rows_rejected = res.rows_rejected
        item.warnings_json = res.warnings
        item.duration_ms = res.duration_ms

        job.files_completed += 1
        job.rows_read += res.rows_read
        job.rows_parsed += res.rows_parsed
        job.rows_rejected += res.rows_rejected
        job.warnings_count += len(res.warnings)

        record_event(
            db,
            "PARSE_COMPLETED",
            user=user,
            case_id=case.id,
            source_file_ref=cf.relative_path,
            details={
                "job_id": str(job.id),
                "record_type": effective_type,
                "rows_read": res.rows_read,
                "rows_parsed": res.rows_parsed,
                "rows_rejected": res.rows_rejected,
                "warnings_count": len(res.warnings),
                "duration_ms": res.duration_ms,
            },
            commit=False,
        )
        db.commit()

    job.duration_ms = int((time.perf_counter() - t_job) * 1000)
    job.completed_at = _utcnow()
    if job.files_failed == 0:
        job.status = "COMPLETED"
    elif job.files_completed > 0:
        job.status = "PARTIAL_FAILED"
    else:
        job.status = "FAILED"
    case.last_activity_at = _utcnow()
    db.commit()
    db.refresh(job)

    logger.info(
        "Case parse job finished",
        extra={
            "safe_extra": {
                "case_id": str(case.id),
                "job_id": str(job.id),
                "status": job.status,
                "rows_parsed": job.rows_parsed,
                "rows_rejected": job.rows_rejected,
                "duration_ms": job.duration_ms,
            }
        },
    )
    return job
