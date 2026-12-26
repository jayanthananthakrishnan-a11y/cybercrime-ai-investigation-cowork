"""Deterministic within-case cross-record correlation: CDR ↔ CAF, CDR ↔ Bank, CDR ↔ IPDR (FR-8.3, FR-8.6)."""

from __future__ import annotations

import uuid
from datetime import timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import CaseFile, ParsedBankTxn, ParsedCAF, ParsedCDR, ParsedIPDR

IST = timezone(timedelta(hours=5, minutes=30))


def _cit(table: str, file_name: str, row_or_page: int, record_id: int) -> dict[str, Any]:
    return {
        "table": table,
        "file_name": file_name,
        "source_row_or_page": row_or_page,
        "record_id": record_id,
    }


def correlate_within_case(
    db: Session,
    case_id: uuid.UUID,
    *,
    call_bank_window_min: int = 30,
    call_ipdr_window_min: int = 30,
    max_matches: int = 25,
) -> dict[str, Any]:
    cdr_rows = db.execute(
        select(ParsedCDR, CaseFile.file_name)
        .join(CaseFile, CaseFile.id == ParsedCDR.case_file_id)
        .where(ParsedCDR.case_id == case_id)
        .order_by(ParsedCDR.call_datetime.asc().nullslast(), ParsedCDR.id.asc())
    ).all()

    caf_rows = db.execute(
        select(ParsedCAF, CaseFile.file_name)
        .join(CaseFile, CaseFile.id == ParsedCAF.case_file_id)
        .where(ParsedCAF.case_id == case_id)
    ).all()

    bank_rows = db.execute(
        select(ParsedBankTxn, CaseFile.file_name)
        .join(CaseFile, CaseFile.id == ParsedBankTxn.case_file_id)
        .where(ParsedBankTxn.case_id == case_id)
        .order_by(ParsedBankTxn.txn_datetime.asc().nullslast(), ParsedBankTxn.id.asc())
    ).all()

    ipdr_rows = db.execute(
        select(ParsedIPDR, CaseFile.file_name)
        .join(CaseFile, CaseFile.id == ParsedIPDR.case_file_id)
        .where(ParsedIPDR.case_id == case_id)
        .order_by(ParsedIPDR.session_start.asc().nullslast(), ParsedIPDR.id.asc())
    ).all()

    # 1. CDR ↔ CAF exact phone link (+ IMEI match/mismatch indicator)
    cdr_by_num: dict[str, dict[str, Any]] = {}
    for r, fn in cdr_rows:
        for num in {r.calling_number, r.called_number}:
            entry = cdr_by_num.setdefault(num, {"count": 0, "imeis": set(), "citations": []})
            entry["count"] += 1
            if r.imei:
                entry["imeis"].add(r.imei)
            if len(entry["citations"]) < 2:
                entry["citations"].append(_cit("parsed_cdr", fn, r.source_row, r.id))

    cdr_caf_links: list[dict[str, Any]] = []
    for caf, fn in caf_rows:
        if caf.phone_number and caf.phone_number in cdr_by_num:
            cinfo = cdr_by_num[caf.phone_number]
            imei_matched = (
                bool(caf.imei_at_activation) and caf.imei_at_activation in cinfo["imeis"]
            )
            cdr_caf_links.append({
                "phone_number": caf.phone_number,
                "subscriber_name": caf.subscriber_name,
                "operator": caf.operator,
                "circle": caf.circle,
                "id_number_masked": caf.id_number_masked,
                "cdr_call_count": cinfo["count"],
                "caf_imei": caf.imei_at_activation,
                "imei_seen_in_cdr": imei_matched,
                "caf_citation": _cit("parsed_caf", fn, caf.source_row_or_page, caf.id),
                "cdr_citations": cinfo["citations"],
            })

    # 2. CDR ↔ Bank temporal window correlation
    timed_cdrs = [(r, fn) for r, fn in cdr_rows if r.call_datetime is not None]
    cdr_bank_matches: list[dict[str, Any]] = []
    for b, bfn in bank_rows:
        if b.txn_datetime is None:
            continue
        if len(cdr_bank_matches) >= max_matches:
            break
        for c, cfn in timed_cdrs:
            delta_min = (b.txn_datetime - c.call_datetime).total_seconds() / 60.0
            if abs(delta_min) <= call_bank_window_min:
                cdr_bank_matches.append({
                    "delta_minutes": round(delta_min, 1),
                    "calling_number": c.calling_number,
                    "called_number": c.called_number,
                    "call_time_ist": c.call_datetime.astimezone(IST).isoformat(),
                    "txn_time_ist": b.txn_datetime.astimezone(IST).isoformat(),
                    "account_no_masked": b.account_no_masked,
                    "credit": str(b.credit) if b.credit is not None else None,
                    "debit": str(b.debit) if b.debit is not None else None,
                    "mode": b.mode,
                    "counterparty": b.counterparty,
                    "cdr_citation": _cit("parsed_cdr", cfn, c.source_row, c.id),
                    "bank_citation": _cit("parsed_bank_txns", bfn, b.source_row_or_page, b.id),
                })
                if len(cdr_bank_matches) >= max_matches:
                    break

    # 3. CDR ↔ IPDR temporal overlap / subscriber match
    cdr_ipdr_matches: list[dict[str, Any]] = []
    for ip, ifn in ipdr_rows:
        if ip.session_start is None:
            continue
        if len(cdr_ipdr_matches) >= max_matches:
            break
        for c, cfn in timed_cdrs:
            sub_match = bool(ip.subscriber_number) and ip.subscriber_number in {c.calling_number, c.called_number}
            end_dt = ip.session_end or ip.session_start
            in_window = (
                (ip.session_start - timedelta(minutes=call_ipdr_window_min))
                <= c.call_datetime
                <= (end_dt + timedelta(minutes=call_ipdr_window_min))
            )
            if sub_match and in_window:
                cdr_ipdr_matches.append({
                    "subscriber_number": ip.subscriber_number,
                    "public_ip": str(ip.public_ip) if ip.public_ip else None,
                    "dst_ip": str(ip.dst_ip) if ip.dst_ip else None,
                    "dst_port": ip.dst_port,
                    "call_time_ist": c.call_datetime.astimezone(IST).isoformat(),
                    "session_start_ist": ip.session_start.astimezone(IST).isoformat(),
                    "cdr_citation": _cit("parsed_cdr", cfn, c.source_row, c.id),
                    "ipdr_citation": _cit("parsed_ipdr", ifn, ip.source_row, ip.id),
                })
                if len(cdr_ipdr_matches) >= max_matches:
                    break

    # 4. Unified chronological timeline (capped to 40 key events for UI & prompt clarity)
    timeline: list[dict[str, Any]] = []
    for c, fn in timed_cdrs[:15]:
        timeline.append({
            "timestamp_ist": c.call_datetime.astimezone(IST).isoformat(),
            "source_type": "CDR",
            "summary": f"{c.calling_number} -> {c.called_number} ({c.call_type or 'CALL'}, {c.duration_sec}s)",
            "citation": _cit("parsed_cdr", fn, c.source_row, c.id),
        })
    for ip, fn in ipdr_rows[:10]:
        if ip.session_start:
            timeline.append({
                "timestamp_ist": ip.session_start.astimezone(IST).isoformat(),
                "source_type": "IPDR",
                "summary": f"Public IP {ip.public_ip or ip.src_ip} -> {ip.dst_ip or '—'}:{ip.dst_port or '—'}",
                "citation": _cit("parsed_ipdr", fn, ip.source_row, ip.id),
            })
    for b, fn in bank_rows[:15]:
        if b.txn_datetime:
            amt_txt = f"CR ₹{b.credit}" if b.credit else f"DR ₹{b.debit}"
            timeline.append({
                "timestamp_ist": b.txn_datetime.astimezone(IST).isoformat(),
                "source_type": "BANK",
                "summary": f"{b.account_no_masked or 'ACCT'} {amt_txt} ({b.mode or 'OTHER'})",
                "citation": _cit("parsed_bank_txns", fn, b.source_row_or_page, b.id),
            })
    timeline.sort(key=lambda x: x["timestamp_ist"])

    return {
        "call_bank_window_min": call_bank_window_min,
        "call_ipdr_window_min": call_ipdr_window_min,
        "cdr_caf_links": cdr_caf_links,
        "cdr_bank_matches": cdr_bank_matches,
        "cdr_ipdr_matches": cdr_ipdr_matches,
        "timeline": timeline[:40],
    }
