"""Backend-enforced grounding, refusal, indicator-only, and legal-gate verifier (FR-7.4, FR-8.6, FR-10.1, FR-10.2, FR-15.5)."""

from __future__ import annotations

import json
import re
from typing import Any

from app.ai.legal_kb import get_advisory_banner

_UNSOLICITED_LEGAL_RE = re.compile(
    r"\b(?:BNS|IPC|BNSS|CrPC|BSA|IEA|PMLA|IT\s*Act)\s*(?:Section|Sec\.?)?\s*\d+[A-Z]?(?:\(\d+\))?",
    re.I,
)
_PHONE_RE = re.compile(r"\b([6-9]\d{9})\b")

_REFUSAL_TEXT = {
    "en": "I do not have matching parsed records in this case to answer that question. Please scan and parse relevant evidence files first, or ask about available CDR/IPDR/CAF/Bank records.",
    "ta": "இந்தக் கேள்விக்குப் பதிலளிக்கத் தேவையான பதிவுகள் இந்த வழக்கில் கிடைக்கவில்லை. முதலில் ஆதாரக் கோப்புகளை ஸ்கேன் செய்து பகுப்பாய்வு செய்யவும்.",
    "tanglish": "Indha kelvikku answer panna case-la matching parsed records illa. First evidence files-ah scan & parse pannunga, illa available CDR/IPDR/CAF/Bank data pathi kelunga.",
}

_INDICATOR_NOTE = {
    "en": "Note: These findings are investigative indicators for IO verification only — not conclusions of guilt.",
    "ta": "குறிப்பு: இவை விசாரணை அதிகாரியின் சரிபார்ப்பிற்கான குறிகாட்டிகள் மட்டுமே — குற்ற முடிவுகள் அல்ல.",
    "tanglish": "Note: Indha findings ellam IO verification-ku indicators mattum dhaan — conclusions of guilt alla.",
}


def verify_and_finalize_response(
    draft_text: str,
    *,
    language: str,
    has_data: bool,
    has_indicators: bool,
    allow_legal_guidance: bool,
    legal_used: bool,
    evidence_facts: dict[str, Any],
) -> tuple[str, dict[str, bool]]:
    """Enforce non-negotiable spec guardrails independent of UI or LLM compliance."""
    flags = {
        "refusal": False,
        "advisory_legal": False,
        "indicator_only": False,
        "fabricated_phone_stripped": False,
        "unsolicited_legal_stripped": False,
    }

    if not has_data:
        flags["refusal"] = True
        return _REFUSAL_TEXT.get(language, _REFUSAL_TEXT["en"]), flags

    text = (draft_text or "").strip()

    # FR-10.1: Block unsolicited legal section citations if legal guidance was NOT requested
    if not allow_legal_guidance and _UNSOLICITED_LEGAL_RE.search(text):
        text = _UNSOLICITED_LEGAL_RE.sub("[legal reference omitted — ask explicitly for legal guidance]", text)
        flags["unsolicited_legal_stripped"] = True

    # FR-7.4: Strip any 10-digit phone number not present in the grounded tool evidence bundle
    facts_blob = json.dumps(evidence_facts, ensure_ascii=False)
    allowed_phones = set(_PHONE_RE.findall(facts_blob))
    for found_phone in set(_PHONE_RE.findall(text)):
        if found_phone not in allowed_phones:
            text = text.replace(found_phone, "[unverified number removed]")
            flags["fabricated_phone_stripped"] = True

    # FR-10.2: Guarantee advisory banner when legal guidance IS returned
    if legal_used:
        flags["advisory_legal"] = True
        banner = get_advisory_banner(language)
        if "ADVISORY" not in text.upper() and "ஆலோசனை" not in text:
            text = f"{banner}\n\n{text}"

    # FR-8.6: Guarantee indicator-only framing on investigative findings
    if has_indicators:
        flags["indicator_only"] = True
        if "not conclusions of guilt" not in text.lower() and "குற்ற முடிவுகள் அல்ல" not in text and "guilt alla" not in text.lower():
            note = _INDICATOR_NOTE.get(language, _INDICATOR_NOTE["en"])
            text = f"{text}\n\n{note}"

    return text, flags
