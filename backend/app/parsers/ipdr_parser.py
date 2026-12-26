"""Deterministic streaming IPDR parser with IP validation and psycopg v3 COPY (FR-5.2, FR-5.5, FR-5.6)."""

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
    normalize_phone,
    parse_datetime_deterministic,
    parse_ip,
    parse_port,
)

IPDR_ALIASES: dict[str, set[str]] = {
    "subscriber_number": {"subscriber_number", "msisdn", "phone", "mobile_no", "user_id", "subscriber_id"},
    "src_ip": {"src_ip", "source_ip", "private_ip", "ip_address", "client_ip"},
    "src_port": {"src_port", "source_port", "private_port", "client_port"},
    "dst_ip": {"dst_ip", "dest_ip", "destination_ip", "remote_ip", "server_ip"},
    "dst_port": {"dst_port", "dest_port", "destination_port", "remote_port", "server_port"},
    "session_start": {"session_start", "start_time", "start_datetime", "session_start_time", "login_time"},
    "session_end": {"session_end", "end_time", "end_datetime", "session_end_time", "logout_time"},
    "data_volume_bytes": {"data_volume", "data_volume_bytes", "volume_bytes", "total_bytes", "bytes", "volume"},
    "public_ip": {"public_ip", "nat_ip", "translated_ip", "external_ip", "public_nat_ip"},
    "nat_port": {"nat_port", "public_port", "translated_port"},
}

IPDR_COLUMNS = (
    "case_id",
    "case_file_id",
    "source_row",
    "subscriber_number",
    "src_ip",
    "src_port",
    "dst_ip",
    "dst_port",
    "session_start",
    "session_end",
    "raw_session_start",
    "data_volume_bytes",
    "public_ip",
    "nat_port",
    "extra_json",
)


def _parse_int_bytes(raw: str) -> int | None:
    text = (raw or "").strip().replace(",", "")
    if not text:
        return None
    try:
        val = int(float(text))
        return val if val >= 0 else None
    except ValueError:
        return None


def parse_ipdr_file(
    raw_conn,
    path: Path,
    case_id: uuid.UUID,
    case_file_id: uuid.UUID,
    *,
    batch_size: int = COPY_BATCH_SIZE,
) -> FileParseResult:
    """Parse an IPDR CSV/TSV/XLSX/XLS file strictly read-only and bulk-load via COPY."""
    t0 = time.perf_counter()
    result = FileParseResult()
    case_id_s = str(case_id)
    file_id_s = str(case_file_id)

    row_iter = iter_tabular_rows(path)
    header_row_num, col_map, preamble_meta, _ = locate_header_row(
        row_iter, IPDR_ALIASES, min_matches=2, max_scan=60
    )
    result.preamble_meta = preamble_meta
    if header_row_num > 1:
        result.warnings.append(f"Skipped {header_row_num - 1} metadata/preamble line(s) before header row {header_row_num}.")

    if "src_ip" not in col_map and "public_ip" not in col_map:
        raise ValueError("IPDR header row must contain a source or public IP column.")

    batch: list[tuple[Any, ...]] = []
    rejections: list[RejectionRecord] = []
    rejections_stored = 0

    for row_num, cells in row_iter:
        if not any(cells):
            continue
        result.rows_read += 1

        raw_src_ip = get_cell(cells, col_map, "src_ip")
        raw_pub_ip = get_cell(cells, col_map, "public_ip")
        if raw_src_ip:
            src_ip = parse_ip(raw_src_ip)
        else:
            src_ip = parse_ip(raw_pub_ip)
        if not src_ip:
            result.rows_rejected += 1
            rejections.append(
                RejectionRecord(
                    source_row_or_page=row_num,
                    reason_code="INVALID_IP",
                    reason_text="Missing or invalid source/public IP address.",
                    raw_preview=",".join(cells[:10]),
                )
            )
            if len(rejections) >= 500:
                rejections_stored = flush_rejections(raw_conn, case_id_s, file_id_s, rejections, rejections_stored)
                rejections.clear()
            continue

        dst_ip = parse_ip(get_cell(cells, col_map, "dst_ip"))
        pub_ip = parse_ip(raw_pub_ip)
        sub_num = normalize_phone(get_cell(cells, col_map, "subscriber_number")) or None
        raw_start = get_cell(cells, col_map, "session_start")
        raw_end = get_cell(cells, col_map, "session_end")

        batch.append(
            (
                case_id_s,
                file_id_s,
                row_num,
                sub_num,
                src_ip,
                parse_port(get_cell(cells, col_map, "src_port")),
                dst_ip,
                parse_port(get_cell(cells, col_map, "dst_port")),
                parse_datetime_deterministic(raw_start) if raw_start else None,
                parse_datetime_deterministic(raw_end) if raw_end else None,
                raw_start[:64] if raw_start else None,
                _parse_int_bytes(get_cell(cells, col_map, "data_volume_bytes")),
                pub_ip,
                parse_port(get_cell(cells, col_map, "nat_port")),
                json.dumps({}),
            )
        )
        result.rows_parsed += 1

        if len(batch) >= batch_size:
            copy_batch_psycopg(raw_conn, "parsed_ipdr", IPDR_COLUMNS, batch)
            batch.clear()

    if batch:
        copy_batch_psycopg(raw_conn, "parsed_ipdr", IPDR_COLUMNS, batch)
    if rejections:
        flush_rejections(raw_conn, case_id_s, file_id_s, rejections, rejections_stored)

    result.duration_ms = int((time.perf_counter() - t0) * 1000)
    return result
