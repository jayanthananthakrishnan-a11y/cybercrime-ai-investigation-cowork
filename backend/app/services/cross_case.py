"""Strictly IO-scoped cross-case entity linking engine (FR-2.4, NFR-SEC).

Matches ONLY across cases owned by the current Investigating Officer (`owner_user_id`).
Sensitive encrypted fields (bank account numbers, government ID numbers) are compared strictly
via HMAC-SHA256 blind indexes (`account_no_bidx`, `id_number_bidx`) and displayed masked.
"""

from __future__ import annotations

import hashlib
import logging
import uuid
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.db.models import (
    Case,
    CaseEntityLink,
    CaseFile,
    ParsedBankTxn,
    ParsedCAF,
    ParsedCDR,
    ParsedIPDR,
)

logger = logging.getLogger("tnp_cowork.cross_case")


def _mask_keep_tail(value: str, keep: int = 4) -> str:
    clean = value.strip()
    if len(clean) <= keep:
        return "X" * len(clean)
    return "X" * (len(clean) - keep) + clean[-keep:]


def _key_hash(entity_type: str, raw_key: str) -> str:
    return hashlib.sha256(f"{entity_type}:{raw_key}".encode("utf-8")).hexdigest()


def _prov(case: Case, table: str, file_name: str, row_or_page: int, record_id: int) -> dict[str, Any]:
    return {
        "case_id": str(case.id),
        "crime_number": case.crime_number,
        "table": table,
        "file_name": file_name,
        "source_row_or_page": row_or_page,
        "record_id": record_id,
    }


def _collect_case_entities(
    db: Session, case: Case
) -> dict[tuple[str, str], dict[str, Any]]:
    """Return {(entity_type, match_key): {basis, display_masked, count, provenance[]}} for a single case."""
    bucket: dict[tuple[str, str], dict[str, Any]] = defaultdict(
        lambda: {"basis": "EXACT_IDENTIFIER", "display_masked": "", "count": 0, "provenance": []}
    )

    def _add(etype: str, key: str, basis: str, masked: str, prov: dict[str, Any]) -> None:
        if not key:
            return
        entry = bucket[(etype, key)]
        entry["basis"] = basis
        entry["display_masked"] = masked
        entry["count"] += 1
        if len(entry["provenance"]) < 5:
            entry["provenance"].append(prov)

    # CDR: phone numbers & IMEIs
    for r, fn in db.execute(
        select(ParsedCDR, CaseFile.file_name)
        .join(CaseFile, CaseFile.id == ParsedCDR.case_file_id)
        .where(ParsedCDR.case_id == case.id)
    ).all():
        p = _prov(case, "parsed_cdr", fn, r.source_row, r.id)
        if r.calling_number and r.calling_number.isdigit() and len(r.calling_number) >= 7:
            _add("PHONE", r.calling_number, "EXACT_IDENTIFIER", _mask_keep_tail(r.calling_number, 4), p)
        if r.called_number and r.called_number.isdigit() and len(r.called_number) >= 7:
            _add("PHONE", r.called_number, "EXACT_IDENTIFIER", _mask_keep_tail(r.called_number, 4), p)
        if r.imei:
            _add("IMEI", r.imei, "EXACT_IDENTIFIER", _mask_keep_tail(r.imei, 4), p)

    # IPDR: subscriber phones & public IPs
    for r, fn in db.execute(
        select(ParsedIPDR, CaseFile.file_name)
        .join(CaseFile, CaseFile.id == ParsedIPDR.case_file_id)
        .where(ParsedIPDR.case_id == case.id)
    ).all():
        p = _prov(case, "parsed_ipdr", fn, r.source_row, r.id)
        if r.subscriber_number and r.subscriber_number.isdigit() and len(r.subscriber_number) >= 7:
            _add("PHONE", r.subscriber_number, "EXACT_IDENTIFIER", _mask_keep_tail(r.subscriber_number, 4), p)
        if r.public_ip:
            ip_str = str(r.public_ip)
            _add("PUBLIC_IP", ip_str, "EXACT_IDENTIFIER", ip_str, p)

    # CAF: phone, IMEI at activation, ID blind index (never plaintext ID!)
    for r, fn in db.execute(
        select(ParsedCAF, CaseFile.file_name)
        .join(CaseFile, CaseFile.id == ParsedCAF.case_file_id)
        .where(ParsedCAF.case_id == case.id)
    ).all():
        p = _prov(case, "parsed_caf", fn, r.source_row_or_page, r.id)
        if r.phone_number and r.phone_number.isdigit() and len(r.phone_number) >= 7:
            _add("PHONE", r.phone_number, "EXACT_IDENTIFIER", _mask_keep_tail(r.phone_number, 4), p)
        if r.imei_at_activation:
            _add("IMEI", r.imei_at_activation, "EXACT_IDENTIFIER", _mask_keep_tail(r.imei_at_activation, 4), p)
        if r.id_number_bidx:
            _add("ID_NUMBER_BIDX", r.id_number_bidx, "EXACT_BLIND_INDEX", r.id_number_masked or "XXXX", p)

    # Bank: account number blind index ONLY (never plaintext account number!)
    for r, fn in db.execute(
        select(ParsedBankTxn, CaseFile.file_name)
        .join(CaseFile, CaseFile.id == ParsedBankTxn.case_file_id)
        .where(ParsedBankTxn.case_id == case.id)
    ).all():
        if r.account_no_bidx:
            p = _prov(case, "parsed_bank_txns", fn, r.source_row_or_page, r.id)
            _add("BANK_ACCOUNT_BIDX", r.account_no_bidx, "EXACT_BLIND_INDEX", r.account_no_masked or "XXXX", p)

    return dict(bucket)


def recompute_cross_case_links(
    db: Session,
    target_case: Case,
    owner_user_id: uuid.UUID,
) -> list[CaseEntityLink]:
    """Compute & persist cross-case links strictly among cases owned by `owner_user_id`."""
    # Clear old links originating from this case for this owner
    db.execute(
        delete(CaseEntityLink).where(
            CaseEntityLink.owner_user_id == owner_user_id,
            CaseEntityLink.case_id == target_case.id,
        )
    )

    # STRICT RBAC: Only inspect other cases owned by this exact IO
    peer_cases = db.execute(
        select(Case).where(
            Case.owner_user_id == owner_user_id,
            Case.id != target_case.id,
        )
    ).scalars().all()

    if not peer_cases:
        db.commit()
        return []

    target_entities = _collect_case_entities(db, target_case)
    if not target_entities:
        db.commit()
        return []

    now = datetime.now(timezone.utc)
    created: list[CaseEntityLink] = []

    for peer in peer_cases:
        peer_entities = _collect_case_entities(db, peer)
        shared_keys = set(target_entities.keys()) & set(peer_entities.keys())
        for etype, key in sorted(shared_keys):
            t_info = target_entities[(etype, key)]
            p_info = peer_entities[(etype, key)]
            link = CaseEntityLink(
                owner_user_id=owner_user_id,
                case_id=target_case.id,
                linked_case_id=peer.id,
                entity_type=etype,
                match_basis=t_info["basis"],
                match_key_hash=_key_hash(etype, key),
                display_value_masked=t_info["display_masked"],
                case_occurrence_count=t_info["count"],
                linked_case_occurrence_count=p_info["count"],
                provenance_json=t_info["provenance"] + p_info["provenance"],
                computed_at=now,
            )
            db.add(link)
            created.append(link)

    db.commit()
    for link in created:
        db.refresh(link)

    logger.info(
        "Cross-case links computed",
        extra={
            "safe_extra": {
                "case_id": str(target_case.id),
                "peer_cases_checked": len(peer_cases),
                "links_found": len(created),
            }
        },
    )
    return created


def fetch_cross_case_links_for_owner(
    db: Session,
    case_id: uuid.UUID,
    owner_user_id: uuid.UUID,
) -> list[dict[str, Any]]:
    rows = db.execute(
        select(CaseEntityLink, Case.crime_number, Case.station)
        .join(Case, Case.id == CaseEntityLink.linked_case_id)
        .where(
            CaseEntityLink.case_id == case_id,
            CaseEntityLink.owner_user_id == owner_user_id,
            Case.owner_user_id == owner_user_id,  # double-guard against ownership changes
        )
        .order_by(CaseEntityLink.entity_type.asc(), CaseEntityLink.linked_case_occurrence_count.desc())
    ).all()

    return [
        {
            "id": link.id,
            "case_id": link.case_id,
            "linked_case_id": link.linked_case_id,
            "linked_crime_number": crime_no,
            "linked_station": station,
            "entity_type": link.entity_type,
            "match_basis": link.match_basis,
            "display_value_masked": link.display_value_masked,
            "case_occurrence_count": link.case_occurrence_count,
            "linked_case_occurrence_count": link.linked_case_occurrence_count,
            "provenance_json": list(link.provenance_json or []),
            "computed_at": link.computed_at,
        }
        for link, crime_no, station in rows
    ]
