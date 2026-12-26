"""Pydantic request/response schemas for Phase 1 Auth, RBAC, Admin, and Audit endpoints."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


RoleLiteral = Literal["IO", "ADMIN"]


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=1, max_length=72)


class UnlockRequest(BaseModel):
    password: str = Field(min_length=1, max_length=72)


class UserSummary(BaseModel):
    id: uuid.UUID
    username: str
    full_name: str
    badge_no: str | None
    role: RoleLiteral
    is_active: bool
    inactivity_timeout_min: int
    last_login_at: datetime | None
    created_at: datetime

    model_config = {"from_attributes": True}


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserSummary
    is_locked: bool = False


class MeResponse(BaseModel):
    user: UserSummary
    is_locked: bool
    computer_name: str
    last_activity_at: datetime
    expires_at: datetime


class CreateUserRequest(BaseModel):
    username: str = Field(min_length=3, max_length=80, pattern=r"^[a-zA-Z0-9._-]+$")
    full_name: str = Field(min_length=1, max_length=160)
    badge_no: str | None = Field(default=None, max_length=64)
    role: RoleLiteral
    password: str = Field(min_length=8, max_length=72)
    inactivity_timeout_min: int = Field(default=30, ge=1, le=240)


class UpdateUserRequest(BaseModel):
    full_name: str | None = Field(default=None, min_length=1, max_length=160)
    badge_no: str | None = Field(default=None, max_length=64)
    is_active: bool | None = None
    inactivity_timeout_min: int | None = Field(default=None, ge=1, le=240)


class ResetPasswordRequest(BaseModel):
    new_password: str = Field(min_length=8, max_length=72)


class SettingsUpdateRequest(BaseModel):
    default_inactivity_timeout_min: int | None = Field(default=None, ge=1, le=240)
    ocr_min_confidence: int | None = Field(default=None, ge=0, le=100)
    call_bank_window_min: int | None = Field(default=None, ge=1, le=1440)
    night_start_hour: int | None = Field(default=None, ge=0, le=23)
    night_end_hour: int | None = Field(default=None, ge=0, le=23)


class AuditLogItem(BaseModel):
    id: int
    event_type: str
    user_id: uuid.UUID | None
    username: str | None
    role: str | None
    computer_name: str
    case_id: uuid.UUID | None
    source_file_ref: str | None
    model_version: str | None
    details_json: dict[str, Any]
    created_at: datetime

    model_config = {"from_attributes": True}


class AuditLogPage(BaseModel):
    total: int
    page: int
    page_size: int
    items: list[AuditLogItem]


class ModelReleaseItem(BaseModel):
    id: uuid.UUID
    name: str
    version: str
    base_model: str
    quantization: str
    license: str
    ollama_tag: str
    sha256_hash: str | None
    status: str
    is_active: bool
    installed_at: datetime | None
    notes: str | None
    created_at: datetime

    model_config = {"from_attributes": True}


# --- Phase 2: Case Management & Evidence Folder Inventory ---

CaseStatusLiteral = Literal["OPEN", "UNDER_ANALYSIS", "CLOSED"]
RecordTypeLiteral = Literal["CDR", "IPDR", "CAF", "BANK", "OTHER"]


class CreateCaseRequest(BaseModel):
    crime_number: str = Field(min_length=1, max_length=100)
    incident_date: date | None = None
    station: str = Field(min_length=1, max_length=160)
    district: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=4000)
    evidence_folder_path: str | None = Field(default=None, max_length=1024)


class UpdateCaseRequest(BaseModel):
    crime_number: str | None = Field(default=None, min_length=1, max_length=100)
    incident_date: date | None = None
    station: str | None = Field(default=None, min_length=1, max_length=160)
    district: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=4000)
    status: CaseStatusLiteral | None = None


class AssignFolderRequest(BaseModel):
    evidence_folder_path: str = Field(min_length=1, max_length=1024)


class CaseSummaryItem(BaseModel):
    id: uuid.UUID
    owner_user_id: uuid.UUID
    owner_username: str | None = None
    crime_number: str
    incident_date: date | None
    station: str
    district: str
    description: str | None
    evidence_folder_path: str | None
    output_folder_path: str
    status: CaseStatusLiteral
    file_count: int = 0
    ready_count: int = 0
    needs_ocr_count: int = 0
    mismatch_count: int = 0
    missing_count: int = 0
    last_activity_at: datetime
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class CaseFileItem(BaseModel):
    id: uuid.UUID
    case_id: uuid.UUID
    relative_path: str
    file_name: str
    file_ext: str | None
    mime_type: str | None
    file_size_bytes: int | None
    file_mtime_utc: datetime | None
    detected_file_kind: str
    detected_record_type: str
    confirmed_record_type: str | None
    effective_record_type: str
    sha256_hash: str | None
    previous_sha256_hash: str | None
    hashed_at: datetime | None
    status: str
    skip_reason: str | None
    is_missing: bool
    rows_read: int
    rows_parsed: int
    rows_rejected: int
    warnings_json: list[Any]
    last_scanned_at: datetime | None
    created_at: datetime

    model_config = {"from_attributes": True}


class OverrideRecordTypeRequest(BaseModel):
    record_type: RecordTypeLiteral


class ScanSummaryResponse(BaseModel):
    case_id: uuid.UUID
    mode: Literal["SCAN", "VERIFY"]
    scanned_at: datetime
    files_total: int
    files_new: int
    files_unchanged: int
    files_ready: int
    files_needs_ocr: int
    files_unsupported: int
    files_failed: int
    files_skipped_symlink: int
    hash_mismatches: int
    missing_files: int
    warnings: list[str]
    files: list[CaseFileItem]


# --- Phase 3: Deterministic Parsing, Import Summary & Record Queries ---


class TriggerParseRequest(BaseModel):
    file_ids: list[uuid.UUID] | None = None


class IngestionJobItemOut(BaseModel):
    id: uuid.UUID
    case_file_id: uuid.UUID
    file_name: str | None = None
    relative_path: str | None = None
    record_type: str
    status: str
    rows_read: int
    rows_parsed: int
    rows_rejected: int
    duration_ms: int
    warnings_json: list[Any]
    error_message: str | None

    model_config = {"from_attributes": True}


class IngestionJobOut(BaseModel):
    id: uuid.UUID
    case_id: uuid.UUID
    job_type: str
    status: str
    files_total: int
    files_completed: int
    files_failed: int
    rows_read: int
    rows_parsed: int
    rows_rejected: int
    warnings_count: int
    duration_ms: int
    started_at: datetime | None
    completed_at: datetime | None
    items: list[IngestionJobItemOut] = []

    model_config = {"from_attributes": True}


class ImportSummaryResponse(BaseModel):
    case_id: uuid.UUID
    total_files: int
    parsed_files: int
    needs_ocr_files: int
    failed_files: int
    total_rows_read: int
    total_rows_parsed: int
    total_rows_rejected: int
    total_warnings: int
    counts_by_record_type: dict[str, int]
    latest_job: IngestionJobOut | None = None
    files: list[CaseFileItem]


class RejectionItemOut(BaseModel):
    id: int
    case_file_id: uuid.UUID
    file_name: str | None = None
    source_row_or_page: int
    reason_code: str
    reason_text: str
    created_at: datetime


class PaginatedRecordsResponse(BaseModel):
    record_type: RecordTypeLiteral
    total: int
    page: int
    page_size: int
    items: list[dict[str, Any]]


# --- Phase 4: Analysis, Correlation & Cross-Case Entity Links ---


class RunAnalysisRequest(BaseModel):
    night_start_hour: int = Field(default=22, ge=0, le=23)
    night_end_hour: int = Field(default=5, ge=0, le=23)
    call_bank_window_min: int = Field(default=30, ge=1, le=1440)
    rapid_passthrough_window_min: int = Field(default=180, ge=5, le=1440)
    round_amount_min: float = Field(default=5000.0, ge=100.0)


class CrossCaseLinkItem(BaseModel):
    id: uuid.UUID
    case_id: uuid.UUID
    linked_case_id: uuid.UUID
    linked_crime_number: str | None = None
    linked_station: str | None = None
    entity_type: str
    match_basis: str
    display_value_masked: str
    case_occurrence_count: int
    linked_case_occurrence_count: int
    provenance_json: list[dict[str, Any]]
    computed_at: datetime

    model_config = {"from_attributes": True}


class AnalysisSnapshotResponse(BaseModel):
    id: uuid.UUID
    case_id: uuid.UUID
    indicator_disclaimer: str
    computed_at: datetime
    summary: dict[str, Any]
    cross_case_links: list[CrossCaseLinkItem] = []


# --- Phase 5: Local LLM Bilingual Chat & On-Demand Legal Guidance ---

LanguageModeLiteral = Literal["AUTO", "en", "ta", "tanglish"]
DetectedLanguageLiteral = Literal["en", "ta", "tanglish"]


class LLMStatusResponse(BaseModel):
    base_url: str
    configured_model: str
    reachable: bool
    installed_models: list[str]
    active_model_installed: bool
    mode: str


class CreateChatSessionRequest(BaseModel):
    title: str = Field(default="Investigation Chat", min_length=1, max_length=160)
    language_mode: LanguageModeLiteral = "AUTO"


class ChatSessionItem(BaseModel):
    id: uuid.UUID
    case_id: uuid.UUID
    title: str
    language_mode: LanguageModeLiteral
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class SendChatMessageRequest(BaseModel):
    content: str = Field(min_length=1, max_length=4000)
    language_mode: LanguageModeLiteral | None = None


class ChatMessageItem(BaseModel):
    id: uuid.UUID
    session_id: uuid.UUID
    case_id: uuid.UUID
    role: Literal["user", "assistant"]
    content: str
    language: DetectedLanguageLiteral
    tool_trace_json: list[dict[str, Any]]
    citations_json: list[dict[str, Any]]
    flags_json: dict[str, Any]
    model_version: str | None
    created_at: datetime

    model_config = {"from_attributes": True}


class SendChatMessageResponse(BaseModel):
    user_message: ChatMessageItem
    assistant_message: ChatMessageItem


class LegalGuidanceRequest(BaseModel):
    topic: str | None = Field(default=None, max_length=500)
    language: DetectedLanguageLiteral = "en"


class LegalProvisionItem(BaseModel):
    act: str
    section: str
    legacy_equivalent: str | None = None
    title: str
    description: str
    description_ta: str
    case_basis: str
    citations: list[dict[str, Any]] = []
    verification_note: str


class LegalGuidanceResponse(BaseModel):
    case_id: uuid.UUID
    advisory_banner: str
    language: DetectedLanguageLiteral
    provisions: list[LegalProvisionItem]


# --- Phase 6: Document Generation, Versioning, Admin Anonymisation & OCR ---

DocKindLiteral = Literal["REPORT", "LETTER", "EMAIL_DRAFT"]
DocFormatLiteral = Literal["DOCX", "PDF", "TXT"]


class DocTemplateItem(BaseModel):
    template_key: str
    name: str
    name_ta: str | None = None
    doc_kind: DocKindLiteral
    description: str | None = None
    placeholders_json: list[str] = []
    is_builtin: bool = True


class GenerateDocumentRequest(BaseModel):
    template_key: str = Field(min_length=1, max_length=80)
    file_format: DocFormatLiteral = "DOCX"
    language: DetectedLanguageLiteral = "en"
    include_legal_refs: bool = False
    extra_fields: dict[str, str] = Field(default_factory=dict)


class GeneratedDocumentItem(BaseModel):
    id: uuid.UUID
    case_id: uuid.UUID
    template_key: str
    title: str
    doc_kind: DocKindLiteral
    file_format: DocFormatLiteral
    language: str
    version: int
    file_name: str
    file_size_bytes: int
    sha256_hash: str
    include_legal_refs: bool
    model_version: str | None
    generated_by_username: str
    created_at: datetime

    model_config = {"from_attributes": True}


class AnonymizedExportRequest(BaseModel):
    include_chat_stats: bool = True
    include_record_aggregates: bool = True


class OcrStatusResponse(BaseModel):
    available: bool
    engine: str
    binary_path: str | None = None
    tamil_pack_available: bool = False
    install_hint: str | None = None
