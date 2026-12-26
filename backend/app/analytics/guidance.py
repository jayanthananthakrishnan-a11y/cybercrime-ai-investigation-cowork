"""Deterministic gap-based 'What Next?' investigative lead suggestions (FR-9.1, FR-9.2)."""

from __future__ import annotations

from typing import Any


def suggest_next_steps(
    cdr: dict[str, Any],
    ipdr: dict[str, Any],
    bank: dict[str, Any],
    correlation: dict[str, Any],
    cross_case_links: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    steps: list[dict[str, Any]] = []

    known_caf_phones = {item["phone_number"] for item in correlation.get("cdr_caf_links", [])}
    missing_caf_contacts = [
        c for c in cdr.get("top_contacts", [])[:5]
        if c["number"] not in known_caf_phones and c["call_count"] >= 2
    ]
    if missing_caf_contacts:
        top_c = missing_caf_contacts[0]
        steps.append({
            "step": f"Request CAF/KYC and CDR details for frequent contact {top_c['number']}.",
            "step_ta": f"அடிக்கடி தொடர்பு கொண்ட எண் {top_c['number']} க்கான CAF/KYC மற்றும் CDR விவரங்களைக் கோரவும்.",
            "triggering_finding": f"Appears in {top_c['call_count']} calls ({top_c['total_duration_sec']}s) with no matching CAF record in this case.",
            "citations": top_c.get("citations", []),
        })

    if cdr.get("forwarded_calls_count", 0) > 0:
        sample = cdr.get("forwarded_samples", [{}])[0]
        steps.append({
            "step": "Verify call-forwarding destination numbers and request operator forwarding logs.",
            "step_ta": "அழைப்பு திருப்பிவிடப்பட்ட (call-forwarded) எண்களின் விவரங்களை தொலைத்தொடர்பு நிறுவனத்திடம் கோரவும்.",
            "triggering_finding": f"Detected {cdr['forwarded_calls_count']} call-forwarding indicator(s) in CDR.",
            "citations": [sample["citation"]] if sample.get("citation") else [],
        })

    if cdr.get("shared_imeis"):
        si = cdr["shared_imeis"][0]
        steps.append({
            "step": f"Verify handset IMEI {si['imei']} across telecom operators for linked SIM activations.",
            "step_ta": f"கைபேசி IMEI {si['imei']} உடன் இணைக்கப்பட்ட அனைத்து SIM பதிவுகளையும் சரிபார்க்கவும்.",
            "triggering_finding": f"IMEI observed with {si['distinct_numbers_count']} distinct numbers.",
            "citations": si.get("citations", []),
        })

    if bank.get("rapid_passthrough_indicators"):
        pt = bank["rapid_passthrough_indicators"][0]
        steps.append({
            "step": "Request beneficiary KYC and account-freeze notice (where warranted) for rapid pass-through outflow.",
            "step_ta": "விரைவான வரவு-செலவு (pass-through) கணக்கின் பெறுநர் KYC விவரங்களைக் கோரி வங்கியுடன் சரிபார்க்கவும்.",
            "triggering_finding": f"Credit of ₹{pt['credit_amount']} followed by debit of ₹{pt['debit_amount']} within {pt['minutes_apart']} min ({pt['account_no_masked']}).",
            "citations": [pt["credit_citation"], pt["debit_citation"]],
        })

    if ipdr.get("top_public_ips"):
        top_ip = ipdr["top_public_ips"][0]
        steps.append({
            "step": f"Request ISP NAT subscriber logs for recurring public IP {top_ip['ip']}.",
            "step_ta": f"அடிக்கடி காணப்படும் பொது IP {top_ip['ip']} க்கான ISP NAT பதிவுகளைக் கோரவும்.",
            "triggering_finding": f"Observed across {top_ip['sessions']} IPDR session(s).",
            "citations": top_ip.get("citations", []),
        })

    if cross_case_links:
        first = cross_case_links[0]
        steps.append({
            "step": f"Coordinate with linked case {first.get('linked_crime_number') or first['linked_case_id']} regarding shared {first['entity_type']} ({first['display_value_masked']}).",
            "step_ta": f"பகிரப்பட்ட {first['entity_type']} ({first['display_value_masked']}) குறித்து இணைக்கப்பட்ட வழக்கு {first.get('linked_crime_number') or ''} உடன் ஒருங்கிணைக்கவும்.",
            "triggering_finding": f"Exact match ({first['match_basis']}) found across your authorized cases.",
            "citations": first.get("provenance_json", [])[:4],
        })

    return steps
