"""Offline curated Indian cybercrime legal reference KB (FR-10.1, FR-10.2).

Every provision is strictly marked advisory/reference guidance requiring verification
by the Investigating Officer and Legal Cell / Legal Advisor. Never auto-inserted unprompted.
"""

from __future__ import annotations

from typing import Any

ADVISORY_BANNER_EN = (
    "ADVISORY REFERENCE ONLY — Subject to verification by the Investigating Officer and "
    "Legal Cell / Legal Advisor. This system does not determine guilt or draft formal charges."
)
ADVISORY_BANNER_TA = (
    "ஆலோசனைக் குறிப்பு மட்டுமே — விசாரணை அதிகாரி மற்றும் சட்டப் பிரிவு / சட்ட ஆலோசகரின் சரிபார்ப்பிற்கு "
    "உட்பட்டது. இந்த அமைப்பு குற்றத்தைத் தீர்மானிக்காது."
)
ADVISORY_BANNER_TANGLISH = (
    "ADVISORY REFERENCE ONLY (ஆலோசனைக் குறிப்பு மட்டுமே) — Investigating Officer matrum Legal Cell "
    "verification-ku utpattadhu. Idhu guilt determination alla."
)

_VERIFICATION_NOTE = (
    "Advisory reference only — verify applicability against current statutes and Legal Cell opinion."
)

LEGAL_KB: list[dict[str, Any]] = [
    {
        "key": "it_66d",
        "act": "Information Technology Act, 2000",
        "section": "Section 66D",
        "legacy_equivalent": None,
        "title": "Cheating by personation using computer resource",
        "description": "Applies where cheating is alleged via impersonation over phones, phishing links, UPI, or online platforms.",
        "description_ta": "கணினி/கைபேசி/ஆன்லைன் வழியாக ஆள்மாறாட்டம் செய்து மோசடி செய்ததாகக் கூறப்படும் வழக்குகளில் பொருந்தும்.",
        "triggers": {"cdr", "bank", "phishing", "upi", "scam", "fraud", "impersonation"},
    },
    {
        "key": "it_66c",
        "act": "Information Technology Act, 2000",
        "section": "Section 66C",
        "legacy_equivalent": None,
        "title": "Identity theft",
        "description": "Relevant where unauthorized use of SIMs, KYC/ID credentials, passwords, or OTP/electronic signatures is indicated.",
        "description_ta": "SIM, KYC/அடையாள ஆவணம், கடவுச்சொல் அல்லது OTP தவறாகப் பயன்படுத்தப்பட்டதாகக் குறிப்பு உள்ள இடங்களில் பொருந்தும்.",
        "triggers": {"caf", "shared_imei", "identity", "otp", "kyc", "sim"},
    },
    {
        "key": "bns_318_4",
        "act": "Bharatiya Nyaya Sanhita (BNS), 2023",
        "section": "Section 318(4)",
        "legacy_equivalent": "IPC Section 420",
        "title": "Cheating and dishonestly inducing delivery of property",
        "description": "Relevant when case bank/call indicators point to inducement causing wrongful financial transfer.",
        "description_ta": "வங்கி/அழைப்பு பதிவுகளில் பணப் பரிமாற்றத்திற்கான ஏமாற்றுக் குறிப்புகள் காணப்படும் இடங்களில் பரிசீலிக்கலாம்.",
        "triggers": {"bank", "upi", "fraud", "cheating", "scam", "money", "round"},
    },
    {
        "key": "bns_319_2",
        "act": "Bharatiya Nyaya Sanhita (BNS), 2023",
        "section": "Section 319(2)",
        "legacy_equivalent": "IPC Section 419",
        "title": "Cheating by personation",
        "description": "Considered alongside IT Act 66D where impersonation (e.g., fake officer/bank staff) is alleged.",
        "description_ta": "போலி அதிகாரி/வங்கி ஊழியர் போன்ற ஆள்மாறாட்டம் கூறப்படும் வழக்குகளில் IT சட்டம் 66D உடன் பரிசீலிக்கலாம்.",
        "triggers": {"cdr", "impersonation", "phishing", "scam"},
    },
    {
        "key": "bnss_94",
        "act": "Bharatiya Nagarik Suraksha Sanhita (BNSS), 2023",
        "section": "Section 94",
        "legacy_equivalent": "CrPC Section 91",
        "title": "Summons to produce document or electronic record",
        "description": "Procedural basis for issuing notices to TSPs/ISPs/banks to obtain CDR, IPDR, CAF, and bank statements.",
        "description_ta": "தொலைத்தொடர்பு நிறுவனங்கள்/ISP/வங்கிகளிடமிருந்து CDR, IPDR, CAF மற்றும் வங்கி அறிக்கைகளைப் பெறுவதற்கான நடைமுறைப் பிரிவு.",
        "triggers": {"cdr", "ipdr", "caf", "bank", "notice", "always"},
    },
    {
        "key": "bnss_106",
        "act": "Bharatiya Nagarik Suraksha Sanhita (BNSS), 2023",
        "section": "Section 106",
        "legacy_equivalent": "CrPC Section 102",
        "title": "Power to seize certain property (incl. freezing bank accounts)",
        "description": "Procedural reference where rapid pass-through/suspect bank inflows warrant account freezing review.",
        "description_ta": "விரைவான வரவு-செலவு/சந்தேக வங்கிப் பரிவர்த்தனைகளில் கணக்கு முடக்கம் பரிசீலிக்கப்படும் இடங்களில் நடைமுறைக் குறிப்பு.",
        "triggers": {"passthrough", "bank", "freeze", "mule"},
    },
    {
        "key": "bsa_63",
        "act": "Bharatiya Sakshya Adhiniyam (BSA), 2023",
        "section": "Section 63",
        "legacy_equivalent": "IEA Section 65B",
        "title": "Admissibility of electronic records",
        "description": "Applies to preserving SHA-256 hashes and obtaining proper certification for CDR/IPDR/CAF/bank extracts.",
        "description_ta": "CDR/IPDR/CAF/வங்கி மின்னணுப் பதிவுகளுக்கு SHA-256 ஹேஷ் மற்றும் சான்றிதழ் பாதுகாப்பிற்கான சாட்சிய விதி.",
        "triggers": {"cdr", "ipdr", "caf", "bank", "hash", "evidence", "always"},
    },
    {
        "key": "pmla_3",
        "act": "Prevention of Money Laundering Act (PMLA), 2002",
        "section": "Section 3",
        "legacy_equivalent": None,
        "title": "Offence of money laundering (indicator reference)",
        "description": "Advisory indicator only when rapid layering / mule pass-through transfers appear across linked accounts.",
        "description_ta": "இணைக்கப்பட்ட கணக்குகளில் விரைவான பணச் சுழற்சி (layering/mule pass-through) காணப்படும் இடங்களில் ஆலோசனைக் குறிப்பு மட்டுமே.",
        "triggers": {"passthrough", "mule", "cross_case_bank", "laundering"},
    },
]


def get_advisory_banner(language: str) -> str:
    if language == "ta":
        return ADVISORY_BANNER_TA
    if language == "tanglish":
        return ADVISORY_BANNER_TANGLISH
    return ADVISORY_BANNER_EN


def match_legal_provisions(
    analysis_summary: dict[str, Any] | None,
    cross_case_links: list[dict[str, Any]] | None = None,
    topic: str | None = None,
) -> list[dict[str, Any]]:
    """Return case-grounded advisory legal references tied to concrete case indicators/citations."""
    active_tags: set[str] = {"always"}
    basis_map: dict[str, tuple[str, list[dict[str, Any]]]] = {}

    if topic:
        t_low = topic.lower()
        for kw in ("upi", "phishing", "scam", "fraud", "impersonation", "kyc", "otp", "sim", "mule", "laundering", "freeze", "notice", "cheating", "bank", "cdr", "ipdr", "caf"):
            if kw in t_low:
                active_tags.add(kw)

    summary = analysis_summary or {}
    cdr = summary.get("cdr") or {}
    ipdr = summary.get("ipdr") or {}
    bank = summary.get("bank") or {}

    if cdr.get("total_calls", 0) > 0:
        active_tags.add("cdr")
        top_cits = (cdr.get("top_contacts") or [{}])[0].get("citations", [])[:2]
        basis_map["cdr"] = (f"{cdr['total_calls']} parsed CDR call record(s).", top_cits)
    if cdr.get("shared_imeis"):
        active_tags.add("shared_imei")
        basis_map["shared_imei"] = (
            f"{len(cdr['shared_imeis'])} shared IMEI indicator(s) across multiple numbers.",
            cdr["shared_imeis"][0].get("citations", [])[:2],
        )
    if ipdr.get("total_sessions", 0) > 0:
        active_tags.add("ipdr")
        top_ip_cits = (ipdr.get("top_public_ips") or [{}])[0].get("citations", [])[:2]
        basis_map["ipdr"] = (f"{ipdr['total_sessions']} parsed IPDR session(s).", top_ip_cits)
    if bank.get("total_transactions", 0) > 0:
        active_tags.add("bank")
        hv_cit = (bank.get("high_value_credits") or [{}])[0].get("citation")
        basis_map["bank"] = (
            f"{bank['total_transactions']} bank transaction(s) totaling ₹{bank.get('total_credits', '0.00')} CR / ₹{bank.get('total_debits', '0.00')} DR.",
            [hv_cit] if hv_cit else [],
        )
    if bank.get("rapid_passthrough_indicators"):
        active_tags.add("passthrough")
        pt = bank["rapid_passthrough_indicators"][0]
        basis_map["passthrough"] = (
            f"{len(bank['rapid_passthrough_indicators'])} rapid credit→debit pass-through indicator(s).",
            [pt["credit_citation"], pt["debit_citation"]],
        )
    if any(lk.get("entity_type") == "BANK_ACCOUNT_BIDX" for lk in (cross_case_links or [])):
        active_tags.add("cross_case_bank")
        bk = next(lk for lk in cross_case_links if lk.get("entity_type") == "BANK_ACCOUNT_BIDX")
        basis_map["cross_case_bank"] = (
            f"Shared masked bank account ({bk.get('display_value_masked')}) across authorized cases.",
            bk.get("provenance_json", [])[:2],
        )

    matched: list[dict[str, Any]] = []
    for entry in LEGAL_KB:
        overlap = entry["triggers"] & active_tags
        if not overlap:
            continue
        # Pick best concrete case basis if available
        basis_text = "General procedural/evidentiary reference for cybercrime case handling."
        cits: list[dict[str, Any]] = []
        for tag in ("passthrough", "shared_imei", "cross_case_bank", "bank", "cdr", "ipdr"):
            if tag in overlap and tag in basis_map:
                basis_text, cits = basis_map[tag]
                break
        matched.append({
            "act": entry["act"],
            "section": entry["section"],
            "legacy_equivalent": entry["legacy_equivalent"],
            "title": entry["title"],
            "description": entry["description"],
            "description_ta": entry["description_ta"],
            "case_basis": basis_text,
            "citations": cits,
            "verification_note": _VERIFICATION_NOTE,
        })

    return matched
