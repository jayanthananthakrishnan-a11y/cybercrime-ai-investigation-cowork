"""Strictly read-only evidence folder scanner with streaming SHA-256 hashing and tamper detection (FR-3, FR-4, FR-12.6)."""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models import Case, CaseFile, User
from app.services.audit import record_event
from app.services.integrity import (
    EvidencePathError,
    compute_file_sha256_chunked,
    is_symlink_or_reparse,
    is_within_root,
    validate_evidence_folder,
)
from app.services.type_detector import detect_file

logger = logging.getLogger("tnp_cowork.scanner")

_IGNORED_FILENAMES = frozenset({"desktop.ini", "thumbs.db", ".ds_store"})


def get_forbidden_roots() -> list[Path]:
    settings = get_settings()
    return [
        settings.outputs_dir,
        settings.secrets_dir,
        settings.logs_dir,
    ]


@dataclass
class ScanStats:
    files_total: int = 0
    files_new: int = 0
    files_unchanged: int = 0
    files_ready: int = 0
    files_needs_ocr: int = 0
    files_unsupported: int = 0
    files_failed: int = 0
    files_skipped_symlink: int = 0
    hash_mismatches: int = 0
    missing_files: int = 0
    warnings: list[str] = field(default_factory=list)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _record_status_counts(stats: ScanStats, status: str) -> None:
    if status == "READY":
        stats.files_ready += 1
    elif status == "NEEDS_OCR":
        stats.files_needs_ocr += 1
    elif status == "UNSUPPORTED":
        stats.files_unsupported += 1
    elif status == "FAILED":
        stats.files_failed += 1
    elif status == "SKIPPED_SYMLINK":
        stats.files_skipped_symlink += 1
    elif status == "HASH_MISMATCH":
        stats.hash_mismatches += 1


def _handle_walk_error(stats: ScanStats, err: OSError) -> None:
    stats.warnings.append(f"Directory traversal error skipped: {err.strerror or 'OS error'}")
    logger.warning("Folder traversal error", extra={"safe_extra": {"errno": err.errno}})


def scan_case_evidence_folder(
    db: Session,
    case: Case,
    user: User,
    *,
    mode: Literal["SCAN", "VERIFY"] = "SCAN",
    extra_excluded_roots: Iterable[Path] = (),
) -> tuple[ScanStats, list[CaseFile]]:
    """Traverse the case's assigned folder strictly read-only, hash raw bytes first, and update inventory.

    - Never creates, modifies, renames, or deletes any file in the evidence folder (FR-4.2).
    - Excludes system-managed outputs/secrets/logs folders (FR-12.6).
    - Skips symlinks and junctions without following them.
    - Records unreadable/permission errors cleanly without halting the scan (FR-3.5).
    - Detects SHA-256 hash mismatches and missing files on rescan/verify and logs to audit_logs.
    """
    if not case.evidence_folder_path:
        raise EvidencePathError("No evidence folder is assigned to this case.")

    excluded_roots = list(get_forbidden_roots()) + list(extra_excluded_roots)
    root = validate_evidence_folder(case.evidence_folder_path, excluded_roots)

    now = _utcnow()
    stats = ScanStats()

    existing_rows = db.execute(
        select(CaseFile).where(CaseFile.case_id == case.id)
    ).scalars().all()
    by_relpath: dict[str, CaseFile] = {row.relative_path: row for row in existing_rows}
    seen_relpaths: set[str] = set()

    for dirpath, dirnames, filenames in os.walk(
        root,
        topdown=True,
        followlinks=False,
        onerror=lambda e: _handle_walk_error(stats, e),
    ):
        current_dir = Path(dirpath)

        # Prune forbidden directories (e.g., outputs folder) and symlinked/junction directories
        kept_dirs: list[str] = []
        for dname in sorted(dirnames):
            child = current_dir / dname
            if any(is_within_root(child, excl) for excl in excluded_roots):
                stats.warnings.append(f"Excluded system-managed directory from scan: {dname}")
                continue
            if is_symlink_or_reparse(child):
                rel = child.relative_to(root).as_posix()
                seen_relpaths.add(rel)
                stats.files_total += 1
                stats.files_skipped_symlink += 1
                row = by_relpath.get(rel)
                if row is None:
                    row = CaseFile(
                        case_id=case.id,
                        relative_path=rel,
                        file_name=dname,
                        detected_file_kind="SYMLINK",
                        detected_record_type="OTHER",
                        status="SKIPPED_SYMLINK",
                        skip_reason="Symbolic link or junction directory skipped (not traversed).",
                        last_scanned_at=now,
                    )
                    db.add(row)
                    by_relpath[rel] = row
                    stats.files_new += 1
                else:
                    row.is_missing = False
                    row.status = "SKIPPED_SYMLINK"
                    row.last_scanned_at = now
                    stats.files_unchanged += 1
                continue
            kept_dirs.append(dname)
        dirnames[:] = kept_dirs

        for fname in sorted(filenames):
            if fname.lower() in _IGNORED_FILENAMES:
                continue

            fpath = current_dir / fname
            if any(is_within_root(fpath, excl) for excl in excluded_roots):
                continue

            rel = fpath.relative_to(root).as_posix()
            seen_relpaths.add(rel)
            stats.files_total += 1
            existing = by_relpath.get(rel)
            is_new = existing is None

            # 1. Symlink / junction check before opening
            if is_symlink_or_reparse(fpath):
                reason = "Symbolic link or junction file skipped (not hashed or followed)."
                if existing is None:
                    existing = CaseFile(
                        case_id=case.id,
                        relative_path=rel,
                        file_name=fname,
                        file_ext=fpath.suffix.lower() or None,
                        detected_file_kind="SYMLINK",
                        detected_record_type="OTHER",
                        status="SKIPPED_SYMLINK",
                        skip_reason=reason,
                        last_scanned_at=now,
                    )
                    db.add(existing)
                    by_relpath[rel] = existing
                    stats.files_new += 1
                else:
                    existing.status = "SKIPPED_SYMLINK"
                    existing.skip_reason = reason
                    existing.is_missing = False
                    existing.last_scanned_at = now
                    stats.files_unchanged += 1
                stats.files_skipped_symlink += 1
                continue

            # 2. Capture stat metadata safely
            file_size: int | None = None
            file_mtime: datetime | None = None
            try:
                st = os.lstat(fpath)
                file_size = st.st_size
                file_mtime = datetime.fromtimestamp(st.st_mtime, tz=timezone.utc)
            except OSError as exc:
                reason = f"Unable to read file metadata: {exc.strerror or 'OS error'}"
                if existing is None:
                    existing = CaseFile(
                        case_id=case.id,
                        relative_path=rel,
                        file_name=fname,
                        file_ext=fpath.suffix.lower() or None,
                        detected_file_kind="ERROR",
                        detected_record_type="OTHER",
                        status="FAILED",
                        skip_reason=reason,
                        last_scanned_at=now,
                    )
                    db.add(existing)
                    by_relpath[rel] = existing
                    stats.files_new += 1
                else:
                    existing.status = "FAILED"
                    existing.skip_reason = reason
                    existing.is_missing = False
                    existing.last_scanned_at = now
                stats.files_failed += 1
                stats.warnings.append(f"Metadata error for '{rel}': {exc.strerror or 'OS error'}")
                continue

            # 3. Compute streaming SHA-256 of raw bytes FIRST before any inspection/parsing (FR-4.1)
            try:
                digest, bytes_read = compute_file_sha256_chunked(fpath)
                file_size = bytes_read
            except PermissionError:
                reason = "Permission denied while reading file."
                digest = None
            except OSError as exc:
                reason = f"Read error while hashing file: {exc.strerror or 'OS error'}"
                digest = None

            if digest is None:
                if existing is None:
                    existing = CaseFile(
                        case_id=case.id,
                        relative_path=rel,
                        file_name=fname,
                        file_ext=fpath.suffix.lower() or None,
                        file_size_bytes=file_size,
                        file_mtime_utc=file_mtime,
                        detected_file_kind="ERROR",
                        detected_record_type="OTHER",
                        status="FAILED",
                        skip_reason=reason,
                        last_scanned_at=now,
                    )
                    db.add(existing)
                    by_relpath[rel] = existing
                    stats.files_new += 1
                else:
                    existing.status = "FAILED"
                    existing.skip_reason = reason
                    existing.is_missing = False
                    existing.last_scanned_at = now
                stats.files_failed += 1
                stats.warnings.append(f"Failed to read '{rel}': {reason}")
                continue

            # 4. Detect file kind & record type strictly read-only (only after hashing!)
            try:
                detection = detect_file(fpath)
            except (PermissionError, OSError) as exc:
                reason = f"Unreadable during type inspection: {exc.strerror or 'OS error'}"
                if existing is None:
                    existing = CaseFile(
                        case_id=case.id,
                        relative_path=rel,
                        file_name=fname,
                        file_ext=fpath.suffix.lower() or None,
                        file_size_bytes=file_size,
                        file_mtime_utc=file_mtime,
                        detected_file_kind="ERROR",
                        detected_record_type="OTHER",
                        sha256_hash=digest,
                        hashed_at=now,
                        status="FAILED",
                        skip_reason=reason,
                        last_scanned_at=now,
                    )
                    db.add(existing)
                    by_relpath[rel] = existing
                    stats.files_new += 1
                else:
                    existing.status = "FAILED"
                    existing.skip_reason = reason
                    existing.is_missing = False
                    existing.last_scanned_at = now
                stats.files_failed += 1
                stats.warnings.append(f"Inspection error for '{rel}': {reason}")
                continue

            # 5. Persist new row OR verify hash against previously stored SHA-256
            if existing is None:
                row = CaseFile(
                    case_id=case.id,
                    relative_path=rel,
                    file_name=fname,
                    file_ext=fpath.suffix.lower() or None,
                    mime_type=detection.mime_type,
                    file_size_bytes=file_size,
                    file_mtime_utc=file_mtime,
                    detected_file_kind=detection.file_kind,
                    detected_record_type=detection.record_type,
                    sha256_hash=digest,
                    hashed_at=now,
                    status=detection.status,
                    skip_reason=detection.skip_reason,
                    is_missing=False,
                    last_scanned_at=now,
                )
                db.add(row)
                by_relpath[rel] = row
                stats.files_new += 1
                _record_status_counts(stats, row.status)
            else:
                hash_changed = (
                    existing.sha256_hash is not None and existing.sha256_hash != digest
                )
                existing.file_size_bytes = file_size
                existing.file_mtime_utc = file_mtime
                existing.mime_type = detection.mime_type
                existing.detected_file_kind = detection.file_kind
                existing.detected_record_type = detection.record_type
                existing.is_missing = False
                existing.last_scanned_at = now

                if hash_changed:
                    # Preserve original baseline hash in previous_sha256_hash if not already captured
                    original_baseline = existing.previous_sha256_hash or existing.sha256_hash
                    existing.previous_sha256_hash = original_baseline
                    existing.sha256_hash = digest
                    existing.hashed_at = now
                    existing.status = "HASH_MISMATCH"
                    existing.skip_reason = (
                        "SHA-256 hash mismatch detected — file contents changed since initial scan."
                    )
                    warnings = list(existing.warnings_json or [])
                    warnings.append(
                        f"Hash mismatch detected at {now.isoformat()}: baseline differs from current bytes."
                    )
                    existing.warnings_json = warnings
                    stats.hash_mismatches += 1
                    stats.warnings.append(f"HASH MISMATCH: {rel}")

                    record_event(
                        db,
                        "HASH_MISMATCH",
                        user=user,
                        case_id=case.id,
                        source_file_ref=rel,
                        details={
                            "expected_sha256": original_baseline,
                            "observed_sha256": digest,
                            "mode": mode,
                        },
                        commit=False,
                    )
                else:
                    if existing.sha256_hash is None:
                        existing.sha256_hash = digest
                        existing.hashed_at = now
                    # Keep PARSED/PARSING/HASH_MISMATCH state if previously set; otherwise refresh detection status
                    if existing.status not in {"PARSED", "PARSING", "HASH_MISMATCH"}:
                        existing.status = detection.status
                        existing.skip_reason = detection.skip_reason
                    stats.files_unchanged += 1
                    _record_status_counts(stats, existing.status)

    # 6. Flag previously known files that are now missing from disk
    for rel, row in by_relpath.items():
        if rel not in seen_relpaths and row.detected_file_kind != "SYMLINK":
            was_missing = row.is_missing
            row.is_missing = True
            row.status = "MISSING"
            row.skip_reason = "File no longer present in the evidence folder."
            row.last_scanned_at = now
            stats.missing_files += 1
            if not was_missing:
                stats.warnings.append(f"MISSING FILE: {rel}")
                record_event(
                    db,
                    "FILE_MISSING",
                    user=user,
                    case_id=case.id,
                    source_file_ref=rel,
                    details={"last_known_sha256": row.sha256_hash, "mode": mode},
                    commit=False,
                )

    case.last_activity_at = now

    event_name = "INTEGRITY_VERIFIED" if mode == "VERIFY" else "FOLDER_SCAN"
    record_event(
        db,
        event_name,
        user=user,
        case_id=case.id,
        source_file_ref=str(root),
        details={
            "files_total": stats.files_total,
            "files_new": stats.files_new,
            "files_unchanged": stats.files_unchanged,
            "files_ready": stats.files_ready,
            "files_needs_ocr": stats.files_needs_ocr,
            "files_unsupported": stats.files_unsupported,
            "files_failed": stats.files_failed,
            "files_skipped_symlink": stats.files_skipped_symlink,
            "hash_mismatches": stats.hash_mismatches,
            "missing_files": stats.missing_files,
        },
        commit=False,
    )
    db.commit()

    all_files = db.execute(
        select(CaseFile)
        .where(CaseFile.case_id == case.id)
        .order_by(CaseFile.relative_path.asc())
    ).scalars().all()

    logger.info(
        "Evidence folder scan complete",
        extra={
            "safe_extra": {
                "case_id": str(case.id),
                "mode": mode,
                "files_total": stats.files_total,
                "hash_mismatches": stats.hash_mismatches,
                "missing_files": stats.missing_files,
            }
        },
    )
    return stats, list(all_files)
