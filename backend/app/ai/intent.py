"""Deterministic bilingual intent router & explicit legal-guidance gate (FR-7.5, FR-9.1, FR-10.1)."""

from __future__ import annotations

import re
from dataclasses import dataclass

_PHONE_RE = re.compile(r"(?:\+91[\s\-]?)?\b([6-9]\d{9})\b")
_IMEI_RE = re.compile(r"\b(\d{14,16})\b")
_IPV4_RE = re.compile(r"\b(\d{1,3}(?:\.\d{1,3}){3})\b")

_LEGAL_RE = re.compile(
    r"\b(?:bns|ipc|it\s*act|bsa|bnss|crpc|iea|pmla|trai|section|sec\.?|65b|66[a-f]?|420|419|318|319|legal|law|provision|charges|offence|offense|act|sattam|pirivu)\b"
    r"|சட்ட|பிரிவு",
    re.I,
)
_NEXT_STEPS_RE = re.compile(
    r"what\s+next|next\s+step|further\s+step|lead|gaps?|suggest|recommend|adutha|enna\s+seyya|அடுத்த|வழிகாட்டு|என்ன\s+செய்ய",
    re.I,
)
_CROSS_CASE_RE = re.compile(
    r"cross[\s\-]*case|other\s+case|linked\s+case|same\s+(?:phone|imei|ip|account)|veru\s+vazhakku|மற்ற\s+வழக்கு|குறுக்கு",
    re.I,
)
_BANK_RE = re.compile(
    r"\b(?:bank|upi|credit|debit|txn|transaction|mule|pass[\s\-]*through|round\s+amount|balance|neft|imps|rtgs|account|panam|vangi|kanakku)\b"
    r"|வங்கி|பணம்|பரிவர்த்தனை|வரவு|செலவு",
    re.I,
)
_IPDR_RE = re.compile(
    r"\b(?:ipdr|public\s*ip|dst\s*ip|src\s*ip|port|session|nat|ip\s+address|internet|isp)\b"
    r"|ஐபி|இணைய",
    re.I,
)
_CDR_RE = re.compile(
    r"\b(?:cdr|call|calls|contact|top\s+contact|night|odd[\s\-]*hour|forward|imei|imsi|tower|duration|burst|busy|busiest|azhaippu|thodarbu)\b"
    r"|அழைப்பு|தொடர்பு|இரவு|கோபுரம்",
    re.I,
)
_SUMMARY_RE = re.compile(
    r"\b(?:summary|overview|summarize|summarise|report|all\s+evidence|insights?|key\s+findings?|findings?|takeaways?|highlights?|explain|lay\s*man|plain\s+english|simple\s+terms|what\s+is\s+happening|what\s+did\s+we\s+find|what\s+are\s+we\s+doing|tell\s+me\s+about\s+this\s+case|surukkam|vilakkam)\b"
    r"|சுருக்கம்|மொத்த|விவரம்|விளக்கு|முக்கிய",
    re.I,
)


@dataclass(frozen=True)
class IntentResult:
    intents: list[str]
    allow_legal_guidance: bool
    extracted_identifier: str | None


def classify_intent(query: str) -> IntentResult:
    text = (query or "").strip()
    intents: list[str] = []

    allow_legal = bool(_LEGAL_RE.search(text))
    if allow_legal:
        intents.append("LEGAL_GUIDANCE")

    identifier: str | None = None
    m_imei = _IMEI_RE.search(text)
    m_ip = _IPV4_RE.search(text)
    m_phone = _PHONE_RE.search(text)
    if m_imei:
        identifier = m_imei.group(1)
    elif m_ip:
        identifier = m_ip.group(1)
    elif m_phone:
        identifier = m_phone.group(1)

    if identifier:
        intents.append("ENTITY_PROFILE")
    if _NEXT_STEPS_RE.search(text):
        intents.append("NEXT_STEPS")
    if _CROSS_CASE_RE.search(text):
        intents.append("CROSS_CASE")
    if _BANK_RE.search(text):
        intents.append("BANK_ANALYSIS")
    if _IPDR_RE.search(text):
        intents.append("IPDR_ANALYSIS")
    if _CDR_RE.search(text):
        intents.append("CDR_ANALYSIS")
    if _SUMMARY_RE.search(text) or not intents:
        if _SUMMARY_RE.search(text):
            intents.append("CASE_SUMMARY")

    if not intents:
        intents.append("GENERAL_NO_MATCH")

    return IntentResult(
        intents=intents,
        allow_legal_guidance=allow_legal,
        extracted_identifier=identifier,
    )
