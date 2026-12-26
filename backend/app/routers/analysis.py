"""IO-only Analysis, Correlation, Entity Profile, Next-Step Guidance & Cross-Case Linking API (FR-2.4, FR-8, FR-9)."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.analytics.correlator import correlate_within_case
from app.analytics.frequency import analyze_bank, analyze_cdr, analyze_ipdr
from app.analytics.guidance import suggest_next_steps
from app.analytics.profiler import get_entity_profile
from app.auth.rbac import AuthContext, require_io
from app.db.models import CaseAnalysisSnapshot
from app.db.session import get_db
from app.routers.cases import _get_owned_case
from app.schemas import AnalysisSnapshotResponse, CrossCaseLinkItem, RunAnalysisRequest
from app.services.audit import record_event
from app.services.cross_case import fetch_cross_case_links_for_owner, recompute_cross_case_links

router = APIRouter(prefix="/api/cases/{case_id}", tags=["analysis"])

_INDICATOR_DISCLAIMER = (
    "Findings are investigative indicators for IO verification only — not conclusions of guilt (FR-8.6)."
)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


@router.post("/analysis/run", response_model=AnalysisSnapshotResponse)
def run_case_analysis(
    case_id: uuid.UUID,
    payload: RunAnalysisRequest = RunAnalysisRequest(),
    ctx: AuthContext = Depends(require_io),
    db: Session = Depends(get_db),
) -> AnalysisSnapshotResponse:
    """Compute deterministic single-case analysis, within-case correlations, and authorized cross-case links."""
    case = _get_owned_case(db, case_id, ctx.user)

    cdr = analyze_cdr(
        db,
        case.id,
        night_start_hour=payload.night_start_hour,
        night_end_hour=payload.night_end_hour,
    )
    ipdr = analyze_ipdr(
        db,
        case.id,
        night_start_hour=payload.night_start_hour,
        night_end_hour=payload.night_end_hour,
    )
    bank = analyze_bank(
        db,
        case.id,
        rapid_passthrough_window_min=payload.rapid_passthrough_window_min,
        round_amount_min=payload.round_amount_min,
    )
    correlation = correlate_within_case(
        db,
        case.id,
        call_bank_window_min=payload.call_bank_window_min,
    )

    # STRICT RBAC: cross-case linker only checks cases owned by ctx.user.id
    recompute_cross_case_links(db, case, ctx.user.id)
    links = fetch_cross_case_links_for_owner(db, case.id, ctx.user.id)
    next_steps = suggest_next_steps(cdr, ipdr, bank, correlation, links)

    summary = {
        "cdr": cdr,
        "ipdr": ipdr,
        "bank": bank,
        "correlation": correlation,
        "next_steps": next_steps,
    }

    now = _utcnow()
    snap = CaseAnalysisSnapshot(
        case_id=case.id,
        computed_by=ctx.user.id,
        indicator_disclaimer=_INDICATOR_DISCLAIMER,
        summary_json=summary,
        computed_at=now,
    )
    db.add(snap)
    case.last_activity_at = now
    if case.status == "OPEN":
        case.status = "UNDER_ANALYSIS"

    # Zero-PII audit entry: counts only, never raw phone numbers, IPs, names, or account numbers
    record_event(
        db,
        "ANALYSIS_RUN",
        user=ctx.user,
        case_id=case.id,
        details={
            "cdr_calls": cdr["total_calls"],
            "ipdr_sessions": ipdr["total_sessions"],
            "bank_txns": bank["total_transactions"],
            "shared_imeis_count": len(cdr["shared_imeis"]),
            "passthrough_indicators": len(bank["rapid_passthrough_indicators"]),
            "cross_case_links_found": len(links),
        },
        commit=False,
    )
    db.commit()
    db.refresh(snap)

    return AnalysisSnapshotResponse(
        id=snap.id,
        case_id=snap.case_id,
        indicator_disclaimer=snap.indicator_disclaimer,
        computed_at=snap.computed_at,
        summary=snap.summary_json,
        cross_case_links=[CrossCaseLinkItem(**lk) for lk in links],
    )


@router.get("/analysis", response_model=AnalysisSnapshotResponse)
def get_latest_analysis(
    case_id: uuid.UUID,
    ctx: AuthContext = Depends(require_io),
    db: Session = Depends(get_db),
) -> AnalysisSnapshotResponse:
    case = _get_owned_case(db, case_id, ctx.user)
    snap = db.execute(
        select(CaseAnalysisSnapshot)
        .where(CaseAnalysisSnapshot.case_id == case.id)
        .order_by(desc(CaseAnalysisSnapshot.computed_at))
        .limit(1)
    ).scalar_one_or_none()
    if snap is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No analysis snapshot found for this case yet. Run analysis first.",
        )
    links = fetch_cross_case_links_for_owner(db, case.id, ctx.user.id)
    record_event(
        db,
        "ANALYSIS_QUERY",
        user=ctx.user,
        case_id=case.id,
        details={"query_kind": "latest_snapshot", "cross_case_links_count": len(links)},
    )
    return AnalysisSnapshotResponse(
        id=snap.id,
        case_id=snap.case_id,
        indicator_disclaimer=snap.indicator_disclaimer,
        computed_at=snap.computed_at,
        summary=snap.summary_json,
        cross_case_links=[CrossCaseLinkItem(**lk) for lk in links],
    )


@router.get("/analysis/entity/{identifier}")
def entity_profile_endpoint(
    case_id: uuid.UUID,
    identifier: str,
    ctx: AuthContext = Depends(require_io),
    db: Session = Depends(get_db),
) -> dict:
    """Deterministic 360-degree profile for a phone number, IMEI, IMSI, or IP (FR-8.1)."""
    case = _get_owned_case(db, case_id, ctx.user)
    profile = get_entity_profile(db, case.id, identifier)
    # Zero raw identifier written to audit log (log query type & result counts only)
    record_event(
        db,
        "ANALYSIS_QUERY",
        user=ctx.user,
        case_id=case.id,
        details={
            "query_kind": "entity_profile",
            "cdr_hits": profile["cdr_summary"]["total_calls"],
            "caf_hits": len(profile["caf_records"]),
            "ipdr_hits": profile["ipdr_summary"]["total_sessions"],
            "bank_hits": len(profile["bank_mentions"]),
        },
    )
    return profile


@router.get("/cross-case-links", response_model=list[CrossCaseLinkItem])
def get_cross_case_links(
    case_id: uuid.UUID,
    ctx: AuthContext = Depends(require_io),
    db: Session = Depends(get_db),
) -> list[CrossCaseLinkItem]:
    """Return cross-case entity links strictly filtered to the current IO's authorized cases (FR-2.4)."""
    case = _get_owned_case(db, case_id, ctx.user)
    links = fetch_cross_case_links_for_owner(db, case.id, ctx.user.id)
    record_event(
        db,
        "CROSS_CASE_LINKS_VIEWED",
        user=ctx.user,
        case_id=case.id,
        details={"links_count": len(links)},
    )
    return [CrossCaseLinkItem(**lk) for lk in links]
