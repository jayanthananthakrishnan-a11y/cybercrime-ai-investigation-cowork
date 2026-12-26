"""Phase 1 SQLAlchemy ORM models: users, user_sessions, app_settings, model_releases, audit_logs."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Identity,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import INET, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("role IN ('IO', 'ADMIN')", name="ck_users_role"),
        CheckConstraint(
            "inactivity_timeout_min >= 1 AND inactivity_timeout_min <= 240",
            name="ck_users_timeout_range",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    username: Mapped[str] = mapped_column(String(80), unique=True, nullable=False, index=True)
    full_name: Mapped[str] = mapped_column(String(160), nullable=False)
    badge_no: Mapped[str | None] = mapped_column(String(64), nullable=True)
    role: Mapped[str] = mapped_column(String(16), nullable=False)  # 'IO' or 'ADMIN'
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    inactivity_timeout_min: Mapped[int] = mapped_column(Integer, nullable=False, default=30)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    sessions: Mapped[list["UserSession"]] = relationship(back_populates="user")


class UserSession(Base):
    """Server-side revocable session table enabling backend-enforced inactivity lock (FR-1.4)."""

    __tablename__ = "user_sessions"
    __table_args__ = (Index("ix_user_sessions_user_active", "user_id", "is_revoked"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    computer_name: Mapped[str] = mapped_column(String(128), nullable=False)
    is_locked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_revoked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    last_activity_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    user: Mapped["User"] = relationship(back_populates="sessions")


class AppSetting(Base):
    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )


class ModelRelease(Base):
    """Tracks local AI model releases, licenses, and SHA-256 hashes (FR-15.2, FR-15.9)."""

    __tablename__ = "model_releases"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    version: Mapped[str] = mapped_column(String(64), nullable=False)
    base_model: Mapped[str] = mapped_column(String(120), nullable=False)
    quantization: Mapped[str] = mapped_column(String(40), nullable=False)
    license: Mapped[str] = mapped_column(String(80), nullable=False)
    ollama_tag: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    sha256_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="PENDING_INSTALL")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    installed_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    installed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class AuditLog(Base):
    """Append-only audit trail protected by PostgreSQL triggers (FR-13.1, FR-13.2, FR-15.9)."""

    __tablename__ = "audit_logs"
    __table_args__ = (
        Index("ix_audit_logs_created_at", "created_at"),
        Index("ix_audit_logs_event_type", "event_type"),
        Index("ix_audit_logs_username", "username"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=False), primary_key=True)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    username: Mapped[str | None] = mapped_column(String(80), nullable=True)
    role: Mapped[str | None] = mapped_column(String(16), nullable=True)
    computer_name: Mapped[str] = mapped_column(String(128), nullable=False)
    case_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    source_file_ref: Mapped[str | None] = mapped_column(Text, nullable=True)
    model_version: Mapped[str | None] = mapped_column(String(120), nullable=True)
    details_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class Case(Base):
    """Investigation case owned by an Investigating Officer (FR-2.1, FR-2.2, FR-2.3)."""

    __tablename__ = "cases"
    __table_args__ = (
        CheckConstraint(
            "status IN ('OPEN', 'UNDER_ANALYSIS', 'CLOSED')",
            name="ck_cases_status",
        ),
        UniqueConstraint(
            "owner_user_id",
            "crime_number",
            "station",
            name="uq_cases_owner_crime_station",
        ),
        Index("ix_cases_owner_activity", "owner_user_id", "last_activity_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    owner_user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    crime_number: Mapped[str] = mapped_column(String(100), nullable=False)
    incident_date: Mapped[object | None] = mapped_column(Date, nullable=True)
    station: Mapped[str] = mapped_column(String(160), nullable=False)
    district: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    evidence_folder_path: Mapped[str | None] = mapped_column(Text, unique=True, nullable=True)
    output_folder_path: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="OPEN")
    last_activity_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    owner: Mapped["User"] = relationship()
    files: Mapped[list["CaseFile"]] = relationship(
        back_populates="case", cascade="all, delete-orphan"
    )


class CaseFile(Base):
    """Inventory metadata and raw-byte SHA-256 hash for each evidence file (FR-3, FR-4.1, FR-4.2)."""

    __tablename__ = "case_files"
    __table_args__ = (
        CheckConstraint(
            "detected_file_kind IN ('CSV', 'XLSX', 'XLS', 'NATIVE_PDF', 'SCANNED_PDF', 'IMAGE', 'TEXT', 'SYMLINK', 'UNSUPPORTED', 'ERROR')",
            name="ck_case_files_kind",
        ),
        CheckConstraint(
            "detected_record_type IN ('CDR', 'IPDR', 'CAF', 'BANK', 'OTHER')",
            name="ck_case_files_detected_record_type",
        ),
        CheckConstraint(
            "confirmed_record_type IS NULL OR confirmed_record_type IN ('CDR', 'IPDR', 'CAF', 'BANK', 'OTHER')",
            name="ck_case_files_confirmed_record_type",
        ),
        CheckConstraint(
            "status IN ('READY', 'NEEDS_OCR', 'UNSUPPORTED', 'PARSING', 'PARSED', 'FAILED', 'HASH_MISMATCH', 'MISSING', 'SKIPPED_SYMLINK')",
            name="ck_case_files_status",
        ),
        UniqueConstraint("case_id", "relative_path", name="uq_case_files_case_relpath"),
        Index("ix_case_files_case_status", "case_id", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    case_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("cases.id", ondelete="CASCADE"), nullable=False
    )
    relative_path: Mapped[str] = mapped_column(Text, nullable=False)
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    file_ext: Mapped[str | None] = mapped_column(String(32), nullable=True)
    mime_type: Mapped[str | None] = mapped_column(String(128), nullable=True)
    file_size_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    file_mtime_utc: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    detected_file_kind: Mapped[str] = mapped_column(String(24), nullable=False, default="UNSUPPORTED")
    detected_record_type: Mapped[str] = mapped_column(String(16), nullable=False, default="OTHER")
    confirmed_record_type: Mapped[str | None] = mapped_column(String(16), nullable=True)
    sha256_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    previous_sha256_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    hashed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="UNSUPPORTED")
    skip_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_missing: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    rows_read: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rows_parsed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rows_rejected: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    warnings_json: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    last_scanned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )

    case: Mapped["Case"] = relationship(back_populates="files")


# --- Phase 3: Resumable Ingestion Jobs, Rejections & Normalized Record Tables ---


class IngestionJob(Base):
    """Tracks batch/single-file parse jobs and durations (NFR-REL, FR-5.6)."""

    __tablename__ = "ingestion_jobs"
    __table_args__ = (
        CheckConstraint("job_type IN ('PARSE', 'OCR')", name="ck_ingestion_jobs_type"),
        CheckConstraint(
            "status IN ('PENDING', 'RUNNING', 'COMPLETED', 'PARTIAL_FAILED', 'FAILED')",
            name="ck_ingestion_jobs_status",
        ),
        Index("ix_ingestion_jobs_case_created", "case_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    case_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("cases.id", ondelete="CASCADE"), nullable=False
    )
    job_type: Mapped[str] = mapped_column(String(16), nullable=False, default="PARSE")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="PENDING")
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    files_total: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    files_completed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    files_failed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rows_read: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rows_parsed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rows_rejected: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    warnings_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )

    items: Mapped[list["IngestionJobItem"]] = relationship(
        back_populates="job", cascade="all, delete-orphan"
    )


class IngestionJobItem(Base):
    __tablename__ = "ingestion_job_items"
    __table_args__ = (
        CheckConstraint(
            "status IN ('PENDING', 'RUNNING', 'COMPLETED', 'SKIPPED', 'FAILED')",
            name="ck_ingestion_job_items_status",
        ),
        Index("ix_ingestion_job_items_job", "job_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    job_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("ingestion_jobs.id", ondelete="CASCADE"), nullable=False
    )
    case_file_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("case_files.id", ondelete="CASCADE"), nullable=False
    )
    record_type: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="PENDING")
    checkpoint_row_or_page: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rows_read: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rows_parsed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rows_rejected: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    warnings_json: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    job: Mapped["IngestionJob"] = relationship(back_populates="items")


class ParseRejection(Base):
    """Per-row rejection audit kept strictly inside PostgreSQL (FR-5.6, NFR-SEC)."""

    __tablename__ = "parse_rejections"
    __table_args__ = (
        Index("ix_parse_rejections_case_file", "case_id", "case_file_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=False), primary_key=True)
    case_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("cases.id", ondelete="CASCADE"), nullable=False
    )
    case_file_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("case_files.id", ondelete="CASCADE"), nullable=False
    )
    source_row_or_page: Mapped[int] = mapped_column(Integer, nullable=False)
    reason_code: Mapped[str] = mapped_column(String(64), nullable=False)
    reason_text: Mapped[str] = mapped_column(Text, nullable=False)
    # Encrypted raw snippet stored inside DB only for IO inspection; never written to external logs
    raw_preview_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class ParsedCDR(Base):
    """Normalized Call Detail Records linked to source file & 1-indexed row (FR-5.1, FR-5.5)."""

    __tablename__ = "parsed_cdr"
    __table_args__ = (
        Index("ix_parsed_cdr_case_calling", "case_id", "calling_number"),
        Index("ix_parsed_cdr_case_called", "case_id", "called_number"),
        Index("ix_parsed_cdr_case_dt", "case_id", "call_datetime"),
        Index("ix_parsed_cdr_calling", "calling_number"),
        Index("ix_parsed_cdr_called", "called_number"),
        Index("ix_parsed_cdr_imei", "imei"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=False), primary_key=True)
    case_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("cases.id", ondelete="CASCADE"), nullable=False
    )
    case_file_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("case_files.id", ondelete="CASCADE"), nullable=False
    )
    source_row: Mapped[int] = mapped_column(Integer, nullable=False)
    calling_number: Mapped[str] = mapped_column(String(32), nullable=False)
    called_number: Mapped[str] = mapped_column(String(32), nullable=False)
    call_datetime: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    raw_datetime: Mapped[str | None] = mapped_column(String(64), nullable=True)
    duration_sec: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    call_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    is_call_forwarded: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    imei: Mapped[str | None] = mapped_column(String(32), nullable=True)
    imsi: Mapped[str | None] = mapped_column(String(32), nullable=True)
    cell_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    tower_location: Mapped[str | None] = mapped_column(Text, nullable=True)
    extra_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)


class ParsedIPDR(Base):
    """Normalized IP Detail Records linked to source file & 1-indexed row (FR-5.2, FR-5.5)."""

    __tablename__ = "parsed_ipdr"
    __table_args__ = (
        Index("ix_parsed_ipdr_case_src_ip", "case_id", "src_ip"),
        Index("ix_parsed_ipdr_case_public_ip", "case_id", "public_ip"),
        Index("ix_parsed_ipdr_case_sub", "case_id", "subscriber_number"),
        Index("ix_parsed_ipdr_src_ip", "src_ip"),
        Index("ix_parsed_ipdr_public_ip", "public_ip"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=False), primary_key=True)
    case_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("cases.id", ondelete="CASCADE"), nullable=False
    )
    case_file_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("case_files.id", ondelete="CASCADE"), nullable=False
    )
    source_row: Mapped[int] = mapped_column(Integer, nullable=False)
    subscriber_number: Mapped[str | None] = mapped_column(String(32), nullable=True)
    src_ip: Mapped[str] = mapped_column(INET, nullable=False)
    src_port: Mapped[int | None] = mapped_column(Integer, nullable=True)
    dst_ip: Mapped[str | None] = mapped_column(INET, nullable=True)
    dst_port: Mapped[int | None] = mapped_column(Integer, nullable=True)
    session_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    session_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    raw_session_start: Mapped[str | None] = mapped_column(String(64), nullable=True)
    data_volume_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    public_ip: Mapped[str | None] = mapped_column(INET, nullable=True)
    nat_port: Mapped[int | None] = mapped_column(Integer, nullable=True)
    extra_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)


class ParsedCAF(Base):
    """Normalized Customer Application Form records with encrypted PII + blind indexes (FR-5.3, FR-5.5, NFR-SEC)."""

    __tablename__ = "parsed_caf"
    __table_args__ = (
        Index("ix_parsed_caf_case_phone", "case_id", "phone_number"),
        Index("ix_parsed_caf_phone", "phone_number"),
        Index("ix_parsed_caf_imei", "imei_at_activation"),
        Index("ix_parsed_caf_id_bidx", "id_number_bidx"),
        Index("ix_parsed_caf_name_norm", "subscriber_name_norm"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=False), primary_key=True)
    case_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("cases.id", ondelete="CASCADE"), nullable=False
    )
    case_file_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("case_files.id", ondelete="CASCADE"), nullable=False
    )
    source_row_or_page: Mapped[int] = mapped_column(Integer, nullable=False)
    phone_number: Mapped[str | None] = mapped_column(String(32), nullable=True)
    subscriber_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    subscriber_name_norm: Mapped[str | None] = mapped_column(String(200), nullable=True)
    father_spouse_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    dob: Mapped[object | None] = mapped_column(Date, nullable=True)
    raw_dob: Mapped[str | None] = mapped_column(String(48), nullable=True)
    address_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    id_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    id_number_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    id_number_bidx: Mapped[str | None] = mapped_column(String(64), nullable=True)
    id_number_masked: Mapped[str | None] = mapped_column(String(32), nullable=True)
    sim_iccid: Mapped[str | None] = mapped_column(String(32), nullable=True)
    imei_at_activation: Mapped[str | None] = mapped_column(String(32), nullable=True)
    activation_date: Mapped[object | None] = mapped_column(Date, nullable=True)
    raw_activation_date: Mapped[str | None] = mapped_column(String(48), nullable=True)
    operator: Mapped[str | None] = mapped_column(String(80), nullable=True)
    circle: Mapped[str | None] = mapped_column(String(80), nullable=True)
    extra_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)


class ParsedBankTxn(Base):
    """Normalized bank statement transactions with encrypted account number + blind index (FR-5.4, FR-5.5, NFR-SEC)."""

    __tablename__ = "parsed_bank_txns"
    __table_args__ = (
        Index("ix_parsed_bank_case_dt", "case_id", "txn_datetime"),
        Index("ix_parsed_bank_case_acct", "case_id", "account_no_bidx"),
        Index("ix_parsed_bank_acct_bidx", "account_no_bidx"),
        Index("ix_parsed_bank_upi_ref", "upi_ref_no"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=False), primary_key=True)
    case_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("cases.id", ondelete="CASCADE"), nullable=False
    )
    case_file_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("case_files.id", ondelete="CASCADE"), nullable=False
    )
    source_row_or_page: Mapped[int] = mapped_column(Integer, nullable=False)
    account_no_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    account_no_bidx: Mapped[str | None] = mapped_column(String(64), nullable=True)
    account_no_masked: Mapped[str | None] = mapped_column(String(32), nullable=True)
    bank_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    txn_datetime: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    txn_date: Mapped[object | None] = mapped_column(Date, nullable=True)
    raw_date: Mapped[str | None] = mapped_column(String(64), nullable=True)
    narration: Mapped[str | None] = mapped_column(Text, nullable=True)
    debit: Mapped[float | None] = mapped_column(Numeric(15, 2), nullable=True)
    credit: Mapped[float | None] = mapped_column(Numeric(15, 2), nullable=True)
    balance: Mapped[float | None] = mapped_column(Numeric(15, 2), nullable=True)
    mode: Mapped[str | None] = mapped_column(String(24), nullable=True)
    counterparty: Mapped[str | None] = mapped_column(String(200), nullable=True)
    upi_ref_no: Mapped[str | None] = mapped_column(String(100), nullable=True)
    extra_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)


# --- Phase 4: Deterministic Analysis Snapshots & Authorized Cross-Case Entity Links ---


class CaseAnalysisSnapshot(Base):
    """Persisted deterministic single-case analysis & indicator findings (FR-8.1–8.6, FR-9.1–9.3)."""

    __tablename__ = "case_analysis_snapshots"
    __table_args__ = (
        Index("ix_case_analysis_case_computed", "case_id", "computed_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    case_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("cases.id", ondelete="CASCADE"), nullable=False
    )
    computed_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    indicator_disclaimer: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="Findings are investigative indicators for IO verification only — not conclusions of guilt (FR-8.6).",
    )
    summary_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    computed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class CaseEntityLink(Base):
    """Cross-case shared entity link strictly scoped to owner_user_id's authorized cases (FR-2.4)."""

    __tablename__ = "cross_case_entity_links"
    __table_args__ = (
        CheckConstraint(
            "entity_type IN ('PHONE', 'IMEI', 'PUBLIC_IP', 'BANK_ACCOUNT_BIDX', 'ID_NUMBER_BIDX')",
            name="ck_cross_case_entity_type",
        ),
        CheckConstraint(
            "match_basis IN ('EXACT_IDENTIFIER', 'EXACT_BLIND_INDEX')",
            name="ck_cross_case_match_basis",
        ),
        Index("ix_cross_case_owner_case", "owner_user_id", "case_id"),
        Index("ix_cross_case_linked_case", "linked_case_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    owner_user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    case_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("cases.id", ondelete="CASCADE"), nullable=False
    )
    linked_case_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("cases.id", ondelete="CASCADE"), nullable=False
    )
    entity_type: Mapped[str] = mapped_column(String(32), nullable=False)
    match_basis: Mapped[str] = mapped_column(String(32), nullable=False)
    match_key_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    display_value_masked: Mapped[str] = mapped_column(String(120), nullable=False)
    case_occurrence_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    linked_case_occurrence_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    provenance_json: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    computed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


# --- Phase 5: Case-Isolated Bilingual Chat Memory & Summaries (FR-7, FR-11) ---


class ChatSession(Base):
    __tablename__ = "chat_sessions"
    __table_args__ = (
        CheckConstraint(
            "language_mode IN ('AUTO', 'en', 'ta', 'tanglish')",
            name="ck_chat_sessions_lang_mode",
        ),
        Index("ix_chat_sessions_case_owner", "case_id", "owner_user_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    case_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("cases.id", ondelete="CASCADE"), nullable=False
    )
    owner_user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(160), nullable=False, default="Investigation Chat")
    language_mode: Mapped[str] = mapped_column(String(16), nullable=False, default="AUTO")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    messages: Mapped[list["ChatMessage"]] = relationship(
        back_populates="session", cascade="all, delete-orphan"
    )


class ChatMessage(Base):
    __tablename__ = "chat_messages"
    __table_args__ = (
        CheckConstraint("role IN ('user', 'assistant')", name="ck_chat_messages_role"),
        CheckConstraint("language IN ('en', 'ta', 'tanglish')", name="ck_chat_messages_lang"),
        Index("ix_chat_messages_session_created", "session_id", "created_at"),
        Index("ix_chat_messages_case_created", "case_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("chat_sessions.id", ondelete="CASCADE"), nullable=False
    )
    case_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("cases.id", ondelete="CASCADE"), nullable=False
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    language: Mapped[str] = mapped_column(String(16), nullable=False, default="en")
    tool_trace_json: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    citations_json: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    flags_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    model_version: Mapped[str | None] = mapped_column(String(120), nullable=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )

    session: Mapped["ChatSession"] = relationship(back_populates="messages")


class CaseSummary(Base):
    """Rolling memory rollups and structured evidence summaries scoped to one case (FR-9.3, FR-11.2)."""

    __tablename__ = "case_summaries"
    __table_args__ = (
        CheckConstraint(
            "summary_type IN ('MEMORY_ROLLUP', 'EVIDENCE_SUMMARY')",
            name="ck_case_summaries_type",
        ),
        Index("ix_case_summaries_case_created", "case_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    case_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("cases.id", ondelete="CASCADE"), nullable=False
    )
    session_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("chat_sessions.id", ondelete="CASCADE"), nullable=True
    )
    summary_type: Mapped[str] = mapped_column(String(32), nullable=False, default="MEMORY_ROLLUP")
    covers_up_to_msg_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    summary_text: Mapped[str] = mapped_column(Text, nullable=False)
    model_version: Mapped[str | None] = mapped_column(String(120), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


# --- Phase 6: Template Document Generation, Versioning & Optional Local OCR (FR-4.3, FR-4.4, FR-6, FR-12) ---


class DocTemplate(Base):
    __tablename__ = "doc_templates"
    __table_args__ = (
        CheckConstraint(
            "doc_kind IN ('REPORT', 'LETTER', 'EMAIL_DRAFT')",
            name="ck_doc_templates_kind",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    template_key: Mapped[str] = mapped_column(String(80), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    name_ta: Mapped[str | None] = mapped_column(String(160), nullable=True)
    doc_kind: Mapped[str] = mapped_column(String(24), nullable=False, default="REPORT")
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    body_template: Mapped[str] = mapped_column(Text, nullable=False)
    placeholders_json: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    is_builtin: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    uploaded_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class GeneratedDocument(Base):
    """Versioned immutable document registry saved strictly inside output_folder_path (FR-4.3, FR-4.4, FR-12.6)."""

    __tablename__ = "generated_documents"
    __table_args__ = (
        CheckConstraint(
            "doc_kind IN ('REPORT', 'LETTER', 'EMAIL_DRAFT')",
            name="ck_gen_docs_kind",
        ),
        CheckConstraint(
            "file_format IN ('DOCX', 'PDF', 'TXT')",
            name="ck_gen_docs_format",
        ),
        UniqueConstraint(
            "case_id",
            "template_key",
            "file_format",
            "version",
            name="uq_gen_docs_case_tpl_fmt_ver",
        ),
        Index("ix_gen_docs_case_created", "case_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    case_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("cases.id", ondelete="CASCADE"), nullable=False
    )
    owner_user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    template_key: Mapped[str] = mapped_column(String(80), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    doc_kind: Mapped[str] = mapped_column(String(24), nullable=False)
    file_format: Mapped[str] = mapped_column(String(12), nullable=False)
    language: Mapped[str] = mapped_column(String(16), nullable=False, default="en")
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    output_path: Mapped[str] = mapped_column(Text, nullable=False)
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    file_size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    sha256_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    source_file_hashes_json: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    include_legal_refs: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    model_version: Mapped[str | None] = mapped_column(String(120), nullable=True)
    generated_by_username: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class OcrPage(Base):
    """Optional local OCR output stored separately from original evidence files (FR-6.2–6.4)."""

    __tablename__ = "ocr_pages"
    __table_args__ = (
        UniqueConstraint("case_file_id", "page_number", name="uq_ocr_pages_file_page"),
        Index("ix_ocr_pages_case", "case_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=False), primary_key=True)
    case_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("cases.id", ondelete="CASCADE"), nullable=False
    )
    case_file_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("case_files.id", ondelete="CASCADE"), nullable=False
    )
    page_number: Mapped[int] = mapped_column(Integer, nullable=False)
    label: Mapped[str] = mapped_column(String(64), nullable=False, default="processed extract (OCR)")
    extracted_text: Mapped[str] = mapped_column(Text, nullable=False)
    confidence_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    needs_review: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
