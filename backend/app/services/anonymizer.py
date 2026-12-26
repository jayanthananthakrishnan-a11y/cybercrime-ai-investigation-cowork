"""Admin-only irreversible PII anonymisation & research export service (FR-15.6)."""

from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import (
    Case,
    CaseEntityLink,
    CaseFile,
    ChatMessage,
    ParsedBankTxn,
    ParsedCAF,
    ParsedCDR,
    ParsedIPDR,
)


def _pseudonym(salt: bytes, prefix: str, value: str | None) -> str | None:
    if not value:
        return None
    digest = hmac.new(salt, f"{prefix}:{value}".encode("utf-8"), hashlib.sha256).hexdigest()[:10]
    return f"{prefix}_{digest}"


def build_anonymized_export(
    db: Session,
    *,
    include_chat_stats: bool = True,
    include_record_aggregates: bool = True,
) -> dict[str, Any]:
    """Generate a strictly de-identified aggregate/structural dataset for offline evaluation/research.

    Uses an ephemeral per-export CSPRNG salt so pseudonym tokens are consistent *within* the export
    while being completely irreversible. Zero raw phone numbers, IMEIs, IMSIs, names, addresses,
    account numbers, Aadhaar/ID numbers, narrations, or chat prompts are emitted.
    """
    salt = secrets.token_bytes(32)
    cases = list(db.execute(select(Case).order_by(Case.created_at.asc())).scalars().all())

    case_exports: list[dict[str, Any]] = []
    for c in cases:
        case_tok = _pseudonym(salt, "CASE", str(c.id))
        files_count = db.execute(select(func.count(CaseFile.id)).where(CaseFile.case_id == c.id)).scalar() or 0

        entry: dict[str, Any] = {
            "case_token": case_tok,
            "district_bucket": c.district,
            "status": c.status,
            "files_count": files_count,
        }

        if include_record_aggregates:
            cdr_rows = db.execute(select(ParsedCDR).where(ParsedCDR.case_id == c.id)).scalars().all()
            ipdr_rows = db.execute(select(ParsedIPDR).where(ParsedIPDR.case_id == c.id)).scalars().all()
            caf_rows = db.execute(select(ParsedCAF).where(ParsedCAF.case_id == c.id)).scalars().all()
            bank_rows = db.execute(select(ParsedBankTxn).where(ParsedBankTxn.case_id == c.id)).scalars().all()

            entry["aggregates"] = {
                "cdr_count": len(cdr_rows),
                "cdr_forwarded_count": sum(1 for r in cdr_rows if r.is_call_forwarded),
                "ipdr_count": len(ipdr_rows),
                "caf_count": len(caf_rows),
                "bank_txn_count": len(bank_rows),
                "sample_cdr_topology": [
                    {
                        "caller_tok": _pseudonym(salt, "PHONE", r.calling_number),
                        "callee_tok": _pseudonym(salt, "PHONE", r.called_number),
                        "imei_tok": _pseudonym(salt, "IMEI", r.imei),
                        "imsi_tok": _pseudonym(salt, "IMSI", r.imsi),
                        "duration_sec": r.duration_sec,
                        "call_type": r.call_type,
                    }
                    for r in cdr_rows[:25]
                ],
                "sample_bank_structure": [
                    {
                        "account_tok": _pseudonym(salt, "ACCT", r.account_no_bidx),
                        "mode": r.mode,
                        "has_credit": r.credit is not None and r.credit > 0,
                        "has_debit": r.debit is not None and r.debit > 0,
                    }
                    for r in bank_rows[:25]
                ],
                "sample_caf_structure": [
                    {
                        "phone_tok": _pseudonym(salt, "PHONE", r.phone_number),
                        "id_tok": _pseudonym(salt, "ID", r.id_number_bidx),
                        "operator": r.operator,
                        "circle": r.circle,
                    }
                    for r in caf_rows[:25]
                ],
            }

        if include_chat_stats:
            msgs = db.execute(select(ChatMessage).where(ChatMessage.case_id == c.id)).scalars().all()
            lang_dist: dict[str, int] = {}
            tool_counts: dict[str, int] = {}
            refusals = 0
            for m in msgs:
                lang_dist[m.language] = lang_dist.get(m.language, 0) + 1
                if m.flags_json.get("refusal"):
                    refusals += 1
                for tr in m.tool_trace_json or []:
                    tname = str(tr.get("tool", "unknown"))
                    tool_counts[tname] = tool_counts.get(tname, 0) + 1
            entry["chat_stats"] = {
                "total_messages": len(msgs),
                "language_distribution": lang_dist,
                "tool_usage": tool_counts,
                "refusal_count": refusals,
            }

        case_exports.append(entry)

    links = db.execute(select(CaseEntityLink)).scalars().all()
    link_summary = [
        {
            "case_token": _pseudonym(salt, "CASE", str(lk.case_id)),
            "linked_case_token": _pseudonym(salt, "CASE", str(lk.linked_case_id)),
            "entity_type": lk.entity_type,
            "match_basis": lk.match_basis,
            "entity_token": _pseudonym(salt, lk.entity_type, lk.match_key_hash),
            "counts": [lk.case_occurrence_count, lk.linked_case_occurrence_count],
        }
        for lk in links
    ]

    return {
        "export_type": "ANONYMIZED_RESEARCH_EXPORT",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "pii_notice": "All direct identifiers, names, addresses, phone numbers, IMEIs, IMSIs, bank accounts, IDs, narrations, and raw chat prompts have been stripped or irreversibly pseudonymized (FR-15.6).",
        "case_count": len(case_exports),
        "cases": case_exports,
        "cross_case_link_topology": link_summary,
    }
