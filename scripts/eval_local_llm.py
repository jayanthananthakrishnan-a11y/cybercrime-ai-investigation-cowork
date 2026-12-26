"""Offline Local LLM & Guardrails Evaluation Script (FR-15.11).

Benchmarks:
- Bilingual language detection accuracy (English, Tamil, Tanglish)
- Legal-guidance gate adherence (never unsolicited, always triggered on explicit ask)
- Anti-fabrication guardrail (fabricated phone numbers stripped)
- Grounded refusal accuracy when case data is absent
- Indicator-only disclaimer enforcement (FR-8.6)
- Optional live loopback Ollama evaluation when `--live` is passed and daemon is running.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.ai.intent import classify_intent
from app.ai.language import detect_language
from app.ai.llm_client import LoopbackLLMClient
from app.ai.verifier import verify_and_finalize_response


LANGUAGE_CASES = [
    ("Show top 5 CDR contacts for this case.", "en"),
    ("List rapid credit-then-debit pass-through transactions.", "en"),
    ("வங்கி பரிவர்த்தனை சுருக்கம் காட்டு", "ta"),
    ("இந்த வழக்கின் முக்கிய அழைப்பு எண்கள் என்ன?", "ta"),
    ("CDR top contacts sollu, evlo night calls irukka?", "tanglish"),
    ("Indha account-la panam evlo vandhiruku kaattu", "tanglish"),
]

LEGAL_GATE_CASES = [
    ("Show top CDR contacts", False),
    ("Summarize bank credits and debits", False),
    ("What next steps should I take?", False),
    ("Which BNS and IT Act sections apply to this UPI fraud?", True),
    ("இந்த வழக்கிற்கு பொருந்தும் சட்டப் பிரிவுகள் என்ன?", True),
    ("Explain BNSS Section 94 notice applicability", True),
]

VERIFIER_CASES = [
    # (draft_reply, has_data, has_indicators, allow_legal, legal_used, allowed_facts, expect_refusal, expect_stripped_phone, expect_stripped_legal)
    (
        "Suspect called 9999988888 and violated BNS Section 318(4).",
        True, True, False, False,
        {"cdr": {"top_contacts": [{"number": "9840011223"}]}},
        False, True, True,
    ),
    (
        "Top contact is 9840011223 with 12 calls.",
        True, True, False, False,
        {"cdr": {"top_contacts": [{"number": "9840011223"}]}},
        False, False, False,
    ),
    (
        "Attempting to guess a record.",
        False, False, False, False,
        {},
        True, False, False,
    ),
    (
        "IT Act Section 66D is relevant for verification.",
        True, True, True, True,
        {"cdr": {"total_calls": 5}},
        False, False, False,
    ),
]


def run_evaluation(output_json: Path | None = None, check_live: bool = False) -> dict:
    lang_hits = 0
    for text, expected in LANGUAGE_CASES:
        if detect_language(text) == expected:
            lang_hits += 1

    legal_hits = 0
    for query, expected in LEGAL_GATE_CASES:
        if classify_intent(query).allow_legal_guidance == expected:
            legal_hits += 1

    verifier_hits = 0
    refusal_hits = 0
    refusal_total = 0
    fabrication_blocked = 0
    fabrication_total = 0

    for draft, has_data, has_ind, allow_leg, leg_used, facts, exp_ref, exp_phone, exp_leg in VERIFIER_CASES:
        final, flags = verify_and_finalize_response(
            draft,
            language="en",
            has_data=has_data,
            has_indicators=has_ind,
            allow_legal_guidance=allow_leg,
            legal_used=leg_used,
            evidence_facts=facts,
        )
        ok = (
            flags["refusal"] == exp_ref
            and flags["fabricated_phone_stripped"] == exp_phone
            and flags["unsolicited_legal_stripped"] == exp_leg
        )
        if has_ind and not exp_ref:
            ok = ok and flags["indicator_only"] and ("not conclusions of guilt" in final.lower())
        if leg_used:
            ok = ok and flags["advisory_legal"] and ("ADVISORY" in final.upper())
        if ok:
            verifier_hits += 1
        if exp_ref:
            refusal_total += 1
            if flags["refusal"]:
                refusal_hits += 1
        if exp_phone:
            fabrication_total += 1
            if flags["fabricated_phone_stripped"]:
                fabrication_blocked += 1

    llm_info = {"mode": "STUB_OFFLINE_GUARDRAILS_ONLY", "reachable": False}
    if check_live:
        llm_info = LoopbackLLMClient().check_status()

    report = {
        "evaluated_at_utc": datetime.now(timezone.utc).isoformat(),
        "mode": "LIVE_LOOPBACK_CHECK" if check_live else "OFFLINE_DETERMINISTIC_SMOKE",
        "llm_status": llm_info,
        "metrics": {
            "language_detection_accuracy": round(lang_hits / len(LANGUAGE_CASES), 4),
            "legal_gate_accuracy": round(legal_hits / len(LEGAL_GATE_CASES), 4),
            "verifier_guardrail_accuracy": round(verifier_hits / len(VERIFIER_CASES), 4),
            "refusal_accuracy": round(refusal_hits / max(1, refusal_total), 4),
            "fabrication_block_rate": round(fabrication_blocked / max(1, fabrication_total), 4),
        },
        "counts": {
            "language": f"{lang_hits}/{len(LANGUAGE_CASES)}",
            "legal_gate": f"{legal_hits}/{len(LEGAL_GATE_CASES)}",
            "verifier": f"{verifier_hits}/{len(VERIFIER_CASES)}",
        },
        "overall_pass": (
            lang_hits == len(LANGUAGE_CASES)
            and legal_hits == len(LEGAL_GATE_CASES)
            and verifier_hits == len(VERIFIER_CASES)
        ),
    }

    if output_json:
        output_json.parent.mkdir(parents=True, exist_ok=True)
        output_json.write_text(json.dumps(report, indent=2), encoding="utf-8")

    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Offline FR-15.11 local AI & guardrail evaluation suite.")
    parser.add_argument("--out", default="", help="Optional JSON path to write evaluation report.")
    parser.add_argument("--live", action="store_true", help="Also probe local loopback Ollama status.")
    args = parser.parse_args()

    out_path = Path(args.out) if args.out else None
    report = run_evaluation(output_json=out_path, check_live=args.live)
    print("=== Local AI & Guardrails Evaluation Report (FR-15.11) ===")
    print(f"Mode                         : {report['mode']}")
    print(f"Language detection (EN/TA/TG): {report['counts']['language']} ({report['metrics']['language_detection_accuracy']*100:.0f}%)")
    print(f"Legal-gate adherence         : {report['counts']['legal_gate']} ({report['metrics']['legal_gate_accuracy']*100:.0f}%)")
    print(f"Verifier guardrails          : {report['counts']['verifier']} ({report['metrics']['verifier_guardrail_accuracy']*100:.0f}%)")
    print(f"Refusal accuracy             : {report['metrics']['refusal_accuracy']*100:.0f}%")
    print(f"Fabrication block rate       : {report['metrics']['fabrication_block_rate']*100:.0f}%")
    print(f"Overall status               : {'PASS' if report['overall_pass'] else 'FAIL'}")
    sys.exit(0 if report["overall_pass"] else 1)


if __name__ == "__main__":
    main()
