"""Lightweight offline Tamil / English / Tanglish language detector (FR-7.2)."""

from __future__ import annotations

import re
from typing import Literal

DetectedLang = Literal["en", "ta", "tanglish"]

_TAMIL_SCRIPT_RE = re.compile(r"[\u0B80-\u0BFF]")

# Common romanized Tamil (Tanglish) words used by Tamil Nadu investigators
_TANGLISH_TOKENS = frozenset(
    {
        "enaku",
        "enakku",
        "sollu",
        "sollunga",
        "yaaru",
        "yaar",
        "enna",
        "eppo",
        "eppadi",
        "evlo",
        "evvalavu",
        "panam",
        "vangi",
        "azhaippu",
        "thodarbu",
        "adutha",
        "sattam",
        "pirivu",
        "vazhakku",
        "irukka",
        "iruku",
        "kaattu",
        "kudu",
        "paaru",
        "pannanga",
        "pannirukaanga",
        "panna",
        "indha",
        "andha",
        "veru",
        "motha",
        "surukkam",
        "kanakku",
        "intha",
    }
)


def detect_language(text: str, explicit_mode: str = "AUTO") -> DetectedLang:
    mode = (explicit_mode or "AUTO").strip()
    if mode in {"en", "ta", "tanglish"}:
        return mode  # type: ignore[return-value]

    cleaned = (text or "").strip()
    if not cleaned:
        return "en"

    tamil_chars = len(_TAMIL_SCRIPT_RE.findall(cleaned))
    latin_chars = len(re.findall(r"[A-Za-z]", cleaned))
    if tamil_chars > 0:
        # Mixed Tamil + Latin words -> Tanglish/mixed response; pure/mostly Tamil -> Tamil
        if latin_chars > tamil_chars * 2.5:
            return "tanglish"
        return "ta"

    words = {w.lower() for w in re.findall(r"[A-Za-z]+", cleaned)}
    if len(words & _TANGLISH_TOKENS) >= 1:
        return "tanglish"

    return "en"
