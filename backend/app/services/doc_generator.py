"""Template-based document generation with sequential versioning, SHA-256 hashing,
strict output-folder isolation, and FR-4.3 Report vs Letter/Email Draft rules (FR-4.3, FR-4.4, FR-12.1–12.6)."""

from __future__ import annotations

import hashlib
import html
import re
import shutil
import subprocess
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from docx import Document as DocxDocument
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from app.ai.legal_kb import get_advisory_banner, match_legal_provisions
from app.analytics.correlator import correlate_within_case
from app.analytics.frequency import analyze_bank, analyze_cdr, analyze_ipdr
from app.analytics.guidance import suggest_next_steps
from app.db.models import Case, CaseAnalysisSnapshot, CaseFile, GeneratedDocument, User
from app.services.audit import get_active_model_version, record_event
from app.services.cross_case import fetch_cross_case_links_for_owner
from app.services.integrity import is_within_root

EXACT_REPORT_DISCLAIMER = "This document is a processed extract. Original files are preserved unaltered."
_TAMIL_REPORT_DISCLAIMER = "இந்த ஆவணம் செயலாக்கப்பட்ட பிரித்தெடுப்பாகும். மூலக் கோப்புகள் மாற்றமின்றி பாதுகாக்கப்படுகின்றன."
_DRAFT_WATERMARK = "DRAFT FOR INVESTIGATING OFFICER REVIEW — VERIFY BEFORE OFFICIAL DISPATCH."
_DRAFT_WATERMARK_TA = "விசாரணை அதிகாரியின் சரிபார்ப்பிற்கான வரைவு — அதிகாரப்பூர்வ அனுப்புதலுக்கு முன் சரிபார்க்கவும்."
_TAMIL_FONT_NAME = "Nirmala UI"
_PLACEHOLDER_RE = re.compile(r"\{\{\s*([a-zA-Z0-9_]+)\s*\}\}")

_LOCAL_CHROMIUM_PATHS = (
    Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
    Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
    Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
)


BUILTIN_TEMPLATES: dict[str, dict[str, Any]] = {
    "case_summary_report": {
        "template_key": "case_summary_report",
        "name": "Case Summary Report",
        "name_ta": "வழக்கு சுருக்க அறிக்கை",
        "doc_kind": "REPORT",
        "description": "Structured overview with evidence inventory, source SHA-256 hashes, deterministic counts, and key indicators.",
        "placeholders_json": [],
    },
    "evidence_integrity_log": {
        "template_key": "evidence_integrity_log",
        "name": "Evidence Integrity & Hash Log",
        "name_ta": "ஆதார ஒருமைப்பாடு மற்றும் ஹேஷ் பதிவு",
        "doc_kind": "REPORT",
        "description": "Read-only evidence folder inventory listing file sizes, statuses, record types, and raw-byte SHA-256 hashes.",
        "placeholders_json": [],
    },
    "technical_analysis_report": {
        "template_key": "technical_analysis_report",
        "name": "Technical Analysis Findings Report",
        "name_ta": "தொழில்நுட்ப பகுப்பாய்வு அறிக்கை",
        "doc_kind": "REPORT",
        "description": "Deterministic CDR/IPDR/Bank findings, correlations, cross-case links, next-step leads, and optional advisory legal references.",
        "placeholders_json": [],
    },
    "telecom_notice_letter": {
        "template_key": "telecom_notice_letter",
        "name": "Official Notice Draft to Telecom Operator",
        "name_ta": "தொலைத்தொடர்பு நிறுவன நோட்டீஸ் வரைவு",
        "doc_kind": "LETTER",
        "description": "Draft notice requesting CDR/CAF/IPDR records (omits internal hashes & report disclaimer per FR-4.3).",
        "placeholders_json": ["recipient_operator", "target_number"],
    },
    "bank_request_email_draft": {
        "template_key": "bank_request_email_draft",
        "name": "Bank Information Request Email Draft",
        "name_ta": "வங்கி விவரக் கோரிக்கை மின்னஞ்சல் வரைவு",
        "doc_kind": "EMAIL_DRAFT",
        "description": "Plain-text email draft for official channel dispatch — never sent automatically (FR-12.5, FR-4.3).",
        "placeholders_json": ["recipient_bank", "account_reference"],
    },
}


def list_builtin_templates() -> list[dict[str, Any]]:
    return list(BUILTIN_TEMPLATES.values())


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _safe_filename(template_key: str, version: int, fmt: str) -> str:
    safe_key = re.sub(r"[^a-zA-Z0-9_\-]", "_", template_key)
    stamp = _utcnow().strftime("%Y%m%d_%H%M%S")
    return f"{safe_key}_v{version}_{stamp}.{fmt.lower()}"


def _build_sections(
    db: Session,
    case: Case,
    user: User,
    template: dict[str, Any],
    language: str,
    include_legal_refs: bool,
    extra_fields: dict[str, str],
) -> tuple[str, list[tuple[str, list[str]]], list[dict[str, Any]]]:
    """Assemble strictly grounded document sections obeying FR-4.3 & FR-12.3 rules."""
    doc_kind = template["doc_kind"]
    tkey = template["template_key"]
    now_iso = _utcnow().strftime("%Y-%m-%d %H:%M:%S UTC")

    # Validate required template placeholders (FR-12.3: never leave unfilled placeholders)
    missing = [
        p for p in template.get("placeholders_json", [])
        if not (extra_fields.get(p) or "").strip()
    ]
    if missing:
        raise ValueError(f"Missing mandatory template field(s): {', '.join(missing)}")

    files = list(
        db.execute(
            select(CaseFile).where(CaseFile.case_id == case.id).order_by(CaseFile.relative_path.asc())
        ).scalars().all()
    )
    source_hashes = [
        {"file_name": f.relative_path, "sha256": f.sha256_hash or "UNREADABLE", "size_bytes": f.file_size_bytes, "status": f.status}
        for f in files
    ]

    title = template["name_ta"] if language == "ta" and template.get("name_ta") else template["name"]
    is_ta = language == "ta"
    sections: list[tuple[str, list[str]]] = []

    if doc_kind == "REPORT":
        # FR-4.3 REPORT: case number, source file names + SHA-256 hashes, user, timestamp, exact disclaimer
        if is_ta:
            sections.append(("ஆவண விவரம் (Document Metadata)", [
                f"வழக்கு எண் (Case Number): {case.crime_number}",
                f"காவல் நிலையம் / மாவட்டம்: {case.station} / {case.district}",
                f"வழக்கு நிலை: {case.status}",
                f"உருவாக்கியவர்: {user.full_name} ({user.username})",
                f"நேர முத்திரை: {now_iso}",
                f"அறிவிப்பு: {_DRAFT_WATERMARK_TA}",
            ]))
        else:
            sections.append(("Document Metadata", [
                f"Case Number: {case.crime_number}",
                f"Station / District: {case.station} / {case.district}",
                f"Case Status: {case.status}",
                f"Generated By: {user.full_name} ({user.username})",
                f"Timestamp: {now_iso}",
                f"Notice: {_DRAFT_WATERMARK}",
            ]))

        if tkey == "evidence_integrity_log":
            if is_ta:
                file_lines = [
                    f"- {f.relative_path} | வகை: {f.detected_file_kind} | பதிவு: {f.confirmed_record_type or f.detected_record_type} | நிலை: {f.status} | அளவு: {f.file_size_bytes or 0} B | SHA-256: {f.sha256_hash or 'N/A'}"
                    for f in files
                ] or ["கோப்புகள் இன்னும் ஸ்கேன் செய்யப்படவில்லை."]
                sections.append(("ஆதார ஒருமைப்பாடு மற்றும் மூல பைட் SHA-256 ஹேஷ் பதிவு", file_lines))
            else:
                file_lines = [
                    f"- {f.relative_path} | Kind: {f.detected_file_kind} | Type: {f.confirmed_record_type or f.detected_record_type} | Status: {f.status} | Size: {f.file_size_bytes or 0} B | SHA-256: {f.sha256_hash or 'N/A'}"
                    for f in files
                ] or ["No files scanned yet."]
                sections.append(("Evidence Integrity Inventory & Raw-Byte SHA-256 Hashes", file_lines))
        else:
            cdr = analyze_cdr(db, case.id)
            ipdr = analyze_ipdr(db, case.id)
            bank = analyze_bank(db, case.id)
            corr = correlate_within_case(db, case.id)
            links = fetch_cross_case_links_for_owner(db, case.id, user.id)
            steps = suggest_next_steps(cdr, ipdr, bank, corr, links)

            if is_ta:
                sections.append(("துல்லியமான பதிவுச் சுருக்கம் (Deterministic Summary)", [
                    f"CDR அழைப்புகள்: {cdr['total_calls']} (இரவு: {cdr['night_calls_count']}, திருப்பிவிடப்பட்டவை: {cdr['forwarded_calls_count']}, பகிரப்பட்ட IMEI: {len(cdr['shared_imeis'])})",
                    f"IPDR அமர்வுகள்: {ipdr['total_sessions']} (மொத்த அளவு: {ipdr['total_volume_bytes']} பைட்டுகள், தனித்துவ பொது IP: {len(ipdr['top_public_ips'])})",
                    f"வங்கிப் பரிவர்த்தனைகள்: {bank['total_transactions']} (வரவு: INR {bank['total_credits']}, செலவு: INR {bank['total_debits']}, நிகரம்: INR {bank['net_flow']})",
                    f"விரைவான வரவு-செலவு குறிகாட்டிகள்: {len(bank['rapid_passthrough_indicators'])} | முழுத் தொகை பரிமாற்றங்கள்: {len(bank['round_amount_transfers'])}",
                    f"அங்கீகரிக்கப்பட்ட குறுக்கு-வழக்கு இணைப்புகள்: {len(links)}",
                    "குறிகாட்டி அறிவிப்பு: இவை விசாரணை அதிகாரியின் சரிபார்ப்பிற்கான குறிகாட்டிகள் மட்டுமே — குற்ற முடிவுகள் அல்ல (FR-8.6).",
                ]))
            else:
                sections.append(("Deterministic Record Summary", [
                    f"CDR Calls: {cdr['total_calls']} (Night: {cdr['night_calls_count']}, Forwarded: {cdr['forwarded_calls_count']}, Shared IMEIs: {len(cdr['shared_imeis'])})",
                    f"IPDR Sessions: {ipdr['total_sessions']} (Total Volume: {ipdr['total_volume_bytes']} bytes, Unique Public IPs: {len(ipdr['top_public_ips'])})",
                    f"Bank Transactions: {bank['total_transactions']} (Credits: INR {bank['total_credits']}, Debits: INR {bank['total_debits']}, Net: INR {bank['net_flow']})",
                    f"Rapid Pass-Through Indicators: {len(bank['rapid_passthrough_indicators'])} | Round-Amount Transfers: {len(bank['round_amount_transfers'])}",
                    f"Authorized Cross-Case Links: {len(links)}",
                    "Indicator Notice: Findings are investigative indicators for IO verification only — not conclusions of guilt (FR-8.6).",
                ]))

            if tkey == "technical_analysis_report":
                if is_ta:
                    contact_lines = [
                        f"- {c['number']}: {c['call_count']} அழைப்புகள் ({c['total_duration_sec']} வி.) [OUT:{c['outgoing']} IN:{c['incoming']} CF:{c['forwarded']}]"
                        for c in cdr["top_contacts"][:8]
                    ] or ["CDR தொடர்புப் பதிவுகள் இல்லை."]
                    sections.append(("முக்கிய CDR தொடர்புகள் (ஆதார மேற்கோளுடன்)", contact_lines))
                    if links:
                        sections.append(("அங்கீகரிக்கப்பட்ட குறுக்கு-வழக்கு இணைப்புகள் (மறைக்கப்பட்டவை)", [
                            f"- {lk['entity_type']} {lk['display_value_masked']} <-> {lk.get('linked_crime_number') or lk['linked_case_id']} ({lk['match_basis']}, பொருத்தங்கள்: {lk['case_occurrence_count']}/{lk['linked_case_occurrence_count']})"
                            for lk in links
                        ]))
                    if steps:
                        sections.append(("பரிந்துரைக்கப்படும் அடுத்தகட்ட விசாரணை நடவடிக்கைகள் (FR-9.1)", [
                            f"- {s['step_ta']} | அடிப்படை: {s['triggering_finding']}" for s in steps
                        ]))
                else:
                    contact_lines = [
                        f"- {c['number']}: {c['call_count']} calls ({c['total_duration_sec']}s) [OUT:{c['outgoing']} IN:{c['incoming']} CF:{c['forwarded']}]"
                        for c in cdr["top_contacts"][:8]
                    ] or ["No CDR contacts parsed."]
                    sections.append(("Top CDR Contacts (with Provenance)", contact_lines))
                    if links:
                        sections.append(("Authorized Cross-Case Entity Links (Masked)", [
                            f"- {lk['entity_type']} {lk['display_value_masked']} <-> {lk.get('linked_crime_number') or lk['linked_case_id']} ({lk['match_basis']}, hits: {lk['case_occurrence_count']}/{lk['linked_case_occurrence_count']})"
                            for lk in links
                        ]))
                    if steps:
                        sections.append(("Suggested Next Investigative Steps (FR-9.1)", [
                            f"- {s['step']} | Basis: {s['triggering_finding']}" for s in steps
                        ]))

            # Source File Names & SHA-256 Hashes (mandatory for REPORT per FR-4.3)
            if is_ta:
                sections.append(("மூலக் கோப்புகள் மற்றும் SHA-256 ஹேஷ் மதிப்புகள்", [
                    f"- {sh['file_name']} | SHA-256: {sh['sha256']}" for sh in source_hashes
                ] or ["மூலக் கோப்புகள் எதுவும் பதிவு செய்யப்படவில்லை."]))
            else:
                sections.append(("Source Files & SHA-256 Hashes", [
                    f"- {sh['file_name']} | SHA-256: {sh['sha256']}" for sh in source_hashes
                ] or ["No source files registered."]))

            if include_legal_refs:
                snap = db.execute(
                    select(CaseAnalysisSnapshot)
                    .where(CaseAnalysisSnapshot.case_id == case.id)
                    .order_by(desc(CaseAnalysisSnapshot.computed_at))
                    .limit(1)
                ).scalar_one_or_none()
                provs = match_legal_provisions(snap.summary_json if snap else None, links)
                if is_ta:
                    sections.append(("சட்ட ஆலோசனைக் குறிப்புகள் (சரிபார்ப்பு அவசியம் — FR-10.2)", [
                        get_advisory_banner(language),
                        *[
                            f"- {p['act']} {p['section']}" + (f" (முந்தையது: {p['legacy_equivalent']})" if p["legacy_equivalent"] else "") + f": {p['description_ta']} | அடிப்படை: {p['case_basis']}"
                            for p in provs
                        ],
                    ]))
                else:
                    sections.append(("Advisory Legal Reference (Verification Required — FR-10.2)", [
                        get_advisory_banner(language),
                        *[
                            f"- {p['act']} {p['section']}" + (f" (Legacy: {p['legacy_equivalent']})" if p["legacy_equivalent"] else "") + f": {p['title']} | Basis: {p['case_basis']}"
                            for p in provs
                        ],
                    ]))

        # Exact mandatory English disclaimer kept verbatim for REPORT (FR-4.3) alongside Tamil when language='ta'
        if is_ta:
            sections.append(("ஒருமைப்பாட்டு பொறுப்புத்துறப்பு (Integrity Disclaimer)", [
                _TAMIL_REPORT_DISCLAIMER,
                EXACT_REPORT_DISCLAIMER,
            ]))
        else:
            sections.append(("Integrity Disclaimer", [EXACT_REPORT_DISCLAIMER]))
        return title, sections, source_hashes

    # FR-4.3 LETTER / EMAIL_DRAFT:
    # Include case number, generating user, timestamp — MUST NOT include source file names, hashes, or report disclaimer!
    if tkey == "telecom_notice_letter":
        op = extra_fields["recipient_operator"].strip()
        num = extra_fields["target_number"].strip()
        if is_ta:
            sections.append(("அதிகாரப்பூர்வ நோட்டீஸ் வரைவு", [
                f"வழக்கு எண்: {case.crime_number}",
                f"தயாரித்தவர்: {user.full_name} ({user.username})",
                f"தேதி: {now_iso}",
                f"பெறுநர்: நோடல் அதிகாரி, {op}",
                f"பொருள்: எண் {num} க்கான CDR/CAF/IPDR பதிவுகள் கோரிக்கை — குற்ற எண் {case.crime_number} ({case.station})",
                f"நிலை: {_DRAFT_WATERMARK_TA}",
            ]))
            sections.append(("கடித உள்ளடக்கம்", [
                f"ஐயா/அம்மா, {case.station}, {case.district} காவல் நிலையத்தில் பதிவு செய்யப்பட்ட குற்ற எண் {case.crime_number} சைபர் குற்ற விசாரணை தொடர்பாக, "
                f"கைபேசி எண் {num} க்கான சான்றளிக்கப்பட்ட CDR, CAF/KYC மற்றும் தொடர்புடைய IPDR பதிவுகளை வழங்குமாறு கேட்டுக்கொள்ளப்படுகிறது.",
                "சான்றளிக்கப்பட்ட பதிலை அதிகாரப்பூர்வ காவல்துறை வழிமுறைகள் மூலம் அனுப்புமாறு கோரப்படுகிறது.",
            ]))
        else:
            sections.append(("Official Notice Draft", [
                f"Case Number: {case.crime_number}",
                f"Prepared By: {user.full_name} ({user.username})",
                f"Date: {now_iso}",
                f"To: Nodal Officer, {op}",
                f"Subject: Request for subscriber/call/IP records regarding {num} — Crime No. {case.crime_number} ({case.station})",
                f"Status: {_DRAFT_WATERMARK}",
            ]))
            sections.append(("Body", [
                f"Sir/Madam, in connection with ongoing cybercrime investigation Crime No. {case.crime_number} registered at {case.station}, {case.district}, "
                f"you are requested to furnish certified CDR, CAF/KYC, and relevant IPDR logs for mobile number {num} for official investigative verification.",
                "Please submit the certified response through official law enforcement channels.",
            ]))
    else:  # bank_request_email_draft
        bank_name = extra_fields["recipient_bank"].strip()
        acct_ref = extra_fields["account_reference"].strip()
        if is_ta:
            sections.append(("மின்னஞ்சல் வரைவு (தானாக அனுப்பப்படாது — FR-12.5)", [
                f"பெறுநர்: நோடல் அதிகாரி — {bank_name}",
                f"பொருள்: அதிகாரப்பூர்வ கோரிக்கை — கணக்கு விவரம் / அறிக்கை ({acct_ref}) — குற்ற எண் {case.crime_number}",
                f"வழக்கு எண்: {case.crime_number}",
                f"தயாரித்தவர்: {user.full_name} ({user.username})",
                f"தேதி: {now_iso}",
                f"நிலை: {_DRAFT_WATERMARK_TA}",
            ]))
            sections.append(("செய்தி", [
                f"மதிப்பிற்குரிய நோடல் அதிகாரி ({bank_name}),",
                f"குற்ற எண் {case.crime_number} ({case.station}, {case.district}) விசாரணை தொடர்பாக, கணக்குக் குறிப்பு {acct_ref} க்கான KYC, முழுப் பரிவர்த்தனை அறிக்கை மற்றும் இணைக்கப்பட்ட பெறுநர் விவரங்களை வழங்குமாறு கோரப்படுகிறது.",
                "குறிப்பு: இது அதிகாரப்பூர்வ காவல்துறை மின்னஞ்சல் வழியாக அனுப்புவதற்காக உள்ளூரில் தயாரிக்கப்பட்ட சாதாரண உரை வரைவு மட்டுமே.",
            ]))
        else:
            sections.append(("Email Draft (NOT SENT AUTOMATICALLY — FR-12.5)", [
                f"To: Nodal Officer — {bank_name}",
                f"Subject: Official Request — Account Details / Statement ({acct_ref}) — Crime No. {case.crime_number}",
                f"Case Number: {case.crime_number}",
                f"Prepared By: {user.full_name} ({user.username})",
                f"Date: {now_iso}",
                f"Status: {_DRAFT_WATERMARK}",
            ]))
            sections.append(("Message", [
                f"Dear Nodal Officer ({bank_name}),",
                f"With reference to Crime No. {case.crime_number} ({case.station}, {case.district}), kindly provide KYC, complete transaction statement, "
                f"and linked beneficiary details for account reference {acct_ref}.",
                "Note: This is a plain-text draft prepared locally for dispatch through official police email channels only.",
            ]))

    # Ensure zero leftover placeholders (FR-12.3)
    for _hdr, lines in sections:
        for line in lines:
            if _PLACEHOLDER_RE.search(line):
                raise ValueError("Unfilled template placeholder detected; refusing to finalize document (FR-12.3).")

    # Return empty source_hashes for LETTER / EMAIL_DRAFT per FR-4.3
    return title, sections, []


def _render_txt(title: str, sections: list[tuple[str, list[str]]]) -> bytes:
    lines = [title, "=" * len(title), ""]
    for heading, body_lines in sections:
        lines.append(heading)
        lines.append("-" * len(heading))
        lines.extend(body_lines)
        lines.append("")
    return "\n".join(lines).encode("utf-8")


def _apply_complex_script_font(rpr_parent, font_name: str = _TAMIL_FONT_NAME) -> None:
    """Explicitly assign w:ascii, w:hAnsi, w:eastAsia, and w:cs font for clean Tamil rendering in Word/LibreOffice."""
    rpr = rpr_parent.find(qn("w:rPr"))
    if rpr is None:
        rpr = OxmlElement("w:rPr")
        rpr_parent.append(rpr)
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.insert(0, rfonts)
    for attr in ("w:ascii", "w:hAnsi", "w:eastAsia", "w:cs"):
        rfonts.set(qn(attr), font_name)


def _render_docx(title: str, sections: list[tuple[str, list[str]]], out_path: Path) -> None:
    doc = DocxDocument()
    for style_name in ("Normal", "Title", "Heading 1", "Heading 2"):
        try:
            style = doc.styles[style_name]
            style.font.name = _TAMIL_FONT_NAME
            _apply_complex_script_font(style.element, _TAMIL_FONT_NAME)
        except KeyError:
            pass

    h0 = doc.add_heading(title, level=0)
    for run in h0.runs:
        run.font.name = _TAMIL_FONT_NAME
        _apply_complex_script_font(run._r, _TAMIL_FONT_NAME)

    for heading, body_lines in sections:
        h1 = doc.add_heading(heading, level=1)
        for run in h1.runs:
            run.font.name = _TAMIL_FONT_NAME
            _apply_complex_script_font(run._r, _TAMIL_FONT_NAME)
        for line in body_lines:
            p = doc.add_paragraph(line)
            for run in p.runs:
                run.font.name = _TAMIL_FONT_NAME
                _apply_complex_script_font(run._r, _TAMIL_FONT_NAME)
    doc.save(str(out_path))


def _render_html(title: str, sections: list[tuple[str, list[str]]]) -> str:
    parts = [
        "<!doctype html><html><head><meta charset='utf-8'>",
        "<style>",
        "@page { size: A4; margin: 16mm; }",
        "body { font-family: 'Nirmala UI', 'Noto Sans Tamil', 'Inter', Arial, sans-serif; color: #0f172a; font-size: 10pt; line-height: 1.5; margin: 0; }",
        "h1 { color: #0B1F3A; border-bottom: 2px solid #0B1F3A; padding-bottom: 6px; font-size: 15pt; }",
        "h2 { color: #132B4C; font-size: 11.5pt; margin-top: 14px; border-bottom: 1px solid #cbd5e1; padding-bottom: 3px; }",
        "p { margin: 4px 0; white-space: pre-wrap; word-break: break-word; }",
        ".meta { background: #f8fafc; padding: 8px 10px; border: 1px solid #e2e8f0; border-radius: 4px; }",
        "</style></head><body>",
        f"<h1>{html.escape(title)}</h1>",
    ]
    for heading, body_lines in sections:
        parts.append(f"<h2>{html.escape(heading)}</h2><div class='meta'>")
        for line in body_lines:
            parts.append(f"<p>{html.escape(line)}</p>")
        parts.append("</div>")
    parts.append("</body></html>")
    return "".join(parts)


def _find_local_chromium() -> str | None:
    for candidate in _LOCAL_CHROMIUM_PATHS:
        if candidate.exists():
            return str(candidate)
    for name in ("msedge", "chrome", "chromium"):
        found = shutil.which(name)
        if found:
            return found
    return None


def _render_pdf_with_edge(html_content: str, out_path: Path, browser_exe: str) -> bool:
    """Render PDF strictly offline via local Edge/Chrome headless Chromium (full HarfBuzz Tamil shaping)."""
    with tempfile.TemporaryDirectory(prefix="tnp_pdf_") as td:
        html_file = Path(td) / "report.html"
        profile_dir = Path(td) / "profile"
        html_file.write_text(html_content, encoding="utf-8")
        cmd = [
            browser_exe,
            "--headless=new",
            "--disable-gpu",
            "--no-first-run",
            "--disable-sync",
            "--disable-extensions",
            "--disable-background-networking",
            f"--user-data-dir={profile_dir}",
            "--no-pdf-header-footer",
            f"--print-to-pdf={out_path}",
            html_file.resolve().as_uri(),
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, timeout=45, check=False)
            return proc.returncode == 0 and out_path.exists() and out_path.stat().st_size > 200
        except Exception:
            return False


def _render_pdf_offline(title: str, sections: list[tuple[str, list[str]]], out_path: Path) -> None:
    """Offline PDF renderer preferring local Chromium/Edge (proper Tamil HarfBuzz shaping), fallback to PyMuPDF."""
    html_content = _render_html(title, sections)
    browser_exe = _find_local_chromium()
    if browser_exe and _render_pdf_with_edge(html_content, out_path, browser_exe):
        return

    import pymupdf

    story = pymupdf.Story(html=html_content)
    writer = pymupdf.DocumentWriter(str(out_path))
    mediabox = pymupdf.paper_rect("a4")
    where = mediabox + (36, 36, -36, -36)
    more = 1
    while more:
        dev = writer.begin_page(mediabox)
        more, _ = story.place(where)
        story.draw(dev)
        writer.end_page()
    writer.close()


def render_document_html_for_record(
    db: Session,
    case: Case,
    user: User,
    doc_record: GeneratedDocument,
) -> str:
    """Return standalone styled HTML for Electron Chromium printToPDF (crisp HarfBuzz Tamil shaping)."""
    tpl = BUILTIN_TEMPLATES.get(doc_record.template_key)
    if tpl is None:
        raise KeyError(f"Unknown template_key '{doc_record.template_key}'.")
    # Provide non-empty placeholders when reconstructing already-validated LETTER/EMAIL_DRAFT HTML
    extra = {p: "See generated record" for p in tpl.get("placeholders_json", [])}
    title, sections, _hashes = _build_sections(
        db,
        case,
        user,
        tpl,
        doc_record.language,
        doc_record.include_legal_refs,
        extra,
    )
    return _render_html(title, sections)


def generate_case_document(
    db: Session,
    case: Case,
    user: User,
    *,
    template_key: str,
    file_format: str,
    language: str = "en",
    include_legal_refs: bool = False,
    extra_fields: dict[str, str] | None = None,
) -> GeneratedDocument:
    """Generate a new sequential versioned document strictly inside `case.output_folder_path`."""
    tpl = BUILTIN_TEMPLATES.get(template_key)
    if tpl is None:
        raise KeyError(f"Unknown template_key '{template_key}'.")

    fmt = file_format.upper()
    if fmt not in {"DOCX", "PDF", "TXT"}:
        raise ValueError("file_format must be DOCX, PDF, or TXT.")

    out_dir = Path(case.output_folder_path).resolve()
    if case.evidence_folder_path:
        ev_dir = Path(case.evidence_folder_path).resolve()
        if is_within_root(out_dir, ev_dir) or is_within_root(ev_dir, out_dir):
            raise RuntimeError("Output folder overlaps evidence folder; refusing write (FR-12.6).")
    out_dir.mkdir(parents=True, exist_ok=True)

    title, sections, source_hashes = _build_sections(
        db, case, user, tpl, language, include_legal_refs, extra_fields or {}
    )

    # Sequential non-overwriting version number (FR-4.4)
    current_max = db.execute(
        select(func.coalesce(func.max(GeneratedDocument.version), 0)).where(
            GeneratedDocument.case_id == case.id,
            GeneratedDocument.template_key == template_key,
            GeneratedDocument.file_format == fmt,
        )
    ).scalar() or 0
    next_version = int(current_max) + 1

    filename = _safe_filename(template_key, next_version, fmt)
    target_path = (out_dir / filename).resolve()
    if not is_within_root(target_path, out_dir):
        raise RuntimeError("Generated document path escaped system output directory.")

    if fmt == "TXT":
        target_path.write_bytes(_render_txt(title, sections))
    elif fmt == "DOCX":
        _render_docx(title, sections, target_path)
    else:
        _render_pdf_offline(title, sections, target_path)

    file_size = target_path.stat().st_size
    digest = _sha256_file(target_path)
    model_ver = get_active_model_version(db)

    record = GeneratedDocument(
        case_id=case.id,
        owner_user_id=user.id,
        template_key=template_key,
        title=title,
        doc_kind=tpl["doc_kind"],
        file_format=fmt,
        language=language,
        version=next_version,
        output_path=str(target_path),
        file_name=filename,
        file_size_bytes=file_size,
        sha256_hash=digest,
        source_file_hashes_json=source_hashes,
        include_legal_refs=include_legal_refs if tpl["doc_kind"] == "REPORT" else False,
        model_version=model_ver,
        generated_by_username=user.username,
    )
    db.add(record)
    case.last_activity_at = _utcnow()

    # Zero-PII audit log entry (FR-4.4, FR-13.1, FR-15.9)
    record_event(
        db,
        "DOCUMENT_GENERATED",
        user=user,
        case_id=case.id,
        source_file_ref=filename,
        model_version=model_ver,
        details={
            "template_key": template_key,
            "doc_kind": tpl["doc_kind"],
            "file_format": fmt,
            "version": next_version,
            "sha256": digest,
            "file_size_bytes": file_size,
        },
        commit=False,
    )
    db.commit()
    db.refresh(record)
    return record
