"""Deterministic 360-degree suspect/number/IMEI/IP profile aggregator (FR-8.1, FR-8.6)."""

from __future__ import annotations

import uuid
from datetime import timedelta, timezone
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.db.models import CaseFile, ParsedBankTxn, ParsedCAF, ParsedCDR, ParsedIPDR

IST = timezone(timedelta(hours=5, minutes=30))


def get_entity_profile(db: Session, case_id: uuid.UUID, identifier: str) -> dict[str, Any]:
    target = identifier.strip()

    cdr_rows = db.execute(
        select(ParsedCDR, CaseFile.file_name)
        .join(CaseFile, CaseFile.id == ParsedCDR.case_file_id)
        .where(
            ParsedCDR.case_id == case_id,
            or_(
                ParsedCDR.calling_number == target,
                ParsedCDR.called_number == target,
                ParsedCDR.imei == target,
                ParsedCDR.imsi == target,
            ),
        )
        .order_by(ParsedCDR.call_datetime.asc().nullslast())
    ).all()

    caf_rows = db.execute(
        select(ParsedCAF, CaseFile.file_name)
        .join(CaseFile, CaseFile.id == ParsedCAF.case_file_id)
        .where(
            ParsedCAF.case_id == case_id,
            or_(
                ParsedCAF.phone_number == target,
                ParsedCAF.imei_at_activation == target,
            ),
        )
    ).all()

    ipdr_rows = db.execute(
        select(ParsedIPDR, CaseFile.file_name)
        .join(CaseFile, CaseFile.id == ParsedIPDR.case_file_id)
        .where(
            ParsedIPDR.case_id == case_id,
            ParsedIPDR.subscriber_number == target,
        )
        .order_by(ParsedIPDR.session_start.asc().nullslast())
    ).all()

    # Check IP matches separately only if target looks like an IP
    if not ipdr_rows and ("." in target or ":" in target):
        try:
            import ipaddress

            valid_ip = str(ipaddress.ip_address(target))
            ipdr_rows = db.execute(
                select(ParsedIPDR, CaseFile.file_name)
                .join(CaseFile, CaseFile.id == ParsedIPDR.case_file_id)
                .where(
                    ParsedIPDR.case_id == case_id,
                    or_(ParsedIPDR.public_ip == valid_ip, ParsedIPDR.src_ip == valid_ip, ParsedIPDR.dst_ip == valid_ip),
                )
            ).all()
        except ValueError:
            pass

    bank_rows = db.execute(
        select(ParsedBankTxn, CaseFile.file_name)
        .join(CaseFile, CaseFile.id == ParsedBankTxn.case_file_id)
        .where(
            ParsedBankTxn.case_id == case_id,
            or_(
                ParsedBankTxn.narration.ilike(f"%{target}%"),
                ParsedBankTxn.upi_ref_no == target,
            ),
        )
    ).all()

    total_duration = sum((r.duration_sec or 0) for r, _fn in cdr_rows)
    return {
        "identifier": target,
        "indicator_disclaimer": "Profile is compiled deterministically from parsed records as investigative indicators only (FR-8.6).",
        "cdr_summary": {
            "total_calls": len(cdr_rows),
            "total_duration_sec": total_duration,
            "imeis_seen": sorted({r.imei for r, _ in cdr_rows if r.imei}),
            "samples": [
                {
                    "calling_number": r.calling_number,
                    "called_number": r.called_number,
                    "time_ist": r.call_datetime.astimezone(IST).isoformat() if r.call_datetime else r.raw_datetime,
                    "duration_sec": r.duration_sec,
                    "call_type": r.call_type,
                    "file_name": fn,
                    "source_row": r.source_row,
                }
                for r, fn in cdr_rows[:10]
            ],
        },
        "caf_records": [
            {
                "phone_number": r.phone_number,
                "subscriber_name": r.subscriber_name,
                "operator": r.operator,
                "circle": r.circle,
                "id_type": r.id_type,
                "id_number_masked": r.id_number_masked,
                "imei_at_activation": r.imei_at_activation,
                "file_name": fn,
                "source_row_or_page": r.source_row_or_page,
            }
            for r, fn in caf_rows
        ],
        "ipdr_summary": {
            "total_sessions": len(ipdr_rows),
            "public_ips": sorted({str(r.public_ip) for r, _ in ipdr_rows if r.public_ip}),
            "samples": [
                {
                    "public_ip": str(r.public_ip) if r.public_ip else None,
                    "dst_ip": str(r.dst_ip) if r.dst_ip else None,
                    "dst_port": r.dst_port,
                    "session_start_ist": r.session_start.astimezone(IST).isoformat() if r.session_start else None,
                    "file_name": fn,
                    "source_row": r.source_row,
                }
                for r, fn in ipdr_rows[:10]
            ],
        },
        "bank_mentions": [
            {
                "account_no_masked": r.account_no_masked,
                "bank_name": r.bank_name,
                "txn_date": r.txn_date.isoformat() if r.txn_date else None,
                "debit": str(r.debit) if r.debit is not None else None,
                "credit": str(r.credit) if r.credit is not None else None,
                "mode": r.mode,
                "file_name": fn,
                "source_row_or_page": r.source_row_or_page,
            }
            for r, fn in bank_rows[:10]
        ],
    }
