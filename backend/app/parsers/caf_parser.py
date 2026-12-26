"""Deterministic CAF subscriber parser supporting CSV, XLSX/XLS, and native text-layer PDF (FR-5.3, FR-5.5, NFR-SEC)."""

from __future__ import annotations

import json
import re
import time
import uuid
from pathlib import Path
from typing import Any

from app.core.crypto import compute_blind_index, encrypt_value
from app.parsers.base import (
    COPY_BATCH_SIZE,
    FileParseResult,
    RejectionRecord,
    copy_batch_psycopg,
    flush_rejections,
    get_cell,
    iter_tabular_rows,
    locate_header_row,
    mask_identifier,
    normalize_imei,
    normalize_phone,
    parse_date_deterministic,
)

CAF_ALIASES: dict[str, set[str]] = {
    "phone_number": {"phone_number", "mobile_number", "mobile_no", "msisdn", "number", "phone", "connection_no"},
    "subscriber_name": {"subscriber_name", "name", "customer_name", "full_name", "applicant_name"},
    "father_spouse_name": {"father_spouse_name", "father_name", "spouse_name", "father_husband_name", "guardian_name", "s_o_d_o_w_o"},
    "dob": {"dob", "date_of_birth", "birth_date"},
    "address": {"address", "permanent_address", "residential_address", "correspondence_address", "full_address"},
    "id_type": {"id_type", "poi_type", "proof_type", "identity_type", "document_type"},
    "id_number": {"id_number", "id_no", "poi_number", "document_number", "aadhaar", "aadhaar_no", "pan"},
    "sim_iccid": {"sim_iccid", "iccid", "sim_number", "sim_no"},
    "imei_at_activation": {"imei_at_activation", "activation_imei", "imei", "device_imei"},
    "activation_date": {"activation_date", "date_of_activation", "doa", "activated_on"},
    "operator": {"operator", "tsp", "service_provider", "telecom_operator"},
    "circle": {"circle", "lsa", "telecom_circle", "service_area"},
}

CAF_COLUMNS = (
    "case_id",
    "case_file_id",
    "source_row_or_page",
    "phone_number",
    "subscriber_name",
    "subscriber_name_norm",
    "father_spouse_name",
    "dob",
    "raw_dob",
    "address_enc",
    "id_type",
    "id_number_enc",
    "id_number_bidx",
    "id_number_masked",
    "sim_iccid",
    "imei_at_activation",
    "activation_date",
    "raw_activation_date",
    "operator",
    "circle",
    "extra_json",
)

_PDF_KV_PATTERNS: dict[str, re.Pattern[str]] = {
    "phone_number": re.compile(r"(?:Mobile\s*(?:No|Number)|MSISDN|Phone(?:\s*No)?)\s*[:\-]\s*([^\n\r]{6,20})", re.I),
    "subscriber_name": re.compile(r"(?:Subscriber\s*Name|Customer\s*Name|Applicant\s*Name|Name)\s*[:\-]\s*([^\n\r]{2,120})", re.I),
    "father_spouse_name": re.compile(r"(?:Father(?:/Spouse|/Husband)?\s*Name|S/O|D/O|W/O)\s*[:\-]?\s*([^\n\r]{2,120})", re.I),
    "dob": re.compile(r"(?:DOB|Date\s*of\s*Birth)\s*[:\-]\s*([0-9A-Za-z/\-\s]{6,20})", re.I),
    "address": re.compile(r"(?:Address|Permanent\s*Address)\s*[:\-]\s*([^\n\r]{4,240})", re.I),
    "id_type": re.compile(r"(?:ID\s*Type|POI\s*Type|Proof\s*of\s*Identity)\s*[:\-]\s*([^\n\r]{2,50})", re.I),
    "id_number": re.compile(r"(?:ID\s*(?:No|Number)|POI\s*(?:No|Number)|Aadhaar(?:\s*No)?)\s*[:\-]\s*([^\n\r]{4,40})", re.I),
    "sim_iccid": re.compile(r"(?:ICCID|SIM\s*(?:No|Number))\s*[:\-]\s*([0-9A-Za-z]{10,24})", re.I),
    "imei_at_activation": re.compile(r"(?:IMEI(?:\s*at\s*Activation)?)\s*[:\-]\s*([0-9]{14,16})", re.I),
    "activation_date": re.compile(r"(?:Activation\s*Date|Date\s*of\s*Activation)\s*[:\-]\s*([0-9A-Za-z/\-\s]{6,24})", re.I),
    "operator": re.compile(r"(?:Operator|Service\s*Provider|TSP)\s*[:\-]\s*([^\n\r]{2,60})", re.I),
    "circle": re.compile(r"(?:Circle|LSA)\s*[:\-]\s*([^\n\r]{2,60})", re.I),
}


def _norm_name(name: str) -> str | None:
    cleaned = re.sub(r"\s+", " ", (name or "").strip().lower())
    return cleaned or None


def _build_row(
    case_id_s: str,
    file_id_s: str,
    source_loc: int,
    fields: dict[str, str],
) -> tuple[Any, ...]:
    phone = normalize_phone(fields.get("phone_number", "")) or None
    sub_name = (fields.get("subscriber_name") or "").strip() or None
    father = (fields.get("father_spouse_name") or "").strip() or None
    raw_dob = (fields.get("dob") or "").strip()
    raw_act = (fields.get("activation_date") or "").strip()
    raw_addr = (fields.get("address") or "").strip()
    id_type = (fields.get("id_type") or "").strip() or None
    raw_id_num = (fields.get("id_number") or "").strip()
    sim_iccid = (fields.get("sim_iccid") or "").strip() or None
    imei = normalize_imei(fields.get("imei_at_activation", ""))
    operator = (fields.get("operator") or "").strip() or None
    circle = (fields.get("circle") or "").strip() or None

    return (
        case_id_s,
        file_id_s,
        source_loc,
        phone,
        sub_name[:200] if sub_name else None,
        _norm_name(sub_name or ""),
        father[:200] if father else None,
        parse_date_deterministic(raw_dob) if raw_dob else None,
        raw_dob[:48] if raw_dob else None,
        encrypt_value(raw_addr) if raw_addr else None,
        id_type[:64] if id_type else None,
        encrypt_value(raw_id_num) if raw_id_num else None,
        compute_blind_index(raw_id_num) if raw_id_num else None,
        mask_identifier(raw_id_num, 4) if raw_id_num else None,
        sim_iccid[:32] if sim_iccid else None,
        imei,
        parse_date_deterministic(raw_act) if raw_act else None,
        raw_act[:48] if raw_act else None,
        operator[:80] if operator else None,
        circle[:80] if circle else None,
        json.dumps({}),
    )


def _parse_caf_pdf(raw_conn, path: Path, case_id_s: str, file_id_s: str, result: FileParseResult) -> None:
    import fitz

    doc = fitz.open(str(path))
    rows: list[tuple[Any, ...]] = []
    rejections: list[RejectionRecord] = []
    try:
        total_text = 0
        for page_idx in range(len(doc)):
            page_num = page_idx + 1
            text = (doc[page_idx].get_text("text") or "").strip()
            total_text += len(text)
            if not text:
                continue
            result.rows_read += 1
            extracted: dict[str, str] = {}
            for key, pattern in _PDF_KV_PATTERNS.items():
                m = pattern.search(text)
                if m:
                    extracted[key] = m.group(1).strip()
            if not extracted.get("subscriber_name") and not extracted.get("phone_number") and not extracted.get("sim_iccid"):
                result.rows_rejected += 1
                rejections.append(
                    RejectionRecord(
                        source_row_or_page=page_num,
                        reason_code="NO_CAF_FIELDS",
                        reason_text="No recognizable CAF subscriber fields extracted from PDF page.",
                        raw_preview=text[:200],
                    )
                )
                continue
            rows.append(_build_row(case_id_s, file_id_s, page_num, extracted))
            result.rows_parsed += 1

        if total_text < 20:
            result.needs_ocr = True
            result.warnings.append("PDF lacks an extractable text layer; flagged as NEEDS_OCR.")
            return
    finally:
        doc.close()

    if rows:
        copy_batch_psycopg(raw_conn, "parsed_caf", CAF_COLUMNS, rows)
    if rejections:
        flush_rejections(raw_conn, case_id_s, file_id_s, rejections, 0)


def parse_caf_file(
    raw_conn,
    path: Path,
    case_id: uuid.UUID,
    case_file_id: uuid.UUID,
    *,
    batch_size: int = COPY_BATCH_SIZE,
) -> FileParseResult:
    """Parse CAF CSV/TSV/XLSX/XLS or native PDF strictly read-only with PII encryption."""
    t0 = time.perf_counter()
    result = FileParseResult()
    case_id_s = str(case_id)
    file_id_s = str(case_file_id)

    if path.suffix.lower() == ".pdf":
        _parse_caf_pdf(raw_conn, path, case_id_s, file_id_s, result)
        result.duration_ms = int((time.perf_counter() - t0) * 1000)
        return result

    row_iter = iter_tabular_rows(path)
    header_row_num, col_map, preamble_meta, _ = locate_header_row(
        row_iter, CAF_ALIASES, min_matches=2, max_scan=60
    )
    result.preamble_meta = preamble_meta
    if header_row_num > 1:
        result.warnings.append(f"Skipped {header_row_num - 1} metadata/preamble line(s) before header row {header_row_num}.")

    batch: list[tuple[Any, ...]] = []
    rejections: list[RejectionRecord] = []
    rejections_stored = 0

    for row_num, cells in row_iter:
        if not any(cells):
            continue
        result.rows_read += 1

        fields = {key: get_cell(cells, col_map, key) for key in CAF_ALIASES}
        if not fields.get("operator") and preamble_meta.get("operator"):
            fields["operator"] = preamble_meta["operator"]
        if not fields.get("circle") and preamble_meta.get("circle"):
            fields["circle"] = preamble_meta["circle"]

        if not fields.get("subscriber_name") and not fields.get("phone_number") and not fields.get("sim_iccid"):
            result.rows_rejected += 1
            rejections.append(
                RejectionRecord(
                    source_row_or_page=row_num,
                    reason_code="MISSING_SUBSCRIBER_KEY",
                    reason_text="Row lacks subscriber name, phone number, and SIM/ICCID.",
                    raw_preview=",".join(cells[:10]),
                )
            )
            continue

        batch.append(_build_row(case_id_s, file_id_s, row_num, fields))
        result.rows_parsed += 1
        if len(batch) >= batch_size:
            copy_batch_psycopg(raw_conn, "parsed_caf", CAF_COLUMNS, batch)
            batch.clear()

    if batch:
        copy_batch_psycopg(raw_conn, "parsed_caf", CAF_COLUMNS, batch)
    if rejections:
        flush_rejections(raw_conn, case_id_s, file_id_s, rejections, rejections_stored)

    result.duration_ms = int((time.perf_counter() - t0) * 1000)
    return result
