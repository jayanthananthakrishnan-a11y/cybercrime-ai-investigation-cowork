"""Deterministic tool-calling layer invoking Phase 4 analytics with verified provenance (FR-7.3, FR-15.4)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.orm import Session

from app.ai.intent import IntentResult
from app.ai.legal_kb import get_advisory_banner, match_legal_provisions
from app.analytics.correlator import correlate_within_case
from app.analytics.frequency import analyze_bank, analyze_cdr, analyze_ipdr
from app.analytics.guidance import suggest_next_steps
from app.analytics.profiler import get_entity_profile
from app.db.models import Case
from app.services.cross_case import fetch_cross_case_links_for_owner, recompute_cross_case_links


@dataclass
class ToolBundle:
    tool_trace: list[dict[str, Any]] = field(default_factory=list)
    citations: list[dict[str, Any]] = field(default_factory=list)
    evidence_facts: dict[str, Any] = field(default_factory=dict)
    fallback_en: list[str] = field(default_factory=list)
    fallback_ta: list[str] = field(default_factory=list)
    fallback_tanglish: list[str] = field(default_factory=list)
    has_data: bool = False
    has_indicators: bool = False
    legal_used: bool = False


def _add_citations(target: list[dict[str, Any]], seen: set[tuple], new_cits: list[dict[str, Any]], default_case: str) -> None:
    for c in new_cits:
        if not isinstance(c, dict):
            continue
        norm = {
            "case_id": c.get("case_id", default_case),
            "crime_number": c.get("crime_number"),
            "table": c.get("table", "analysis"),
            "file_name": c.get("file_name", "analysis_snapshot"),
            "source_row_or_page": c.get("source_row_or_page"),
            "record_id": c.get("record_id"),
        }
        key = (norm["case_id"], norm["table"], norm["file_name"], norm["source_row_or_page"], norm["record_id"])
        if key not in seen:
            seen.add(key)
            target.append(norm)


def execute_grounded_tools(
    db: Session,
    case: Case,
    owner_user_id: uuid.UUID,
    intent: IntentResult,
    raw_query: str,
) -> ToolBundle:
    """Run strictly deterministic Phase 4 analytics matching the classified intent."""
    bundle = ToolBundle()
    seen_cits: set[tuple] = set()
    case_id_s = str(case.id)

    intents = set(intent.intents)
    need_full = bool(intents & {"CASE_SUMMARY", "NEXT_STEPS", "LEGAL_GUIDANCE"})

    # For open-ended general questions (GENERAL_NO_MATCH), run a compact case overview
    # ONLY if this case already has parsed records; empty cases still refuse cleanly (FR-7.4).
    if "GENERAL_NO_MATCH" in intents and not need_full:
        from sqlalchemy import func, select
        from app.db.models import ParsedBankTxn, ParsedCAF, ParsedCDR, ParsedIPDR

        has_any_case_data = any(
            (db.execute(select(func.count(model.id)).where(model.case_id == case.id)).scalar() or 0) > 0
            for model in (ParsedCDR, ParsedIPDR, ParsedCAF, ParsedBankTxn)
        )
        if has_any_case_data:
            need_full = True

    cdr = None
    ipdr = None
    bank = None
    corr = None
    links: list[dict[str, Any]] = []

    if need_full or "CDR_ANALYSIS" in intents:
        cdr = analyze_cdr(db, case.id)
        bundle.tool_trace.append({"tool": "analyze_cdr", "records_considered": cdr["total_calls"]})
        if cdr["total_calls"] > 0:
            bundle.has_data = True
            bundle.has_indicators = True
            top_c = cdr["top_contacts"][0] if cdr["top_contacts"] else None
            bundle.evidence_facts["cdr"] = {
                "total_calls": cdr["total_calls"],
                "total_duration_sec": cdr["total_duration_sec"],
                "night_calls_count": cdr["night_calls_count"],
                "forwarded_calls_count": cdr["forwarded_calls_count"],
                "shared_imeis_count": len(cdr["shared_imeis"]),
                "top_contacts": cdr["top_contacts"][:5],
            }
            for c in cdr["top_contacts"][:3]:
                _add_citations(bundle.citations, seen_cits, c.get("citations", []), case_id_s)
            for si in cdr["shared_imeis"][:2]:
                _add_citations(bundle.citations, seen_cits, si.get("citations", []), case_id_s)
            top_txt = f"{top_c['number']} ({top_c['call_count']} calls)" if top_c else "none"
            bundle.fallback_en.append(
                f"CDR Summary: {cdr['total_calls']} calls ({cdr['total_duration_sec']}s total), "
                f"{cdr['night_calls_count']} odd-hour calls, {cdr['forwarded_calls_count']} forwarded, "
                f"{len(cdr['shared_imeis'])} shared IMEI indicator(s). Top contact: {top_txt}."
            )
            bundle.fallback_ta.append(
                f"CDR சுருக்கம்: {cdr['total_calls']} அழைப்புகள் ({cdr['total_duration_sec']} விநாடிகள்), "
                f"இரவு அழைப்புகள்: {cdr['night_calls_count']}, திருப்பிவிடப்பட்டவை: {cdr['forwarded_calls_count']}, "
                f"பகிரப்பட்ட IMEI: {len(cdr['shared_imeis'])}. முக்கிய தொடர்பு: {top_txt}."
            )
            bundle.fallback_tanglish.append(
                f"CDR Summary: motham {cdr['total_calls']} calls ({cdr['total_duration_sec']}s), "
                f"night calls {cdr['night_calls_count']}, forwarded {cdr['forwarded_calls_count']}, "
                f"shared IMEI {len(cdr['shared_imeis'])}. Top contact: {top_txt}."
            )

    if need_full or "IPDR_ANALYSIS" in intents:
        ipdr = analyze_ipdr(db, case.id)
        bundle.tool_trace.append({"tool": "analyze_ipdr", "records_considered": ipdr["total_sessions"]})
        if ipdr["total_sessions"] > 0:
            bundle.has_data = True
            bundle.has_indicators = True
            top_ip = ipdr["top_public_ips"][0] if ipdr["top_public_ips"] else None
            bundle.evidence_facts["ipdr"] = {
                "total_sessions": ipdr["total_sessions"],
                "total_volume_bytes": ipdr["total_volume_bytes"],
                "top_public_ips": ipdr["top_public_ips"][:5],
                "port_summary": ipdr["port_summary"][:6],
            }
            for p in ipdr["top_public_ips"][:3]:
                _add_citations(bundle.citations, seen_cits, p.get("citations", []), case_id_s)
            ip_txt = f"{top_ip['ip']} ({top_ip['sessions']} sessions)" if top_ip else "none"
            bundle.fallback_en.append(f"IPDR Summary: {ipdr['total_sessions']} session(s). Top public IP: {ip_txt}.")
            bundle.fallback_ta.append(f"IPDR சுருக்கம்: {ipdr['total_sessions']} அமர்வுகள். முக்கிய பொது IP: {ip_txt}.")
            bundle.fallback_tanglish.append(f"IPDR Summary: motham {ipdr['total_sessions']} sessions. Top public IP: {ip_txt}.")

    if need_full or "BANK_ANALYSIS" in intents:
        bank = analyze_bank(db, case.id)
        bundle.tool_trace.append({"tool": "analyze_bank", "records_considered": bank["total_transactions"]})
        if bank["total_transactions"] > 0:
            bundle.has_data = True
            bundle.has_indicators = True
            bundle.evidence_facts["bank"] = {
                "total_transactions": bank["total_transactions"],
                "total_credits": bank["total_credits"],
                "total_debits": bank["total_debits"],
                "net_flow": bank["net_flow"],
                "accounts_masked": bank["accounts_masked"],
                "rapid_passthrough_count": len(bank["rapid_passthrough_indicators"]),
                "round_amount_count": len(bank["round_amount_transfers"]),
            }
            for hv in bank["high_value_credits"][:2] + bank["high_value_debits"][:2]:
                if hv.get("citation"):
                    _add_citations(bundle.citations, seen_cits, [hv["citation"]], case_id_s)
            bundle.fallback_en.append(
                f"Bank Summary: {bank['total_transactions']} txns — Credits ₹{bank['total_credits']}, "
                f"Debits ₹{bank['total_debits']}, Net ₹{bank['net_flow']}. "
                f"Rapid pass-through indicators: {len(bank['rapid_passthrough_indicators'])}, "
                f"Round-amount transfers: {len(bank['round_amount_transfers'])}."
            )
            bundle.fallback_ta.append(
                f"வங்கி சுருக்கம்: {bank['total_transactions']} பரிவர்த்தனைகள் — வரவு ₹{bank['total_credits']}, "
                f"செலவு ₹{bank['total_debits']}, நிகர இருப்பு மாற்றம் ₹{bank['net_flow']}. "
                f"விரைவு வரவு-செலவு குறிகாட்டிகள்: {len(bank['rapid_passthrough_indicators'])}."
            )
            bundle.fallback_tanglish.append(
                f"Bank Summary: {bank['total_transactions']} txns — Credits ₹{bank['total_credits']}, "
                f"Debits ₹{bank['total_debits']}, Net ₹{bank['net_flow']}. "
                f"Rapid pass-through indicators: {len(bank['rapid_passthrough_indicators'])}."
            )

    if need_full:
        corr = correlate_within_case(db, case.id)
        bundle.tool_trace.append({
            "tool": "correlate_within_case",
            "cdr_caf_links": len(corr["cdr_caf_links"]),
            "cdr_bank_matches": len(corr["cdr_bank_matches"]),
        })
        if corr["cdr_caf_links"] or corr["cdr_bank_matches"]:
            bundle.has_data = True
            bundle.evidence_facts["correlation_counts"] = {
                "cdr_caf_links": len(corr["cdr_caf_links"]),
                "cdr_bank_matches": len(corr["cdr_bank_matches"]),
                "cdr_ipdr_matches": len(corr["cdr_ipdr_matches"]),
            }

    if "ENTITY_PROFILE" in intents and intent.extracted_identifier:
        prof = get_entity_profile(db, case.id, intent.extracted_identifier)
        hits = (
            prof["cdr_summary"]["total_calls"]
            + len(prof["caf_records"])
            + prof["ipdr_summary"]["total_sessions"]
            + len(prof["bank_mentions"])
        )
        bundle.tool_trace.append({"tool": "get_entity_profile", "hits": hits})
        if hits > 0:
            bundle.has_data = True
            bundle.has_indicators = True
            bundle.evidence_facts["entity_profile"] = prof
            for s in prof["cdr_summary"]["samples"][:3]:
                _add_citations(bundle.citations, seen_cits, [{"table": "parsed_cdr", "file_name": s["file_name"], "source_row_or_page": s["source_row"]}], case_id_s)
            for s in prof["caf_records"][:2]:
                _add_citations(bundle.citations, seen_cits, [{"table": "parsed_caf", "file_name": s["file_name"], "source_row_or_page": s["source_row_or_page"]}], case_id_s)
            bundle.fallback_en.append(
                f"Entity Profile ({intent.extracted_identifier}): {prof['cdr_summary']['total_calls']} CDR call(s), "
                f"{len(prof['caf_records'])} CAF record(s), {prof['ipdr_summary']['total_sessions']} IPDR session(s), "
                f"{len(prof['bank_mentions'])} bank mention(s)."
            )
            bundle.fallback_ta.append(
                f"எண்/அடையாள விவரம் ({intent.extracted_identifier}): {prof['cdr_summary']['total_calls']} CDR அழைப்புகள், "
                f"{len(prof['caf_records'])} CAF பதிவுகள், {prof['ipdr_summary']['total_sessions']} IPDR அமர்வுகள், "
                f"{len(prof['bank_mentions'])} வங்கிப் பதிவுகள்."
            )
            bundle.fallback_tanglish.append(
                f"Profile ({intent.extracted_identifier}): {prof['cdr_summary']['total_calls']} CDR calls, "
                f"{len(prof['caf_records'])} CAF records, {prof['ipdr_summary']['total_sessions']} IPDR sessions, "
                f"{len(prof['bank_mentions'])} bank mentions."
            )

    if need_full or "CROSS_CASE" in intents:
        # Strictly authorized IO scope (FR-2.4)
        recompute_cross_case_links(db, case, owner_user_id)
        links = fetch_cross_case_links_for_owner(db, case.id, owner_user_id)
        bundle.tool_trace.append({"tool": "cross_case_links", "links_found": len(links)})
        if links:
            bundle.has_data = True
            bundle.has_indicators = True
            bundle.evidence_facts["cross_case_links"] = [
                {
                    "entity_type": lk["entity_type"],
                    "display_value_masked": lk["display_value_masked"],
                    "linked_crime_number": lk["linked_crime_number"],
                    "match_basis": lk["match_basis"],
                }
                for lk in links[:8]
            ]
            for lk in links[:4]:
                _add_citations(bundle.citations, seen_cits, lk.get("provenance_json", [])[:3], case_id_s)
            link_desc = ", ".join(
                f"{lk['entity_type']} {lk['display_value_masked']} ↔ {lk['linked_crime_number']}"
                for lk in links[:5]
            )
            bundle.fallback_en.append(f"Cross-Case Links (your authorized cases): {len(links)} match(es) — {link_desc}.")
            bundle.fallback_ta.append(f"குறுக்கு-வழக்கு இணைப்புகள்: {len(links)} பொருத்தங்கள் — {link_desc}.")
            bundle.fallback_tanglish.append(f"Cross-case links (unga authorized cases): {len(links)} matches — {link_desc}.")

    if "NEXT_STEPS" in intents and bundle.has_data:
        steps = suggest_next_steps(cdr or {}, ipdr or {}, bank or {}, corr or {}, links)
        bundle.tool_trace.append({"tool": "suggest_next_steps", "steps_count": len(steps)})
        if steps:
            bundle.evidence_facts["next_steps"] = steps
            bundle.fallback_en.append("Suggested Next Steps:\n" + "\n".join(f"- {s['step']} ({s['triggering_finding']})" for s in steps))
            bundle.fallback_ta.append("பரிந்துரைக்கப்படும் அடுத்தகட்ட நடவடிக்கைகள்:\n" + "\n".join(f"- {s['step_ta']}" for s in steps))
            bundle.fallback_tanglish.append("Adutha investigative steps:\n" + "\n".join(f"- {s['step']}" for s in steps))

    # Legal guidance ONLY when explicitly requested (FR-10.1)
    if intent.allow_legal_guidance:
        provisions = match_legal_provisions(
            {"cdr": cdr or {}, "ipdr": ipdr or {}, "bank": bank or {}},
            links,
            topic=raw_query,
        )
        bundle.tool_trace.append({"tool": "legal_kb_lookup", "provisions_count": len(provisions)})
        bundle.legal_used = True
        bundle.has_data = True
        bundle.evidence_facts["legal_provisions"] = provisions
        for prov in provisions[:4]:
            _add_citations(bundle.citations, seen_cits, prov.get("citations", []), case_id_s)
        en_lines = [
            f"- {p['act']} {p['section']}" + (f" (equiv. {p['legacy_equivalent']})" if p['legacy_equivalent'] else "") + f": {p['title']} — Basis: {p['case_basis']}"
            for p in provisions
        ]
        ta_lines = [
            f"- {p['act']} {p['section']}: {p['description_ta']} — ஆதாரம்: {p['case_basis']}"
            for p in provisions
        ]
        bundle.fallback_en.append(get_advisory_banner("en") + "\n" + "\n".join(en_lines))
        bundle.fallback_ta.append(get_advisory_banner("ta") + "\n" + "\n".join(ta_lines))
        bundle.fallback_tanglish.append(get_advisory_banner("tanglish") + "\n" + "\n".join(en_lines))

    return bundle
