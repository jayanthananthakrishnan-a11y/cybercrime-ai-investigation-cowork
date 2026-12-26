"""IO-only Bilingual Grounded Chat & On-Demand Legal Guidance API (FR-7, FR-10, FR-11, FR-14.2)."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.ai.legal_kb import get_advisory_banner, match_legal_provisions
from app.ai.llm_client import LoopbackLLMClient
from app.ai.orchestrator import run_chat_turn
from app.auth.rbac import AuthContext, get_auth_context, require_io
from app.db.models import CaseAnalysisSnapshot, ChatMessage, ChatSession
from app.db.session import get_db
from app.routers.cases import _get_owned_case
from app.schemas import (
    ChatMessageItem,
    ChatSessionItem,
    CreateChatSessionRequest,
    LegalGuidanceRequest,
    LegalGuidanceResponse,
    LegalProvisionItem,
    LLMStatusResponse,
    SendChatMessageRequest,
    SendChatMessageResponse,
)
from app.services.audit import record_event
from app.services.cross_case import fetch_cross_case_links_for_owner

router = APIRouter(prefix="/api", tags=["chat"])


def _get_llm_client() -> LoopbackLLMClient:
    """FastAPI dependency override point for deterministic offline unit tests."""
    return LoopbackLLMClient()


def _get_owned_session(db: Session, case_id: uuid.UUID, session_id: uuid.UUID, user_id: uuid.UUID) -> ChatSession:
    sess = db.get(ChatSession, session_id)
    if sess is None or sess.case_id != case_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Chat session not found for this case.")
    if sess.owner_user_id != user_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized to access this chat session.")
    return sess


@router.get("/llm/status", response_model=LLMStatusResponse)
def get_llm_status(
    ctx: AuthContext = Depends(get_auth_context),
    llm_client: LoopbackLLMClient = Depends(_get_llm_client),
) -> LLMStatusResponse:
    """Probe local loopback Ollama daemon reachability (no case data sent)."""
    return LLMStatusResponse(**llm_client.check_status())


@router.post("/cases/{case_id}/chat/sessions", response_model=ChatSessionItem, status_code=status.HTTP_201_CREATED)
def create_chat_session(
    case_id: uuid.UUID,
    payload: CreateChatSessionRequest = CreateChatSessionRequest(),
    ctx: AuthContext = Depends(require_io),
    db: Session = Depends(get_db),
) -> ChatSessionItem:
    case = _get_owned_case(db, case_id, ctx.user)
    sess = ChatSession(
        case_id=case.id,
        owner_user_id=ctx.user.id,
        title=payload.title.strip(),
        language_mode=payload.language_mode,
    )
    db.add(sess)
    case.last_activity_at = datetime.now(timezone.utc)
    record_event(
        db,
        "CHAT_SESSION_CREATED",
        user=ctx.user,
        case_id=case.id,
        details={"language_mode": payload.language_mode},
        commit=False,
    )
    db.commit()
    db.refresh(sess)
    return ChatSessionItem.model_validate(sess)


@router.get("/cases/{case_id}/chat/sessions", response_model=list[ChatSessionItem])
def list_chat_sessions(
    case_id: uuid.UUID,
    ctx: AuthContext = Depends(require_io),
    db: Session = Depends(get_db),
) -> list[ChatSessionItem]:
    case = _get_owned_case(db, case_id, ctx.user)
    rows = db.execute(
        select(ChatSession)
        .where(ChatSession.case_id == case.id, ChatSession.owner_user_id == ctx.user.id)
        .order_by(desc(ChatSession.updated_at))
    ).scalars().all()
    return [ChatSessionItem.model_validate(r) for r in rows]


@router.get("/cases/{case_id}/chat/sessions/{session_id}/messages", response_model=list[ChatMessageItem])
def list_chat_messages(
    case_id: uuid.UUID,
    session_id: uuid.UUID,
    ctx: AuthContext = Depends(require_io),
    db: Session = Depends(get_db),
) -> list[ChatMessageItem]:
    case = _get_owned_case(db, case_id, ctx.user)
    sess = _get_owned_session(db, case.id, session_id, ctx.user.id)
    rows = db.execute(
        select(ChatMessage)
        .where(ChatMessage.session_id == sess.id, ChatMessage.case_id == case.id)
        .order_by(ChatMessage.created_at.asc())
    ).scalars().all()
    return [ChatMessageItem.model_validate(r) for r in rows]


@router.post("/cases/{case_id}/chat/sessions/{session_id}/messages", response_model=SendChatMessageResponse)
def send_chat_message(
    case_id: uuid.UUID,
    session_id: uuid.UUID,
    payload: SendChatMessageRequest,
    ctx: AuthContext = Depends(require_io),
    db: Session = Depends(get_db),
    llm_client: LoopbackLLMClient = Depends(_get_llm_client),
) -> SendChatMessageResponse:
    case = _get_owned_case(db, case_id, ctx.user)
    sess = _get_owned_session(db, case.id, session_id, ctx.user.id)
    user_msg, assistant_msg = run_chat_turn(
        db,
        case,
        sess,
        ctx.user,
        payload.content,
        explicit_language_mode=payload.language_mode,
        llm_client=llm_client,
    )
    return SendChatMessageResponse(
        user_message=ChatMessageItem.model_validate(user_msg),
        assistant_message=ChatMessageItem.model_validate(assistant_msg),
    )


@router.post("/cases/{case_id}/legal-guidance", response_model=LegalGuidanceResponse)
def on_demand_legal_guidance(
    case_id: uuid.UUID,
    payload: LegalGuidanceRequest = LegalGuidanceRequest(),
    ctx: AuthContext = Depends(require_io),
    db: Session = Depends(get_db),
) -> LegalGuidanceResponse:
    """Explicit on-demand offline legal reference tied to case indicators (FR-10.1, FR-10.2)."""
    case = _get_owned_case(db, case_id, ctx.user)
    latest_snap = db.execute(
        select(CaseAnalysisSnapshot)
        .where(CaseAnalysisSnapshot.case_id == case.id)
        .order_by(desc(CaseAnalysisSnapshot.computed_at))
        .limit(1)
    ).scalar_one_or_none()
    links = fetch_cross_case_links_for_owner(db, case.id, ctx.user.id)

    provisions = match_legal_provisions(
        latest_snap.summary_json if latest_snap else None,
        links,
        topic=payload.topic,
    )
    record_event(
        db,
        "LEGAL_GUIDANCE_QUERY",
        user=ctx.user,
        case_id=case.id,
        details={"language": payload.language, "provisions_count": len(provisions)},
    )
    return LegalGuidanceResponse(
        case_id=case.id,
        advisory_banner=get_advisory_banner(payload.language),
        language=payload.language,
        provisions=[LegalProvisionItem(**p) for p in provisions],
    )
