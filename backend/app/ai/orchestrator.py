"""End-to-end grounded bilingual chat orchestrator (FR-7, FR-10, FR-11, FR-14.2, FR-15)."""

from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.ai.intent import classify_intent
from app.ai.language import detect_language
from app.ai.llm_client import (
    LocalLLMTimeoutError,
    LocalLLMUnavailableError,
    LoopbackLLMClient,
)
from app.ai.tools import execute_grounded_tools
from app.ai.verifier import verify_and_finalize_response
from app.db.models import Case, CaseSummary, ChatMessage, ChatSession, User
from app.services.audit import get_active_model_version, record_event

logger = logging.getLogger("tnp_cowork.ai")

_MAX_RECENT_TURNS = 10


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _strip_nested_citations(obj: Any) -> Any:
    """Remove bulky nested citations arrays from LLM prompt JSON (UI chips keep bundle.citations)."""
    if isinstance(obj, dict):
        return {
            k: _strip_nested_citations(v)
            for k, v in obj.items()
            if k not in {"citations", "citation", "credit_citation", "debit_citation", "caf_citation", "cdr_citations", "provenance_json"}
        }
    if isinstance(obj, list):
        return [_strip_nested_citations(item) for item in obj]
    return obj


def _build_system_prompt(language: str, allow_legal: bool, case: Case) -> str:
    lang_inst = {
        "ta": "Respond clearly in Tamil (தமிழ்). Keep phone numbers, IMEIs, IPs, amounts, and section numbers accurate verbatim.",
        "tanglish": "Respond clearly in Tanglish (mixed Tamil + English in Latin script as used by Tamil Nadu Police officers). Keep numbers, amounts, and IDs verbatim.",
        "en": "Respond clearly and concisely in plain English for a non-technical police investigating officer.",
    }.get(language, "Respond in plain English.")

    legal_rule = (
        "Legal guidance WAS explicitly requested: include only the provided offline KB sections and mark them ADVISORY / Legal Cell verification required."
        if allow_legal
        else "DO NOT mention or suggest ANY legal sections (BNS, IPC, IT Act, BNSS, CrPC, BSA, PMLA, TRAI) unless present in the facts."
    )

    return (
        f"You are an offline cybercrime investigation assistant for Case {case.crime_number} ({case.station}).\n"
        "STRICT RULES:\n"
        "1. Answer ONLY from the GROUNDED_FACTS JSON provided below. NEVER invent numbers, names, dates, or records.\n"
        "2. Present investigative patterns strictly as indicators for IO verification — NOT conclusions of guilt.\n"
        f"3. {legal_rule}\n"
        f"4. {lang_inst}\n"
    )


def _maybe_rollup_memory(db: Session, case_id: uuid.UUID, session_id: uuid.UUID) -> str | None:
    """Summarize older messages inside THIS case session ONLY (FR-11.2, FR-11.3)."""
    latest_summary = db.execute(
        select(CaseSummary)
        .where(CaseSummary.case_id == case_id, CaseSummary.session_id == session_id)
        .order_by(desc(CaseSummary.created_at))
        .limit(1)
    ).scalar_one_or_none()

    msgs = db.execute(
        select(ChatMessage)
        .where(ChatMessage.case_id == case_id, ChatMessage.session_id == session_id)
        .order_by(ChatMessage.created_at.asc())
    ).scalars().all()

    if len(msgs) <= _MAX_RECENT_TURNS:
        return latest_summary.summary_text if latest_summary else None

    older = msgs[:-_MAX_RECENT_TURNS]
    rollup_lines = [
        f"{m.role}: {m.content[:140]}" for m in older[-8:]
    ]
    summary_text = "Earlier conversation summary (this case only):\n" + "\n".join(rollup_lines)
    rollup = CaseSummary(
        case_id=case_id,
        session_id=session_id,
        summary_type="MEMORY_ROLLUP",
        covers_up_to_msg_id=older[-1].id,
        summary_text=summary_text,
        model_version=get_active_model_version(db),
    )
    db.add(rollup)
    db.commit()
    return summary_text


def run_chat_turn(
    db: Session,
    case: Case,
    session: ChatSession,
    user: User,
    content: str,
    *,
    explicit_language_mode: str | None = None,
    llm_client: LoopbackLLMClient | None = None,
) -> tuple[ChatMessage, ChatMessage]:
    """Execute one fully grounded, case-isolated, auditable bilingual chat turn."""
    effective_mode = explicit_language_mode or session.language_mode
    lang = detect_language(content, effective_mode)
    intent = classify_intent(content)

    # Persist user message immediately (strictly bound to case.id + session.id)
    user_msg = ChatMessage(
        session_id=session.id,
        case_id=case.id,
        role="user",
        content=content.strip(),
        language=lang,
        tool_trace_json=[],
        citations_json=[],
        flags_json={},
        created_by=user.id,
    )
    db.add(user_msg)
    db.commit()
    db.refresh(user_msg)

    # Execute deterministic Phase 4 tools
    bundle = execute_grounded_tools(db, case, user.id, intent, content)

    client = llm_client or LoopbackLLMClient()
    llm_status = "SKIPPED_REFUSAL"
    llm_used = False
    active_model_ver = get_active_model_version(db) or client.model_name
    draft_reply = ""

    if bundle.has_data:
        summary_ctx = _maybe_rollup_memory(db, case.id, session.id)
        recent_msgs = db.execute(
            select(ChatMessage)
            .where(ChatMessage.case_id == case.id, ChatMessage.session_id == session.id, ChatMessage.id != user_msg.id)
            .order_by(desc(ChatMessage.created_at))
            .limit(_MAX_RECENT_TURNS)
        ).scalars().all()
        recent_msgs.reverse()

        llm_messages: list[dict[str, str]] = [
            {"role": "system", "content": _build_system_prompt(lang, intent.allow_legal_guidance, case)}
        ]
        if summary_ctx:
            llm_messages.append({"role": "system", "content": summary_ctx})
        for rm in recent_msgs:
            llm_messages.append({"role": rm.role, "content": rm.content[:800]})

        compact_facts = _strip_nested_citations(bundle.evidence_facts)
        facts_json = json.dumps(compact_facts, ensure_ascii=False, default=str)
        llm_messages.append({
            "role": "user",
            "content": f"QUESTION: {content.strip()}\n\nGROUNDED_FACTS:\n{facts_json}",
        })

        try:
            draft_reply = client.generate_chat(llm_messages)
            llm_used = True
            llm_status = "LOCAL_OLLAMA"
        except LocalLLMTimeoutError as exc:
            llm_status = "LLM_TIMEOUT_FALLBACK"
            logger.warning(
                "Local LLM generation timed out",
                extra={"safe_extra": {"case_id": str(case.id), "error_type": type(exc).__name__}},
            )
            fallback_parts = (
                bundle.fallback_ta if lang == "ta"
                else bundle.fallback_tanglish if lang == "tanglish"
                else bundle.fallback_en
            )
            timeout_note = {
                "en": "[Local LLM timed out — showing deterministic verified analysis directly]\n\n",
                "ta": "[உள்ளூர் LLM பதிலளிப்பு நேரம் முடிந்தது — சரிபார்க்கப்பட்ட நேரடி பகுப்பாய்வு காட்டப்படுகிறது]\n\n",
                "tanglish": "[Local LLM timed out — verified deterministic analysis direct-ah kaattappadugiradhu]\n\n",
            }[lang]
            draft_reply = timeout_note + "\n\n".join(fallback_parts)
        except LocalLLMUnavailableError as exc:
            llm_status = "DETERMINISTIC_FALLBACK"
            logger.warning(
                "Local LLM unavailable, using deterministic fallback",
                extra={"safe_extra": {"case_id": str(case.id), "error_type": type(exc).__name__}},
            )
            fallback_parts = (
                bundle.fallback_ta if lang == "ta"
                else bundle.fallback_tanglish if lang == "tanglish"
                else bundle.fallback_en
            )
            offline_note = {
                "en": "[Local LLM offline — showing deterministic verified analysis directly]\n\n",
                "ta": "[உள்ளூர் LLM இணைப்பில் இல்லை — சரிபார்க்கப்பட்ட நேரடி பகுப்பாய்வு காட்டப்படுகிறது]\n\n",
                "tanglish": "[Local LLM offline — verified deterministic analysis direct-ah kaattappadugiradhu]\n\n",
            }[lang]
            draft_reply = offline_note + "\n\n".join(fallback_parts)

    final_reply, flags = verify_and_finalize_response(
        draft_reply,
        language=lang,
        has_data=bundle.has_data,
        has_indicators=bundle.has_indicators,
        allow_legal_guidance=intent.allow_legal_guidance,
        legal_used=bundle.legal_used,
        evidence_facts=bundle.evidence_facts,
    )
    flags["llm_used"] = llm_used
    flags["llm_status"] = llm_status

    assistant_msg = ChatMessage(
        session_id=session.id,
        case_id=case.id,
        role="assistant",
        content=final_reply,
        language=lang,
        tool_trace_json=bundle.tool_trace,
        citations_json=bundle.citations,
        flags_json=flags,
        model_version=active_model_ver if llm_used else "deterministic-engine",
        created_by=None,
    )
    db.add(assistant_msg)
    session.updated_at = _utcnow()
    case.last_activity_at = _utcnow()

    # Zero-PII audit event: NEVER log prompt content, answer text, phone numbers, or names
    record_event(
        db,
        "CHAT_MESSAGE",
        user=user,
        case_id=case.id,
        model_version=assistant_msg.model_version,
        details={
            "session_id": str(session.id),
            "language": lang,
            "intents": intent.intents,
            "tools_called": [t["tool"] for t in bundle.tool_trace],
            "citations_count": len(bundle.citations),
            "llm_status": llm_status,
            "refusal": flags.get("refusal", False),
            "advisory_legal": flags.get("advisory_legal", False),
        },
        commit=False,
    )
    db.commit()
    db.refresh(assistant_msg)

    logger.info(
        "Chat turn completed",
        extra={
            "safe_extra": {
                "case_id": str(case.id),
                "language": lang,
                "llm_status": llm_status,
                "citations_count": len(bundle.citations),
            }
        },
    )
    return user_msg, assistant_msg
