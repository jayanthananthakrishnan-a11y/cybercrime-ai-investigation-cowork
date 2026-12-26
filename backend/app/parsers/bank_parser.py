"""Deterministic multi-bank statement parser supporting CSV, XLSX/XLS, and native PDF (FR-5.4, FR-5.5, NFR-SEC)."""

from __future__ import annotations

import json
import re
import time
import uuid
from decimal import Decimal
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
    parse_amount,
    parse_date_deterministic,
    parse_datetime_deterministic,
)

BANK_ALIASES: dict[str, set[str]] = {
    "txn_date": {"txn_date", "transaction_date", "date", "value_date", "tran_date", "posting_date"},
    "narration": {"narration", "description", "particulars", "remarks", "transaction_remarks", "details"},
    "debit": {"debit", "withdrawal", "withdrawal_amt", "dr", "debit_amount", "paid_out"},
    "credit": {"credit", "deposit", "deposit_amt", "cr", "credit_amount", "paid_in"},
    "amount": {"amount", "txn_amount", "transaction_amount"},
    "drcr": {"dr_cr", "drcr", "type", "cr_dr"},
    "balance": {"balance", "closing_balance", "running_balance", "available_balance", "bal"},
    "upi_ref_no": {"upi_ref", "upi_ref_no", "utr", "ref_no", "reference_no", "chq_ref_no", "cheque_ref_no"},
    "account_no": {"account_no", "account_number", "acct_no", "a_c_no"},
    "bank_name": {"bank_name", "bank"},
    "mode": {"mode", "channel", "txn_mode"},
    "counterparty": {"counterparty", "beneficiary", "payee", "sender"},
}

BANK_COLUMNS = (
    "case_id",
    "case_file_id",
    "source_row_or_page",
    "account_no_enc",
    "account_no_bidx",
    "account_no_masked",
    "bank_name",
    "txn_datetime",
    "txn_date",
    "raw_date",
    "narration",
    "debit",
    "credit",
    "balance",
    "mode",
    "counterparty",
    "upi_ref_no",
    "extra_json",
)

_BANK_NAME_PATTERNS = [
    ("State Bank of India", re.compile(r"\bsbi\b|state\s+bank\s+of\s+india", re.I)),
    ("HDFC Bank", re.compile(r"\bhdfc\b", re.I)),
    ("ICICI Bank", re.compile(r"\bicici\b", re.I)),
    ("Axis Bank", re.compile(r"\baxis\s*bank\b", re.I)),
    ("Indian Bank", re.compile(r"\bindian\s+bank\b", re.I)),
    ("Canara Bank", re.compile(r"\bcanara\b", re.I)),
    ("Indian Overseas Bank", re.compile(r"\biob\b|indian\s+overseas", re.I)),
]

_UPI_REF_RE = re.compile(r"(?:UPI|IMPS|NEFT|RTGS|UTR)[/\-:\s]+(?:CR|DR)?[/\-:\s]*([0-9A-Za-z]{10,24})", re.I)
_ACCT_IN_META_RE = re.compile(r"(?:Account\s*(?:No|Number)|A/C\s*(?:No)?)\s*[:\-]\s*([0-9X]{6,22})", re.I)


def _infer_bank_name(file_name: str, preamble_meta: dict[str, str], sample_text: str = "") -> str | None:
    for candidate in (preamble_meta.get("bank_name", ""), preamble_meta.get("bank", ""), file_name, sample_text):
        for canonical, pat in _BANK_NAME_PATTERNS:
            if pat.search(candidate):
                return canonical
    return None


def _infer_mode(narration: str, explicit_mode: str) -> str:
    combined = f"{explicit_mode} {narration}".upper()
    for mode in ("UPI", "NEFT", "RTGS", "IMPS", "ATM", "CASH"):
        if mode in combined:
            return mode
    return "OTHER"


def _extract_counterparty(narration: str, explicit: str) -> str | None:
    if explicit:
        return explicit[:200]
    parts = [p.strip() for p in re.split(r"[/\-|]", narration) if p.strip()]
    # Common Indian UPI format: UPI/CR/<ref>/<NAME>/<BANK>
    if len(parts) >= 4 and parts[0].upper() in {"UPI", "IMPS", "NEFT", "RTGS"}:
        for p in parts[3:]:
            if re.search(r"[A-Za-z]{3,}", p) and p.upper() not in {"CR", "DR", "UPI", "PAYTM", "OKAXIS", "OKHDFCBANK", "OKSBI", "YBL"}:
                return p[:200]
    return None


def _extract_upi_ref(narration: str, explicit: str) -> str | None:
    if explicit:
        return explicit[:100]
    m = _UPI_REF_RE.search(narration)
    return m.group(1)[:100] if m else None


def _resolve_acct_from_preamble(meta: dict[str, str]) -> str:
    for key in ("account_no", "account_number", "acct_no", "a_c_no", "account"):
        if meta.get(key):
            return meta[key]
    return ""


def _parse_bank_row(
    case_id_s: str,
    file_id_s: str,
    source_loc: int,
    raw_date: str,
    narration: str,
    raw_debit: str,
    raw_credit: str,
    raw_amount: str,
    raw_drcr: str,
    raw_balance: str,
    raw_ref: str,
    raw_mode: str,
    raw_cp: str,
    account_no: str,
    bank_name: str | None,
) -> tuple[tuple[Any, ...] | None, RejectionRecord | None]:
    parsed_dt = parse_datetime_deterministic(raw_date)
    parsed_date = parse_date_deterministic(raw_date)
    if parsed_date is None:
        return None, RejectionRecord(
            source_row_or_page=source_loc,
            reason_code="INVALID_TXN_DATE",
            reason_text="Transaction date is missing or could not be parsed.",
            raw_preview=f"{raw_date} | {narration[:120]}",
        )

    debit = parse_amount(raw_debit)
    credit = parse_amount(raw_credit)
    if debit is None and credit is None and raw_amount:
        amt = parse_amount(raw_amount)
        flag = raw_drcr.strip().upper()
        if amt is not None:
            if flag.startswith("C"):
                credit = abs(amt)
            else:
                debit = abs(amt)

    if debit is None and credit is None:
        return None, RejectionRecord(
            source_row_or_page=source_loc,
            reason_code="MISSING_AMOUNT",
            reason_text="Neither debit nor credit amount could be parsed.",
            raw_preview=f"{raw_date} | {narration[:120]}",
        )

    balance = parse_amount(raw_balance)
    acct_clean = account_no.strip()
    return (
        case_id_s,
        file_id_s,
        source_loc,
        encrypt_value(acct_clean) if acct_clean else None,
        compute_blind_index(acct_clean) if acct_clean else None,
        mask_identifier(acct_clean, 4) if acct_clean else None,
        bank_name[:120] if bank_name else None,
        parsed_dt,
        parsed_date,
        raw_date[:64],
        narration,
        str(debit) if isinstance(debit, Decimal) else None,
        str(credit) if isinstance(credit, Decimal) else None,
        str(balance) if isinstance(balance, Decimal) else None,
        _infer_mode(narration, raw_mode),
        _extract_counterparty(narration, raw_cp),
        _extract_upi_ref(narration, raw_ref),
        json.dumps({}),
    ), None


def _parse_bank_pdf(raw_conn, path: Path, case_id_s: str, file_id_s: str, result: FileParseResult) -> None:
    import fitz

    doc = fitz.open(str(path))
    rows: list[tuple[Any, ...]] = []
    rejections: list[RejectionRecord] = []
    line_re = re.compile(
        r"^(\d{2}[/\-]\d{2}[/\-]\d{2,4}|\d{4}[/\-]\d{2}[/\-]\d{2})\s+(.+?)\s+([0-9,]+\.\d{2}|-)\s+([0-9,]+\.\d{2}|-)\s+([0-9,]+\.\d{2})$"
    )
    try:
        total_text = 0
        default_acct = ""
        bank_name = _infer_bank_name(path.name, {})
        for page_idx in range(len(doc)):
            page_num = page_idx + 1
            page = doc[page_idx]
            text = (page.get_text("text") or "").strip()
            total_text += len(text)
            if not text:
                continue
            if not default_acct:
                m = _ACCT_IN_META_RE.search(text)
                if m:
                    default_acct = m.group(1)
            if not bank_name:
                bank_name = _infer_bank_name(path.name, {}, text[:500])

            # Try structured table extraction first via PyMuPDF
            parsed_from_table = False
            try:
                finder = page.find_tables()
                if finder and finder.tables:
                    for table in finder.tables:
                        data = table.extract()
                        if not data or len(data) < 2:
                            continue
                        row_iter = ((i + 1, ["" if c is None else str(c).strip() for c in r]) for i, r in enumerate(data))
                        try:
                            _hdr, cmap, _meta, _ = locate_header_row(row_iter, BANK_ALIASES, min_matches=3, max_scan=10)
                        except ValueError:
                            continue
                        parsed_from_table = True
                        for _rn, cells in row_iter:
                            if not any(cells):
                                continue
                            result.rows_read += 1
                            row, rej = _parse_bank_row(
                                case_id_s,
                                file_id_s,
                                page_num,
                                get_cell(cells, cmap, "txn_date"),
                                get_cell(cells, cmap, "narration"),
                                get_cell(cells, cmap, "debit"),
                                get_cell(cells, cmap, "credit"),
                                get_cell(cells, cmap, "amount"),
                                get_cell(cells, cmap, "drcr"),
                                get_cell(cells, cmap, "balance"),
                                get_cell(cells, cmap, "upi_ref_no"),
                                get_cell(cells, cmap, "mode"),
                                get_cell(cells, cmap, "counterparty"),
                                get_cell(cells, cmap, "account_no") or default_acct,
                                bank_name,
                            )
                            if row:
                                rows.append(row)
                                result.rows_parsed += 1
                            elif rej:
                                result.rows_rejected += 1
                                rejections.append(rej)
            except Exception:
                parsed_from_table = False

            if not parsed_from_table:
                for line in text.splitlines():
                    m = line_re.match(line.strip())
                    if not m:
                        continue
                    result.rows_read += 1
                    row, rej = _parse_bank_row(
                        case_id_s,
                        file_id_s,
                        page_num,
                        m.group(1),
                        m.group(2),
                        m.group(3),
                        m.group(4),
                        "",
                        "",
                        m.group(5),
                        "",
                        "",
                        "",
                        default_acct,
                        bank_name,
                    )
                    if row:
                        rows.append(row)
                        result.rows_parsed += 1
                    elif rej:
                        result.rows_rejected += 1
                        rejections.append(rej)

        if total_text < 20:
            result.needs_ocr = True
            result.warnings.append("PDF lacks an extractable text layer; flagged as NEEDS_OCR.")
            return
    finally:
        doc.close()

    if rows:
        copy_batch_psycopg(raw_conn, "parsed_bank_txns", BANK_COLUMNS, rows)
    if rejections:
        flush_rejections(raw_conn, case_id_s, file_id_s, rejections, 0)


def parse_bank_file(
    raw_conn,
    path: Path,
    case_id: uuid.UUID,
    case_file_id: uuid.UUID,
    *,
    batch_size: int = COPY_BATCH_SIZE,
) -> FileParseResult:
    """Parse bank statement CSV/TSV/XLSX/XLS or native PDF strictly read-only."""
    t0 = time.perf_counter()
    result = FileParseResult()
    case_id_s = str(case_id)
    file_id_s = str(case_file_id)

    if path.suffix.lower() == ".pdf":
        _parse_bank_pdf(raw_conn, path, case_id_s, file_id_s, result)
        result.duration_ms = int((time.perf_counter() - t0) * 1000)
        return result

    row_iter = iter_tabular_rows(path)
    header_row_num, col_map, preamble_meta, _ = locate_header_row(
        row_iter, BANK_ALIASES, min_matches=3, max_scan=60
    )
    result.preamble_meta = preamble_meta
    if header_row_num > 1:
        result.warnings.append(f"Skipped {header_row_num - 1} metadata/preamble line(s) before header row {header_row_num}.")

    default_acct = _resolve_acct_from_preamble(preamble_meta)
    default_bank = _infer_bank_name(path.name, preamble_meta)

    batch: list[tuple[Any, ...]] = []
    rejections: list[RejectionRecord] = []
    rejections_stored = 0

    for row_num, cells in row_iter:
        if not any(cells):
            continue
        result.rows_read += 1

        acct = get_cell(cells, col_map, "account_no") or default_acct
        bank_name = get_cell(cells, col_map, "bank_name") or default_bank

        row, rej = _parse_bank_row(
            case_id_s,
            file_id_s,
            row_num,
            get_cell(cells, col_map, "txn_date"),
            get_cell(cells, col_map, "narration"),
            get_cell(cells, col_map, "debit"),
            get_cell(cells, col_map, "credit"),
            get_cell(cells, col_map, "amount"),
            get_cell(cells, col_map, "drcr"),
            get_cell(cells, col_map, "balance"),
            get_cell(cells, col_map, "upi_ref_no"),
            get_cell(cells, col_map, "mode"),
            get_cell(cells, col_map, "counterparty"),
            acct,
            bank_name,
        )
        if row:
            batch.append(row)
            result.rows_parsed += 1
            if len(batch) >= batch_size:
                copy_batch_psycopg(raw_conn, "parsed_bank_txns", BANK_COLUMNS, batch)
                batch.clear()
        elif rej:
            result.rows_rejected += 1
            rejections.append(rej)
            if len(rejections) >= 500:
                rejections_stored = flush_rejections(raw_conn, case_id_s, file_id_s, rejections, rejections_stored)
                rejections.clear()

    if batch:
        copy_batch_psycopg(raw_conn, "parsed_bank_txns", BANK_COLUMNS, batch)
    if rejections:
        flush_rejections(raw_conn, case_id_s, file_id_s, rejections, rejections_stored)

    result.duration_ms = int((time.perf_counter() - t0) * 1000)
    return result
