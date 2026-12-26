"""Deterministic streaming CDR parser with preamble skipping and psycopg v3 COPY bulk load (FR-5.1, FR-5.5, FR-5.6)."""

from __future__ import annotations

import json
import time
import uuid
from pathlib import Path
from typing import Any

from app.parsers.base import (
    COPY_BATCH_SIZE,
    FileParseResult,
    RejectionRecord,
    copy_batch_psycopg,
    flush_rejections,
    get_cell,
    iter_tabular_rows,
    locate_header_row,
    normalize_imei,
    normalize_phone,
    parse_datetime_deterministic,
    parse_duration_sec,
)

CDR_ALIASES: dict[str, set[str]] = {
    "calling_number": {
        "calling_number",
        "calling_no",
        "calling_party",
        "calling_party_number",
        "a_party",
        "a_party_number",
        "originating_number",
        "caller",
        "msisdn",
    },
    "called_number": {
        "called_number",
        "called_no",
        "called_party",
        "called_party_number",
        "b_party",
        "b_party_number",
        "terminating_number",
        "callee",
        "dialed_number",
    },
    "call_datetime": {
        "date_time",
        "datetime",
        "call_datetime",
        "call_date_time",
        "start_time",
        "timestamp",
        "date_and_time",
    },
    "call_date": {"date", "call_date"},
    "call_time": {"time", "call_time"},
    "duration_sec": {"duration", "duration_sec", "call_duration", "dur", "dur_sec", "duration_s"},
    "call_type": {"call_type", "type", "service_type", "event_type", "direction"},
    "forwarding_flag": {"call_forwarding", "forwarding", "forwarded", "cf", "diverted"},
    "imei": {"imei", "imei_no", "imei_number", "device_imei"},
    "imsi": {"imsi", "imsi_no", "imsi_number"},
    "cell_id": {"cell_id", "cellid", "first_cell_id", "cgi", "first_cgi", "tower_id"},
    "tower_location": {"tower_location", "location", "cell_location", "site_address", "tower_address", "address"},
}

CDR_COLUMNS = (
    "case_id",
    "case_file_id",
    "source_row",
    "calling_number",
    "called_number",
    "call_datetime",
    "raw_datetime",
    "duration_sec",
    "call_type",
    "is_call_forwarded",
    "imei",
    "imsi",
    "cell_id",
    "tower_location",
    "extra_json",
)


def _is_forwarded(call_type: str, fwd_flag: str) -> bool:
    combined = f"{call_type} {fwd_flag}".upper()
    return any(tok in combined for tok in ("CF", "FWD", "FORWARD", "DIVERT", "YES", "TRUE"))


def parse_cdr_file(
    raw_conn,
    path: Path,
    case_id: uuid.UUID,
    case_file_id: uuid.UUID,
    *,
    batch_size: int = COPY_BATCH_SIZE,
) -> FileParseResult:
    """Parse a CDR CSV/TSV/XLSX/XLS file strictly read-only and stream batches via COPY."""
    t0 = time.perf_counter()
    result = FileParseResult()
    case_id_s = str(case_id)
    file_id_s = str(case_file_id)

    row_iter = iter_tabular_rows(path)
    header_row_num, col_map, preamble_meta, _ = locate_header_row(
        row_iter, CDR_ALIASES, min_matches=2, max_scan=60
    )
    result.preamble_meta = preamble_meta
    if header_row_num > 1:
        result.warnings.append(f"Skipped {header_row_num - 1} metadata/preamble line(s) before header row {header_row_num}.")

    if "calling_number" not in col_map or "called_number" not in col_map:
        raise ValueError("CDR header row must contain calling and called number columns.")

    batch: list[tuple[Any, ...]] = []
    rejections: list[RejectionRecord] = []
    rejections_stored = 0
    invalid_dt_warned = False

    for row_num, cells in row_iter:
        if not any(cells):
            continue
        result.rows_read += 1

        raw_calling = get_cell(cells, col_map, "calling_number")
        raw_called = get_cell(cells, col_map, "called_number")
        calling = normalize_phone(raw_calling)
        called = normalize_phone(raw_called)

        if not calling or not called:
            result.rows_rejected += 1
            rejections.append(
                RejectionRecord(
                    source_row_or_page=row_num,
                    reason_code="MISSING_NUMBER",
                    reason_text="Missing calling or called number.",
                    raw_preview=",".join(cells[:10]),
                )
            )
            if len(rejections) >= 500:
                rejections_stored = flush_rejections(raw_conn, case_id_s, file_id_s, rejections, rejections_stored)
                rejections.clear()
            continue

        raw_dt = get_cell(cells, col_map, "call_datetime")
        if not raw_dt:
            d_part = get_cell(cells, col_map, "call_date")
            t_part = get_cell(cells, col_map, "call_time")
            raw_dt = f"{d_part} {t_part}".strip()
        parsed_dt = parse_datetime_deterministic(raw_dt) if raw_dt else None
        if raw_dt and parsed_dt is None and not invalid_dt_warned:
            invalid_dt_warned = True
            result.warnings.append("One or more CDR timestamps could not be parsed; raw strings preserved.")

        raw_dur = get_cell(cells, col_map, "duration_sec")
        dur_sec = parse_duration_sec(raw_dur)
        if dur_sec is None:
            result.rows_rejected += 1
            rejections.append(
                RejectionRecord(
                    source_row_or_page=row_num,
                    reason_code="INVALID_DURATION",
                    reason_text="Duration value is invalid or negative.",
                    raw_preview=",".join(cells[:10]),
                )
            )
            continue

        call_type = get_cell(cells, col_map, "call_type") or None
        fwd_flag = get_cell(cells, col_map, "forwarding_flag")
        is_fwd = _is_forwarded(call_type or "", fwd_flag)
        raw_imei = get_cell(cells, col_map, "imei")
        imei = normalize_imei(raw_imei)
        imsi = get_cell(cells, col_map, "imsi") or None
        cell_id = get_cell(cells, col_map, "cell_id") or None
        tower = get_cell(cells, col_map, "tower_location") or None

        extra: dict[str, Any] = {}
        if raw_imei and imei is None:
            extra["raw_imei_invalid"] = True

        batch.append(
            (
                case_id_s,
                file_id_s,
                row_num,
                calling,
                called,
                parsed_dt,
                raw_dt[:64] if raw_dt else None,
                dur_sec,
                call_type[:32] if call_type else None,
                is_fwd,
                imei,
                imsi[:32] if imsi else None,
                cell_id[:64] if cell_id else None,
                tower,
                json.dumps(extra),
            )
        )
        result.rows_parsed += 1

        if len(batch) >= batch_size:
            copy_batch_psycopg(raw_conn, "parsed_cdr", CDR_COLUMNS, batch)
            batch.clear()

    if batch:
        copy_batch_psycopg(raw_conn, "parsed_cdr", CDR_COLUMNS, batch)
    if rejections:
        flush_rejections(raw_conn, case_id_s, file_id_s, rejections, rejections_stored)

    result.duration_ms = int((time.perf_counter() - t0) * 1000)
    return result
