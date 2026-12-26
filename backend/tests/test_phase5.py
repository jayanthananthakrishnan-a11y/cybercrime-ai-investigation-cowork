"""Phase 5 automated tests: Loopback-only LLM guard, deterministic tool-calling + citations,
EN/Tamil/Tanglish language handling, verifier anti-fabrication & legal gate, on-demand legal guidance,
graceful offline LLM fallback, strict RBAC, case isolation, and zero-PII audit logs."""

from __future__ import annotations

import json
import secrets
import shutil
import tempfile
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app.ai.intent import classify_intent
from app.ai.language import detect_language
from app.ai.llm_client import (
    LocalLLMTimeoutError,
    LocalLLMUnavailableError,
    LoopbackLLMClient,
    NonLoopbackEndpointError,
)
from app.ai.orchestrator import _strip_nested_citations
from app.ai.verifier import verify_and_finalize_response
from app.auth.security import hash_password
from app.db.init_db import init_database
from app.db.models import AuditLog, Case, User
from app.db.session import SessionLocal
from app.main import app
from app.routers.chat import _get_llm_client


class _StubLoopbackLLM(LoopbackLLMClient):
    """Deterministic in-process stub simulating a loopback Ollama server."""

    def __init__(self, reply_text: str | None = None, fail_offline: bool = False):
        super().__init__(base_url="http://127.0.0.1:11434", model_name="qwen2.5:7b-instruct")
        self._reply_text = reply_text
        self._fail_offline = fail_offline
        self.last_messages = None

    def check_status(self):
        return {
            "base_url": self.base_url,
            "configured_model": self.model_name,
            "reachable": not self._fail_offline,
            "installed_models": [] if self._fail_offline else [self.model_name],
            "active_model_installed": not self._fail_offline,
            "mode": "DETERMINISTIC_FALLBACK" if self._fail_offline else "LOCAL_OLLAMA",
        }

    def generate_chat(self, messages, *, temperature=0.1):
        self.last_messages = messages
        if self._fail_offline:
            raise LocalLLMUnavailableError("Simulated daemon offline")
        return self._reply_text or "Summary based strictly on provided case facts."


def test_non_loopback_llm_endpoint_rejected():
    """FR-14.2: Reject any non-loopback LLM endpoint URL immediately."""
    for bad_url in (
        "https://api.openai.com",
        "http://192.168.1.100:11434",
        "http://example.com:11434",
        "ftp://127.0.0.1:11434",
    ):
        with pytest.raises(NonLoopbackEndpointError):
            LoopbackLLMClient(base_url=bad_url)

    ok_client = LoopbackLLMClient(base_url="http://127.0.0.1:11434")
    assert ok_client.base_url == "http://127.0.0.1:11434"


def test_language_detection_en_ta_tanglish():
    """FR-7.2: Accurately classify English, Tamil script, and Tanglish queries."""
    assert detect_language("Show top CDR contacts and night calls") == "en"
    assert detect_language("வங்கி பரிவர்த்தனை சுருக்கம் காட்டு") == "ta"
    assert detect_language("CDR top contacts sollu, evlo night calls irukka?") == "tanglish"
    assert detect_language("hello", explicit_mode="ta") == "ta"


def test_verifier_guardrails():
    """FR-7.4, FR-8.6, FR-10.1, FR-10.2: Anti-fabrication, legal gate, indicator disclaimer, and refusal."""
    # Unsolicited legal reference & fabricated phone number MUST be stripped
    cleaned, flags = verify_and_finalize_response(
        "Suspect called 9999988888 and committed BNS Section 318(4) and IT Act 66D.",
        language="en",
        has_data=True,
        has_indicators=True,
        allow_legal_guidance=False,
        legal_used=False,
        evidence_facts={"cdr": {"top_contacts": [{"number": "9840011223"}]}},
    )
    assert "9999988888" not in cleaned
    assert "318(4)" not in cleaned
    assert "66D" not in cleaned
    assert flags["fabricated_phone_stripped"] is True
    assert flags["unsolicited_legal_stripped"] is True
    assert flags["indicator_only"] is True
    assert "not conclusions of guilt" in cleaned.lower()

    # Empty data triggers explicit refusal
    refusal, rflags = verify_and_finalize_response(
        "Anything",
        language="ta",
        has_data=False,
        has_indicators=False,
        allow_legal_guidance=False,
        legal_used=False,
        evidence_facts={},
    )
    assert rflags["refusal"] is True
    assert "கிடைக்கவில்லை" in refusal

    # Intent legal gate triggers only on explicit legal request
    assert classify_intent("Show top contacts").allow_legal_guidance is False
    assert classify_intent("What BNS or IT Act sections apply?").allow_legal_guidance is True

    # Open-ended insight / layman questions route to CASE_SUMMARY instead of GENERAL_NO_MATCH
    assert "CASE_SUMMARY" in classify_intent("What are the top insights here?").intents
    assert "CASE_SUMMARY" in classify_intent("can you explain in lay man terms what we are doing here?").intents

    # Nested citations stripped from LLM prompt payload without losing factual fields
    compact = _strip_nested_citations({
        "cdr": {
            "total_calls": 10,
            "top_contacts": [{"number": "9840011223", "call_count": 5, "citations": [{"file_name": "a.csv", "source_row_or_page": 2}]}],
        }
    })
    assert compact["cdr"]["total_calls"] == 10
    assert "citations" not in compact["cdr"]["top_contacts"][0]
    assert issubclass(LocalLLMTimeoutError, LocalLLMUnavailableError)


class TestPhase5ChatAndLegalAPI:
    @classmethod
    def setup_class(cls):
        init_database()
        cls.client = TestClient(app)
        cls.suffix = uuid.uuid4().hex[:8]
        cls.admin_name = f"p5_admin_{cls.suffix}"
        cls.io1_name = f"p5_io1_{cls.suffix}"
        cls.io2_name = f"p5_io2_{cls.suffix}"
        cls.admin_pwd = "Adm#" + secrets.token_hex(6)
        cls.io1_pwd = "Io1#" + secrets.token_hex(6)
        cls.io2_pwd = "Io2#" + secrets.token_hex(6)
        cls.temp_root = Path(tempfile.mkdtemp(prefix="tnp_p5_"))
        cls.created_case_ids: list[str] = []

        with SessionLocal() as db:
            cls.admin_user = User(
                username=cls.admin_name,
                full_name="Phase5 Admin",
                role="ADMIN",
                password_hash=hash_password(cls.admin_pwd),
                is_active=True,
                inactivity_timeout_min=30,
            )
            cls.io1_user = User(
                username=cls.io1_name,
                full_name="Phase5 IO 1",
                role="IO",
                password_hash=hash_password(cls.io1_pwd),
                is_active=True,
                inactivity_timeout_min=30,
            )
            cls.io2_user = User(
                username=cls.io2_name,
                full_name="Phase5 IO 2",
                role="IO",
                password_hash=hash_password(cls.io2_pwd),
                is_active=True,
                inactivity_timeout_min=30,
            )
            db.add_all([cls.admin_user, cls.io1_user, cls.io2_user])
            db.commit()
            db.refresh(cls.admin_user)
            db.refresh(cls.io1_user)
            db.refresh(cls.io2_user)

        cls.admin_hdr = cls._login(cls.admin_name, cls.admin_pwd)
        cls.io1_hdr = cls._login(cls.io1_name, cls.io1_pwd)
        cls.io2_hdr = cls._login(cls.io2_name, cls.io2_pwd)

    @classmethod
    def teardown_class(cls):
        app.dependency_overrides.pop(_get_llm_client, None)
        with SessionLocal() as db:
            for cid in cls.created_case_ids:
                c = db.get(Case, uuid.UUID(cid))
                if c is not None:
                    out_dir = Path(c.output_folder_path)
                    if out_dir.exists():
                        shutil.rmtree(out_dir, ignore_errors=True)
                    db.delete(c)
            db.commit()
            db.execute(
                text("DELETE FROM user_sessions WHERE user_id IN (:a, :b, :c)"),
                {"a": cls.admin_user.id, "b": cls.io1_user.id, "c": cls.io2_user.id},
            )
            db.execute(
                text("DELETE FROM users WHERE id IN (:a, :b, :c)"),
                {"a": cls.admin_user.id, "b": cls.io1_user.id, "c": cls.io2_user.id},
            )
            db.commit()
        shutil.rmtree(cls.temp_root, ignore_errors=True)

    @classmethod
    def _login(cls, username: str, password: str) -> dict[str, str]:
        resp = cls.client.post("/api/auth/login", json={"username": username, "password": password})
        assert resp.status_code == 200, resp.text
        return {"Authorization": f"Bearer {resp.json()['access_token']}"}

    def test_grounded_chat_bilingual_legal_fallback_rbac_and_zero_pii_audit(self):
        # Create case with CDR + Bank evidence
        folder = self.temp_root / "case_a"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "cdr_a.csv").write_text(
            "Calling Number,Called Number,Date Time,Duration,Call Type,IMEI\n"
            "9840011223,9000112233,2026-12-01 02:15:00,120,OUT,354891092837465\n"
            "9840011223,9000112233,2026-12-01 02:45:00,90,CF,354891092837465\n",
            encoding="utf-8",
        )
        (folder / "sbi_a.csv").write_text(
            "Bank Name: State Bank of India\nAccount No: 50100987654321\n\n"
            "Txn Date,Narration,Debit,Credit,Balance\n"
            "2026-12-01 02:20:00,UPI/CR/631111222233/SENDER/OKSBI,,50000.00,50000.00\n"
            "2026-12-01 02:35:00,IMPS/DR/631111222234/MULE/HDFC,49000.00,,1000.00\n",
            encoding="utf-8",
        )

        c1 = self.client.post(
            "/api/cases",
            headers=self.io1_hdr,
            json={"crime_number": f"CR-P5-{self.suffix}", "station": "CCB Chennai", "district": "Chennai", "evidence_folder_path": str(folder)},
        )
        assert c1.status_code == 201
        case_id = c1.json()["id"]
        self.created_case_ids.append(case_id)
        assert self.client.post(f"/api/cases/{case_id}/scan", headers=self.io1_hdr).status_code == 200
        assert self.client.post(f"/api/cases/{case_id}/parse", headers=self.io1_hdr).status_code == 200
        assert self.client.post(f"/api/cases/{case_id}/analysis/run", headers=self.io1_hdr).status_code == 200

        # Stubbed local loopback LLM returning grounded answer
        stub = _StubLoopbackLLM(reply_text="Case has 2 CDR calls involving 9840011223 and 9000112233.")
        app.dependency_overrides[_get_llm_client] = lambda: stub

        # Create session
        s_resp = self.client.post(
            f"/api/cases/{case_id}/chat/sessions",
            headers=self.io1_hdr,
            json={"title": "Main Thread", "language_mode": "AUTO"},
        )
        assert s_resp.status_code == 201
        session_id = s_resp.json()["id"]

        # RBAC: ADMIN & IO2 get 403 on all Phase 5 routes
        for hdr in (self.admin_hdr, self.io2_hdr):
            assert self.client.get(f"/api/cases/{case_id}/chat/sessions", headers=hdr).status_code == 403
            assert self.client.post(f"/api/cases/{case_id}/chat/sessions", headers=hdr, json={"title": "x"}).status_code == 403
            assert self.client.post(f"/api/cases/{case_id}/chat/sessions/{session_id}/messages", headers=hdr, json={"content": "hi"}).status_code == 403
            assert self.client.post(f"/api/cases/{case_id}/legal-guidance", headers=hdr, json={"language": "en"}).status_code == 403

        # 1. English CDR query -> deterministic tool called + citations + indicator disclaimer
        m1 = self.client.post(
            f"/api/cases/{case_id}/chat/sessions/{session_id}/messages",
            headers=self.io1_hdr,
            json={"content": "Summarize CDR top contacts and night calls"},
        )
        assert m1.status_code == 200, m1.text
        am1 = m1.json()["assistant_message"]
        assert am1["language"] == "en"
        assert any(t["tool"] == "analyze_cdr" for t in am1["tool_trace_json"])
        assert len(am1["citations_json"]) > 0
        assert am1["flags_json"]["llm_used"] is True
        assert am1["flags_json"]["indicator_only"] is True
        assert "not conclusions of guilt" in am1["content"].lower()

        # 2. Tamil + Offline LLM fallback -> deterministic verified output returned cleanly
        app.dependency_overrides[_get_llm_client] = lambda: _StubLoopbackLLM(fail_offline=True)
        m2 = self.client.post(
            f"/api/cases/{case_id}/chat/sessions/{session_id}/messages",
            headers=self.io1_hdr,
            json={"content": "வங்கி பரிவர்த்தனை சுருக்கம் காட்டு"},
        )
        assert m2.status_code == 200
        am2 = m2.json()["assistant_message"]
        assert am2["language"] == "ta"
        assert am2["flags_json"]["llm_status"] == "DETERMINISTIC_FALLBACK"
        assert "வங்கி சுருக்கம்" in am2["content"]
        assert len(am2["citations_json"]) > 0

        # 3. Tanglish query
        m3 = self.client.post(
            f"/api/cases/{case_id}/chat/sessions/{session_id}/messages",
            headers=self.io1_hdr,
            json={"content": "CDR top contacts sollu, night calls evlo irukka?"},
        )
        assert m3.status_code == 200
        assert m3.json()["assistant_message"]["language"] == "tanglish"

        # 4. On-demand Legal Guidance endpoint (advisory banner + case-linked citations)
        lg = self.client.post(
            f"/api/cases/{case_id}/legal-guidance",
            headers=self.io1_hdr,
            json={"language": "en", "topic": "UPI phishing mule account"},
        )
        assert lg.status_code == 200
        lg_data = lg.json()
        assert "ADVISORY" in lg_data["advisory_banner"].upper()
        sections = {p["section"] for p in lg_data["provisions"]}
        assert {"Section 66D", "Section 318(4)", "Section 94", "Section 63"}.issubset(sections)

        # 5. Case isolation: separate empty Case B must NOT see Case A messages or data
        c2 = self.client.post(
            "/api/cases",
            headers=self.io1_hdr,
            json={"crime_number": f"CR-P5-ISO-{self.suffix}", "station": "CCB Madurai", "district": "Madurai"},
        )
        assert c2.status_code == 201
        case2_id = c2.json()["id"]
        self.created_case_ids.append(case2_id)
        s2 = self.client.post(f"/api/cases/{case2_id}/chat/sessions", headers=self.io1_hdr, json={"title": "Empty"}).json()
        m_iso = self.client.post(
            f"/api/cases/{case2_id}/chat/sessions/{s2['id']}/messages",
            headers=self.io1_hdr,
            json={"content": "Show CDR calls"},
        )
        assert m_iso.status_code == 200
        assert m_iso.json()["assistant_message"]["flags_json"]["refusal"] is True
        assert "9840011223" not in m_iso.json()["assistant_message"]["content"]

        # 6. Zero-PII audit log check (no prompt text or raw phone/account inside audit_logs)
        with SessionLocal() as db:
            audits = db.execute(select(AuditLog).where(AuditLog.case_id == uuid.UUID(case_id))).scalars().all()
            events = {a.event_type for a in audits}
            assert {"CHAT_SESSION_CREATED", "CHAT_MESSAGE", "LEGAL_GUIDANCE_QUERY"}.issubset(events)
            blob = json.dumps([a.details_json for a in audits])
            for forbidden in ("9840011223", "9000112233", "50100987654321", "Summarize CDR top contacts"):
                assert forbidden not in blob
