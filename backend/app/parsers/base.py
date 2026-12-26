"""Shared deterministic parsing utilities: streaming tabular readers, preamble header detection,
date/time & currency normalization, masking, and psycopg v3 COPY helpers (FR-5.1–5.6, NFR-PERF)."""

from __future__ import annotations

import csv
import io
import ipaddress
import re
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Iterator, Sequence

from app.core.crypto import encrypt_value

IST = timezone(timedelta(hours=5, minutes=30))
COPY_BATCH_SIZE = 5000
MAX_REJECTIONS_STORED_PER_FILE = 2000


@dataclass
class RejectionRecord:
    source_row_or_page: int
    reason_code: str
    reason_text: str
    raw_preview: str | None = None


@dataclass
class FileParseResult:
    rows_read: int = 0
    rows_parsed: int = 0
    rows_rejected: int = 0
    warnings: list[str] = field(default_factory=list)
    needs_ocr: bool = False
    duration_ms: int = 0
    preamble_meta: dict[str, str] = field(default_factory=dict)


def normalize_header(raw: Any) -> str:
    """Lowercase alphanumeric/underscore header normalization for alias matching."""
    text = str(raw or "").strip().lower()
    text = re.sub(r"[^a-z0-9]+", "_", text)
    return text.strip("_")


def _detect_csv_encoding(path: Path) -> str:
    with open(path, "rb") as fh:
        sample = fh.read(64 * 1024)
    for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            sample.decode(enc)
            return enc
        except UnicodeDecodeError:
            continue
    return "latin-1"


def _detect_csv_delimiter(path: Path, encoding: str) -> str:
    if path.suffix.lower() == ".tsv":
        return "\t"
    with open(path, "r", encoding=encoding, errors="replace", newline="") as fh:
        lines = [fh.readline() for _ in range(15)]
    sample = "".join(lines)
    if not sample.strip():
        return ","
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",\t;|")
        return dialect.delimiter
    except csv.Error:
        counts = {d: sample.count(d) for d in (",", "\t", ";", "|")}
        return max(counts, key=counts.get) if any(counts.values()) else ","


def iter_tabular_rows(path: Path) -> Iterator[tuple[int, list[str]]]:
    """Stream (1-indexed source row, cell strings) strictly read-only across CSV/TSV/XLSX/XLS."""
    ext = path.suffix.lower()
    if ext in {".csv", ".tsv"}:
        enc = _detect_csv_encoding(path)
        delim = _detect_csv_delimiter(path, enc)
        with open(path, "r", encoding=enc, errors="replace", newline="") as fh:
            reader = csv.reader(fh, delimiter=delim)
            for row_num, row in enumerate(reader, start=1):
                yield row_num, [cell.strip() for cell in row]
        return

    if ext in {".xlsx", ".xlsm"}:
        import openpyxl

        wb = openpyxl.load_workbook(filename=str(path), read_only=True, data_only=True)
        try:
            ws = wb.active
            for row_num, row in enumerate(ws.iter_rows(values_only=True), start=1):
                vals = ["" if v is None else _cell_to_str(v) for v in row]
                yield row_num, vals
        finally:
            wb.close()
        return

    if ext == ".xls":
        import xlrd

        wb = xlrd.open_workbook(filename=str(path), on_demand=True)
        try:
            sheet = wb.sheet_by_index(0)
            for r in range(sheet.nrows):
                vals = []
                for c in range(sheet.ncols):
                    cell = sheet.cell(r, c)
                    if cell.ctype == xlrd.XL_CELL_DATE:
                        dt_tuple = xlrd.xldate_as_tuple(cell.value, wb.datemode)
                        if dt_tuple[3] == 0 and dt_tuple[4] == 0 and dt_tuple[5] == 0:
                            vals.append(f"{dt_tuple[0]:04d}-{dt_tuple[1]:02d}-{dt_tuple[2]:02d}")
                        else:
                            vals.append(
                                f"{dt_tuple[0]:04d}-{dt_tuple[1]:02d}-{dt_tuple[2]:02d} "
                                f"{dt_tuple[3]:02d}:{dt_tuple[4]:02d}:{dt_tuple[5]:02d}"
                            )
                    elif cell.ctype == xlrd.XL_CELL_EMPTY:
                        vals.append("")
                    else:
                        vals.append(str(cell.value).strip())
                yield r + 1, vals
        finally:
            wb.release_resources()
        return

    raise ValueError(f"Unsupported tabular extension: '{ext}'")


def _cell_to_str(val: Any) -> str:
    if isinstance(val, datetime):
        return val.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(val, date):
        return val.isoformat()
    if isinstance(val, time):
        return val.strftime("%H:%M:%S")
    if isinstance(val, float) and val.is_integer():
        return str(int(val))
    return str(val).strip()


def extract_preamble_kv(preamble_lines: Sequence[tuple[int, list[str]]]) -> dict[str, str]:
    """Extract operator/bank/account metadata lines appearing above the header row."""
    meta: dict[str, str] = {}
    kv_re = re.compile(r"^([A-Za-z][A-Za-z0-9 /\-_.]{1,40})\s*[:=]\s*(.+)$")
    for _rnum, cells in preamble_lines:
        non_empty = [c for c in cells if c]
        if not non_empty:
            continue
        if len(non_empty) == 2 and ":" not in non_empty[0]:
            key = normalize_header(non_empty[0])
            if key and len(key) <= 40:
                meta[key] = non_empty[1]
            continue
        for cell in non_empty:
            m = kv_re.match(cell)
            if m:
                key = normalize_header(m.group(1))
                if key:
                    meta[key] = m.group(2).strip()
    return meta


def locate_header_row(
    row_iter: Iterator[tuple[int, list[str]]],
    alias_map: dict[str, set[str]],
    *,
    min_matches: int = 2,
    max_scan: int = 60,
) -> tuple[int, dict[str, int], dict[str, str], list[tuple[int, list[str]]]]:
    """Scan up to max_scan rows to skip metadata preambles and find the true header row.

    Returns (header_row_num, field_to_col_idx, preamble_meta, buffered_remaining_rows).
    """
    alias_lookup: dict[str, str] = {}
    for canonical, aliases in alias_map.items():
        alias_lookup[canonical] = canonical
        for a in aliases:
            alias_lookup[normalize_header(a)] = canonical

    preamble: list[tuple[int, list[str]]] = []
    for row_num, cells in row_iter:
        if len(preamble) >= max_scan:
            preamble.append((row_num, cells))
            break
        col_map: dict[str, int] = {}
        for idx, raw_header in enumerate(cells):
            norm = normalize_header(raw_header)
            if not norm:
                continue
            canon = alias_lookup.get(norm)
            if canon and canon not in col_map:
                col_map[canon] = idx
        if len(col_map) >= min_matches:
            return row_num, col_map, extract_preamble_kv(preamble), []
        preamble.append((row_num, cells))

    raise ValueError("Could not locate a valid header row matching expected schema columns.")


def get_cell(cells: Sequence[str], col_map: dict[str, int], field_name: str) -> str:
    idx = col_map.get(field_name)
    if idx is None or idx >= len(cells):
        return ""
    return cells[idx].strip()


def normalize_phone(raw: str) -> str:
    """Normalize Indian phone numbers to 10 digits when applicable; preserve alphanumeric sender IDs."""
    text = (raw or "").strip()
    if not text:
        return ""
    # Preserve alphanumeric SMS headers (e.g., VM-HDFCBK, AD-AIRTEL)
    if re.search(r"[A-Za-z]", text):
        return text.upper()[:32]
    digits = re.sub(r"\D+", "", text)
    if not digits:
        return ""
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    return digits[:32]


def normalize_imei(raw: str) -> str | None:
    digits = re.sub(r"\D+", "", raw or "")
    if not digits:
        return None
    if 14 <= len(digits) <= 16:
        return digits
    return None


def mask_identifier(raw: str | None, keep_tail: int = 4) -> str | None:
    if not raw:
        return None
    clean = raw.strip()
    if not clean:
        return None
    if len(clean) <= keep_tail:
        return "X" * len(clean)
    return "X" * (len(clean) - keep_tail) + clean[-keep_tail:]


_DATETIME_FORMATS = (
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%dT%H:%M:%S.%f",
    "%d-%m-%Y %H:%M:%S",
    "%d-%m-%Y %H:%M",
    "%d/%m/%Y %H:%M:%S",
    "%d/%m/%Y %H:%M",
    "%d-%b-%Y %H:%M:%S",
    "%d-%b-%Y %H:%M",
    "%d %b %Y %H:%M:%S",
    "%d %b %Y %H:%M",
    "%d-%m-%y %H:%M:%S",
    "%d/%m/%y %H:%M:%S",
    "%Y/%m/%d %H:%M:%S",
    "%d-%m-%Y",
    "%d/%m/%Y",
    "%Y-%m-%d",
    "%d-%b-%Y",
    "%d %b %Y",
    "%d-%m-%y",
    "%d/%m/%y",
)


def parse_datetime_deterministic(raw: str, *, assume_tz: timezone = IST) -> datetime | None:
    """Parse common Indian telecom/banking timestamps into UTC timezone-aware datetime."""
    text = (raw or "").strip()
    if not text:
        return None
    # ISO with explicit offset / Z
    try:
        iso_candidate = text[:-1] + "+00:00" if text.endswith("Z") else text
        dt = datetime.fromisoformat(iso_candidate)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=assume_tz)
        return dt.astimezone(timezone.utc)
    except ValueError:
        pass

    cleaned = re.sub(r"\s+", " ", text)
    # Strip trailing IST marker
    cleaned = re.sub(r"\s+IST$", "", cleaned, flags=re.I)
    for fmt in _DATETIME_FORMATS:
        try:
            dt = datetime.strptime(cleaned, fmt)
            return dt.replace(tzinfo=assume_tz).astimezone(timezone.utc)
        except ValueError:
            continue
    return None


def parse_date_deterministic(raw: str) -> date | None:
    dt = parse_datetime_deterministic(raw)
    if dt is None:
        return None
    return dt.astimezone(IST).date()


def parse_duration_sec(raw: str) -> int | None:
    text = (raw or "").strip()
    if not text:
        return 0
    if ":" in text:
        parts = text.split(":")
        try:
            if len(parts) == 3:
                return int(parts[0]) * 3600 + int(parts[1]) * 60 + int(float(parts[2]))
            if len(parts) == 2:
                return int(parts[0]) * 60 + int(float(parts[1]))
        except ValueError:
            return None
    try:
        val = int(float(text))
        return val if val >= 0 else None
    except ValueError:
        return None


def parse_port(raw: str) -> int | None:
    text = (raw or "").strip()
    if not text:
        return None
    try:
        val = int(float(text))
        return val if 0 <= val <= 65535 else None
    except ValueError:
        return None


def parse_ip(raw: str) -> str | None:
    text = (raw or "").strip()
    if not text:
        return None
    try:
        return str(ipaddress.ip_address(text))
    except ValueError:
        return None


def parse_amount(raw: str) -> Decimal | None:
    """Clean Indian/international currency strings deterministically into Decimal(15,2)."""
    text = (raw or "").strip()
    if not text or text in {"-", "--", "NIL", "nil", "NA", "N/A"}:
        return None
    cleaned = re.sub(r"(?i)\b(?:INR|DR|CR)\b|\bRs\.?(?=\s|\d|$)", "", text)
    cleaned = cleaned.replace("₹", "").replace(",", "").replace(" ", "")
    if cleaned.startswith("(") and cleaned.endswith(")"):
        cleaned = "-" + cleaned[1:-1]
    if not cleaned:
        return None
    try:
        return Decimal(cleaned).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        return None


def format_copy_val(val: Any) -> str:
    """Format a Python value for PostgreSQL text-mode COPY."""
    if val is None:
        return "\\N"
    if isinstance(val, bool):
        return "t" if val else "f"
    if isinstance(val, datetime):
        return val.isoformat()
    if isinstance(val, date):
        return val.isoformat()
    text = str(val)
    return (
        text.replace("\\", "\\\\")
        .replace("\t", "\\t")
        .replace("\n", "\\n")
        .replace("\r", "\\r")
    )


def copy_batch_psycopg(raw_conn, table_name: str, columns: Sequence[str], rows: Sequence[tuple[Any, ...]]) -> None:
    """Stream a batch of rows into PostgreSQL via psycopg v3 COPY FROM STDIN (ultra-fast, constant RAM)."""
    if not rows:
        return
    cols_sql = ", ".join(columns)
    copy_sql = f"COPY {table_name} ({cols_sql}) FROM STDIN"
    with raw_conn.cursor() as cur:
        with cur.copy(copy_sql) as copy:
            for row in rows:
                copy.write_row(row)


def flush_rejections(
    raw_conn,
    case_id: str,
    case_file_id: str,
    rejections: list[RejectionRecord],
    stored_so_far: int,
) -> int:
    """Encrypt raw preview snippets and bulk-insert parse_rejections inside PostgreSQL only."""
    if not rejections:
        return stored_so_far
    remaining_budget = max(0, MAX_REJECTIONS_STORED_PER_FILE - stored_so_far)
    to_store = rejections[:remaining_budget]
    if not to_store:
        return stored_so_far
    now_utc = datetime.now(timezone.utc)
    rows = [
        (
            case_id,
            case_file_id,
            r.source_row_or_page,
            r.reason_code,
            r.reason_text,
            encrypt_value(r.raw_preview[:300]) if r.raw_preview else None,
            now_utc,
        )
        for r in to_store
    ]
    copy_batch_psycopg(
        raw_conn,
        "parse_rejections",
        ("case_id", "case_file_id", "source_row_or_page", "reason_code", "reason_text", "raw_preview_enc", "created_at"),
        rows,
    )
    return stored_so_far + len(to_store)
