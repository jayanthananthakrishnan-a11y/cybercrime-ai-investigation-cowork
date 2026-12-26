"""Deterministic single-case analytics for CDR, IPDR, and Bank records (FR-8.2, FR-8.4, FR-8.5, FR-8.6)."""

from __future__ import annotations

import math
import statistics
import uuid
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import CaseFile, ParsedBankTxn, ParsedCDR, ParsedIPDR

IST = timezone(timedelta(hours=5, minutes=30))

_PORT_PROTOCOLS = {
    21: "FTP",
    22: "SSH",
    25: "SMTP",
    53: "DNS",
    80: "HTTP",
    110: "POP3",
    143: "IMAP",
    443: "HTTPS",
    465: "SMTPS",
    587: "SMTP-Sub",
    993: "IMAPS",
    1935: "RTMP",
    3306: "MySQL",
    3389: "RDP",
    5222: "Messaging/XMPP",
    8080: "Alt-HTTP",
    8443: "Alt-HTTPS",
}


def _cit(table: str, file_name: str, row_or_page: int, record_id: int) -> dict[str, Any]:
    return {
        "table": table,
        "file_name": file_name,
        "source_row_or_page": row_or_page,
        "record_id": record_id,
    }


def _is_night_hour(dt_utc: datetime, night_start: int, night_end: int) -> bool:
    hr = dt_utc.astimezone(IST).hour
    if night_start > night_end:
        return hr >= night_start or hr < night_end
    return night_start <= hr < night_end


def analyze_cdr(
    db: Session,
    case_id: uuid.UUID,
    *,
    night_start_hour: int = 22,
    night_end_hour: int = 5,
    top_n: int = 10,
) -> dict[str, Any]:
    rows = db.execute(
        select(ParsedCDR, CaseFile.file_name)
        .join(CaseFile, CaseFile.id == ParsedCDR.case_file_id)
        .where(ParsedCDR.case_id == case_id)
        .order_by(ParsedCDR.call_datetime.asc().nullslast(), ParsedCDR.id.asc())
    ).all()

    if not rows:
        return {
            "total_calls": 0,
            "total_duration_sec": 0,
            "unique_numbers": 0,
            "repeat_contacts_count": 0,
            "unique_once_contacts_count": 0,
            "night_calls_count": 0,
            "forwarded_calls_count": 0,
            "top_contacts": [],
            "busiest_days": [],
            "daily_first_last": [],
            "shared_imeis": [],
            "shared_imsis": [],
            "timeline_bursts": [],
            "odd_hour_samples": [],
            "forwarded_samples": [],
        }

    # Determine dominant/target number heuristic (highest degree appearance)
    num_counts: Counter[str] = Counter()
    for r, _fn in rows:
        num_counts[r.calling_number] += 1
        num_counts[r.called_number] += 1

    pair_stats: dict[str, dict[str, Any]] = {}
    day_counts: Counter[str] = Counter()
    day_durations: Counter[str] = Counter()
    day_first_last: dict[str, dict[str, Any]] = {}
    hour_buckets: dict[str, list[tuple[ParsedCDR, str]]] = defaultdict(list)
    imei_numbers: dict[str, dict[str, Any]] = defaultdict(lambda: {"numbers": set(), "count": 0, "citations": []})
    imsi_numbers: dict[str, dict[str, Any]] = defaultdict(lambda: {"numbers": set(), "count": 0, "citations": []})

    total_duration = 0
    night_samples: list[dict[str, Any]] = []
    night_count = 0
    fwd_samples: list[dict[str, Any]] = []
    fwd_count = 0

    for r, fn in rows:
        total_duration += r.duration_sec or 0
        cit = _cit("parsed_cdr", fn, r.source_row, r.id)

        for num in {r.calling_number, r.called_number}:
            st = pair_stats.setdefault(
                num,
                {
                    "number": num,
                    "call_count": 0,
                    "outgoing": 0,
                    "incoming": 0,
                    "forwarded": 0,
                    "total_duration_sec": 0,
                    "first_seen": None,
                    "last_seen": None,
                    "citations": [],
                },
            )
            st["call_count"] += 1
            st["total_duration_sec"] += r.duration_sec or 0
            if num == r.calling_number:
                st["outgoing"] += 1
            if num == r.called_number:
                st["incoming"] += 1
            if r.is_call_forwarded:
                st["forwarded"] += 1
            if r.call_datetime:
                iso = r.call_datetime.astimezone(IST).isoformat()
                if st["first_seen"] is None or iso < st["first_seen"]:
                    st["first_seen"] = iso
                if st["last_seen"] is None or iso > st["last_seen"]:
                    st["last_seen"] = iso
            if len(st["citations"]) < 3:
                st["citations"].append(cit)

        if r.call_datetime:
            ist_dt = r.call_datetime.astimezone(IST)
            day_key = ist_dt.strftime("%Y-%m-%d")
            day_counts[day_key] += 1
            day_durations[day_key] += r.duration_sec or 0
            hour_buckets[ist_dt.strftime("%Y-%m-%d %H:00")].append((r, fn))

            fl = day_first_last.get(day_key)
            rec_brief = {
                "time_ist": ist_dt.isoformat(),
                "calling_number": r.calling_number,
                "called_number": r.called_number,
                "duration_sec": r.duration_sec,
                "citation": cit,
            }
            if fl is None:
                day_first_last[day_key] = {"date": day_key, "first_call": rec_brief, "last_call": rec_brief}
            else:
                if ist_dt.isoformat() < fl["first_call"]["time_ist"]:
                    fl["first_call"] = rec_brief
                if ist_dt.isoformat() > fl["last_call"]["time_ist"]:
                    fl["last_call"] = rec_brief

            if _is_night_hour(r.call_datetime, night_start_hour, night_end_hour):
                night_count += 1
                if len(night_samples) < 10:
                    night_samples.append({
                        "calling_number": r.calling_number,
                        "called_number": r.called_number,
                        "time_ist": ist_dt.isoformat(),
                        "duration_sec": r.duration_sec,
                        "tower_location": r.tower_location,
                        "citation": cit,
                    })

        if r.is_call_forwarded:
            fwd_count += 1
            if len(fwd_samples) < 10:
                fwd_samples.append({
                    "calling_number": r.calling_number,
                    "called_number": r.called_number,
                    "call_datetime": r.call_datetime.astimezone(IST).isoformat() if r.call_datetime else r.raw_datetime,
                    "call_type": r.call_type,
                    "citation": cit,
                })

        if r.imei:
            entry = imei_numbers[r.imei]
            entry["numbers"].add(r.calling_number)
            entry["numbers"].add(r.called_number)
            entry["count"] += 1
            if len(entry["citations"]) < 4:
                entry["citations"].append(cit)

        if r.imsi:
            entry = imsi_numbers[r.imsi]
            entry["numbers"].add(r.calling_number)
            entry["count"] += 1
            if len(entry["citations"]) < 4:
                entry["citations"].append(cit)

    sorted_contacts = sorted(pair_stats.values(), key=lambda x: (-x["call_count"], -x["total_duration_sec"]))
    repeat_contacts = sum(1 for c in sorted_contacts if c["call_count"] > 1)
    once_contacts = sum(1 for c in sorted_contacts if c["call_count"] == 1)

    busiest_days = [
        {"date": d, "call_count": cnt, "total_duration_sec": day_durations[d]}
        for d, cnt in day_counts.most_common(10)
    ]

    shared_imeis = [
        {
            "imei": imei,
            "distinct_numbers_count": len(info["numbers"]),
            "numbers": sorted(info["numbers"])[:15],
            "cdr_rows_count": info["count"],
            "citations": info["citations"],
        }
        for imei, info in imei_numbers.items()
        if len(info["numbers"]) > 2  # A single call pairs A+B; >2 distinct numbers signals shared handset/switch
    ]
    shared_imeis.sort(key=lambda x: (-x["distinct_numbers_count"], -x["cdr_rows_count"]))

    shared_imsis = [
        {
            "imsi": imsi,
            "distinct_numbers_count": len(info["numbers"]),
            "numbers": sorted(info["numbers"])[:15],
            "cdr_rows_count": info["count"],
            "citations": info["citations"],
        }
        for imsi, info in imsi_numbers.items()
        if len(info["numbers"]) > 1
    ]
    shared_imsis.sort(key=lambda x: (-x["distinct_numbers_count"], -x["cdr_rows_count"]))

    # Timeline bursts (hourly buckets exceeding mean + 2*std, minimum 3 calls)
    burst_counts = [len(v) for v in hour_buckets.values()]
    bursts: list[dict[str, Any]] = []
    if len(burst_counts) >= 2:
        mean_c = statistics.mean(burst_counts)
        stdev_c = statistics.pstdev(burst_counts)
        threshold = max(3.0, mean_c + 2.0 * stdev_c)
        for hour_key, items in hour_buckets.items():
            if len(items) >= threshold:
                bursts.append({
                    "hour_ist": hour_key,
                    "call_count": len(items),
                    "baseline_mean": round(mean_c, 2),
                    "threshold": round(threshold, 2),
                    "citations": [_cit("parsed_cdr", fn, r.source_row, r.id) for r, fn in items[:4]],
                })
        bursts.sort(key=lambda x: -x["call_count"])

    return {
        "total_calls": len(rows),
        "total_duration_sec": total_duration,
        "unique_numbers": len(num_counts),
        "repeat_contacts_count": repeat_contacts,
        "unique_once_contacts_count": once_contacts,
        "night_window_ist": f"{night_start_hour:02d}:00–{night_end_hour:02d}:00",
        "night_calls_count": night_count,
        "forwarded_calls_count": fwd_count,
        "top_contacts": sorted_contacts[:top_n],
        "busiest_days": busiest_days,
        "daily_first_last": [day_first_last[d] for d in sorted(day_first_last.keys())][:30],
        "shared_imeis": shared_imeis[:10],
        "shared_imsis": shared_imsis[:10],
        "timeline_bursts": bursts[:10],
        "odd_hour_samples": night_samples,
        "forwarded_samples": fwd_samples,
    }


def analyze_ipdr(
    db: Session,
    case_id: uuid.UUID,
    *,
    night_start_hour: int = 22,
    night_end_hour: int = 5,
    top_n: int = 10,
) -> dict[str, Any]:
    rows = db.execute(
        select(ParsedIPDR, CaseFile.file_name)
        .join(CaseFile, CaseFile.id == ParsedIPDR.case_file_id)
        .where(ParsedIPDR.case_id == case_id)
        .order_by(ParsedIPDR.session_start.asc().nullslast(), ParsedIPDR.id.asc())
    ).all()

    if not rows:
        return {
            "total_sessions": 0,
            "total_volume_bytes": 0,
            "earliest_session_ist": None,
            "latest_session_ist": None,
            "night_sessions_count": 0,
            "top_public_ips": [],
            "top_dst_ips": [],
            "port_summary": [],
        }

    pub_stats: dict[str, dict[str, Any]] = {}
    dst_stats: dict[str, dict[str, Any]] = {}
    port_counts: Counter[int] = Counter()
    total_bytes = 0
    night_sessions = 0
    earliest: datetime | None = None
    latest: datetime | None = None

    for r, fn in rows:
        cit = _cit("parsed_ipdr", fn, r.source_row, r.id)
        vol = int(r.data_volume_bytes or 0)
        total_bytes += vol

        if r.session_start:
            if earliest is None or r.session_start < earliest:
                earliest = r.session_start
            if latest is None or r.session_start > latest:
                latest = r.session_start
            if _is_night_hour(r.session_start, night_start_hour, night_end_hour):
                night_sessions += 1

        if r.public_ip:
            ip = str(r.public_ip)
            st = pub_stats.setdefault(ip, {"ip": ip, "sessions": 0, "volume_bytes": 0, "citations": []})
            st["sessions"] += 1
            st["volume_bytes"] += vol
            if len(st["citations"]) < 3:
                st["citations"].append(cit)

        if r.dst_ip:
            ip = str(r.dst_ip)
            st = dst_stats.setdefault(ip, {"ip": ip, "sessions": 0, "volume_bytes": 0, "citations": []})
            st["sessions"] += 1
            st["volume_bytes"] += vol
            if len(st["citations"]) < 3:
                st["citations"].append(cit)

        if r.dst_port is not None:
            port_counts[r.dst_port] += 1

    return {
        "total_sessions": len(rows),
        "total_volume_bytes": total_bytes,
        "earliest_session_ist": earliest.astimezone(IST).isoformat() if earliest else None,
        "latest_session_ist": latest.astimezone(IST).isoformat() if latest else None,
        "night_sessions_count": night_sessions,
        "top_public_ips": sorted(pub_stats.values(), key=lambda x: (-x["sessions"], -x["volume_bytes"]))[:top_n],
        "top_dst_ips": sorted(dst_stats.values(), key=lambda x: (-x["sessions"], -x["volume_bytes"]))[:top_n],
        "port_summary": [
            {"port": p, "protocol_hint": _PORT_PROTOCOLS.get(p, "TCP/UDP"), "sessions": c}
            for p, c in port_counts.most_common(12)
        ],
    }


def analyze_bank(
    db: Session,
    case_id: uuid.UUID,
    *,
    rapid_passthrough_window_min: int = 180,
    round_amount_min: float = 5000.0,
    top_n: int = 10,
) -> dict[str, Any]:
    rows = db.execute(
        select(ParsedBankTxn, CaseFile.file_name)
        .join(CaseFile, CaseFile.id == ParsedBankTxn.case_file_id)
        .where(ParsedBankTxn.case_id == case_id)
        .order_by(ParsedBankTxn.txn_datetime.asc().nullslast(), ParsedBankTxn.id.asc())
    ).all()

    if not rows:
        return {
            "total_transactions": 0,
            "total_credits": "0.00",
            "total_debits": "0.00",
            "net_flow": "0.00",
            "accounts_masked": [],
            "high_value_credits": [],
            "high_value_debits": [],
            "rapid_passthrough_indicators": [],
            "round_amount_transfers": [],
            "repeat_counterparties": [],
        }

    total_cr = Decimal("0.00")
    total_dr = Decimal("0.00")
    accounts: set[str] = set()
    credits_list: list[dict[str, Any]] = []
    debits_list: list[dict[str, Any]] = []
    round_list: list[dict[str, Any]] = []
    cp_stats: dict[str, dict[str, Any]] = {}
    ordered_credits_by_acct: dict[str, list[tuple[ParsedBankTxn, str, Decimal]]] = defaultdict(list)
    passthroughs: list[dict[str, Any]] = []

    for r, fn in rows:
        cit = _cit("parsed_bank_txns", fn, r.source_row_or_page, r.id)
        if r.account_no_masked:
            accounts.add(r.account_no_masked)
        cr = Decimal(str(r.credit)) if r.credit is not None else Decimal("0.00")
        dr = Decimal(str(r.debit)) if r.debit is not None else Decimal("0.00")
        total_cr += cr
        total_dr += dr

        tx_brief = {
            "txn_date": r.txn_date.isoformat() if r.txn_date else None,
            "txn_datetime_ist": r.txn_datetime.astimezone(IST).isoformat() if r.txn_datetime else None,
            "account_no_masked": r.account_no_masked,
            "bank_name": r.bank_name,
            "mode": r.mode,
            "counterparty": r.counterparty,
            "narration": r.narration,
            "upi_ref_no": r.upi_ref_no,
            "citation": cit,
        }

        if cr > 0:
            credits_list.append({**tx_brief, "amount": float(cr), "amount_str": f"{cr:.2f}"})
            if cr >= Decimal(str(round_amount_min)) and cr % Decimal("1000") == 0:
                round_list.append({**tx_brief, "direction": "CREDIT", "amount_str": f"{cr:.2f}"})
            acct_key = r.account_no_bidx or "DEFAULT"
            ordered_credits_by_acct[acct_key].append((r, fn, cr))

        if dr > 0:
            debits_list.append({**tx_brief, "amount": float(dr), "amount_str": f"{dr:.2f}"})
            if dr >= Decimal(str(round_amount_min)) and dr % Decimal("1000") == 0:
                round_list.append({**tx_brief, "direction": "DEBIT", "amount_str": f"{dr:.2f}"})
            # Check rapid credit-then-debit pass-through (>= 70% outflow within window)
            acct_key = r.account_no_bidx or "DEFAULT"
            if r.txn_datetime:
                for prev_r, prev_fn, prev_cr in reversed(ordered_credits_by_acct.get(acct_key, [])):
                    if not prev_r.txn_datetime:
                        continue
                    delta_min = (r.txn_datetime - prev_r.txn_datetime).total_seconds() / 60.0
                    if delta_min < 0:
                        continue
                    if delta_min > rapid_passthrough_window_min:
                        break
                    ratio = float(dr / prev_cr) if prev_cr > 0 else 0.0
                    if 0.70 <= ratio <= 1.25 and prev_cr >= Decimal("1000"):
                        passthroughs.append({
                            "account_no_masked": r.account_no_masked,
                            "credit_amount": f"{prev_cr:.2f}",
                            "debit_amount": f"{dr:.2f}",
                            "outflow_ratio": round(ratio, 2),
                            "minutes_apart": round(delta_min, 1),
                            "credit_time_ist": prev_r.txn_datetime.astimezone(IST).isoformat(),
                            "debit_time_ist": r.txn_datetime.astimezone(IST).isoformat(),
                            "credit_citation": _cit("parsed_bank_txns", prev_fn, prev_r.source_row_or_page, prev_r.id),
                            "debit_citation": cit,
                        })
                        break

        if r.counterparty:
            cp = cp_stats.setdefault(
                r.counterparty,
                {"counterparty": r.counterparty, "txn_count": 0, "total_credit": Decimal("0.00"), "total_debit": Decimal("0.00"), "citations": []},
            )
            cp["txn_count"] += 1
            cp["total_credit"] += cr
            cp["total_debit"] += dr
            if len(cp["citations"]) < 3:
                cp["citations"].append(cit)

    credits_list.sort(key=lambda x: -x["amount"])
    debits_list.sort(key=lambda x: -x["amount"])
    repeat_cps = [
        {
            "counterparty": v["counterparty"],
            "txn_count": v["txn_count"],
            "total_credit": f"{v['total_credit']:.2f}",
            "total_debit": f"{v['total_debit']:.2f}",
            "citations": v["citations"],
        }
        for v in cp_stats.values()
        if v["txn_count"] > 1
    ]
    repeat_cps.sort(key=lambda x: -x["txn_count"])

    return {
        "total_transactions": len(rows),
        "total_credits": f"{total_cr:.2f}",
        "total_debits": f"{total_dr:.2f}",
        "net_flow": f"{(total_cr - total_dr):.2f}",
        "accounts_masked": sorted(accounts),
        "high_value_credits": [{k: v for k, v in x.items() if k != "amount"} for x in credits_list[:top_n]],
        "high_value_debits": [{k: v for k, v in x.items() if k != "amount"} for x in debits_list[:top_n]],
        "rapid_passthrough_indicators": passthroughs[:15],
        "round_amount_transfers": round_list[:15],
        "repeat_counterparties": repeat_cps[:top_n],
    }
