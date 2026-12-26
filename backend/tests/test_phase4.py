"""Phase 4 automated tests using the synthetic Tamil Nadu linked dataset:
- Single-case deterministic CDR, IPDR, Bank analytics + CDR<->CAF & temporal correlation + provenance
- Cross-case entity linking (shared phone, IMEI, public IP, mule bank account blind index)
- Strict cross-case RBAC isolation (unauthorized IO & ADMIN must NEVER see another IO's linked case)
- Zero-PII audit logging (no raw phone numbers, IPs, names, or account numbers in audit_logs)
"""

from __future__ import annotations

import json
import secrets
import shutil
import sys
import tempfile
import uuid
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import select, text

SCRIPTS_DIR = Path(__file__).resolve().parents[2] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from generate_synthetic_tn_data import (
    SHARED_IMEI,
    SHARED_MULE_ACCT,
    SHARED_PHONE_A,
    SHARED_PHONE_B,
    SHARED_PUBLIC_IP,
    generate_dataset,
)

from app.auth.security import hash_password
from app.db.init_db import init_database
from app.db.models import AuditLog, Case, User
from app.db.session import SessionLocal
from app.main import app


class TestPhase4AnalysisAndCrossCaseLinks:
    @classmethod
    def setup_class(cls):
        init_database()
        cls.client = TestClient(app)
        cls.suffix = uuid.uuid4().hex[:8]
        cls.admin_name = f"p4_admin_{cls.suffix}"
        cls.io1_name = f"p4_io1_{cls.suffix}"
        cls.io2_name = f"p4_io2_{cls.suffix}"
        cls.admin_pwd = "Adm#" + secrets.token_hex(6)
        cls.io1_pwd = "Io1#" + secrets.token_hex(6)
        cls.io2_pwd = "Io2#" + secrets.token_hex(6)
        cls.temp_root = Path(tempfile.mkdtemp(prefix="tnp_p4_"))
        cls.created_case_ids: list[str] = []

        # Generate fresh linked synthetic TN dataset (2 cases sharing phone, IMEI, public IP, mule bank acct)
        generate_dataset(cls.temp_root, seed=42)

        with SessionLocal() as db:
            cls.admin_user = User(
                username=cls.admin_name,
                full_name="Phase4 Admin",
                role="ADMIN",
                password_hash=hash_password(cls.admin_pwd),
                is_active=True,
                inactivity_timeout_min=30,
            )
            cls.io1_user = User(
                username=cls.io1_name,
                full_name="Phase4 IO 1",
                role="IO",
                password_hash=hash_password(cls.io1_pwd),
                is_active=True,
                inactivity_timeout_min=30,
            )
            cls.io2_user = User(
                username=cls.io2_name,
                full_name="Phase4 IO 2",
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

    def _create_scan_parse(self, hdr: dict[str, str], crime_no: str, station: str, district: str, folder: Path) -> str:
        c = self.client.post(
            "/api/cases",
            headers=hdr,
            json={
                "crime_number": crime_no,
                "station": station,
                "district": district,
                "evidence_folder_path": str(folder),
            },
        )
        assert c.status_code == 201, c.text
        cid = c.json()["id"]
        self.created_case_ids.append(cid)

        s = self.client.post(f"/api/cases/{cid}/scan", headers=hdr)
        assert s.status_code == 200, s.text

        p = self.client.post(f"/api/cases/{cid}/parse", headers=hdr)
        assert p.status_code == 200, p.text
        assert p.json()["status"] == "COMPLETED"
        return cid

    def test_synthetic_tn_analysis_cross_case_links_rbac_and_zero_pii_audit(self):
        case1_dir = self.temp_root / "Case1_Chennai_UPI_Phishing"
        case2_dir = self.temp_root / "Case2_Coimbatore_Job_Scam"

        # Both Case 1 and Case 2 owned by IO1
        case1_id = self._create_scan_parse(self.io1_hdr, f"CR-CHN-{self.suffix}", "CCB Chennai", "Chennai", case1_dir)
        case2_id = self._create_scan_parse(self.io1_hdr, f"CR-CBE-{self.suffix}", "CCB Coimbatore", "Coimbatore", case2_dir)

        # Run deterministic analysis on Case 1
        a_resp = self.client.post(f"/api/cases/{case1_id}/analysis/run", headers=self.io1_hdr)
        assert a_resp.status_code == 200, a_resp.text
        snap = a_resp.json()

        # FR-8.6 indicator disclaimer present
        assert "not conclusions of guilt" in snap["indicator_disclaimer"].lower()

        # Single-case CDR metrics
        cdr = snap["summary"]["cdr"]
        assert cdr["total_calls"] == 298  # 300 minus 2 injected malformed rows
        assert cdr["night_calls_count"] > 0
        assert cdr["forwarded_calls_count"] > 0
        assert len(cdr["top_contacts"]) >= 5
        assert len(cdr["shared_imeis"]) >= 1
        assert all(c["citations"] for c in cdr["top_contacts"])

        # Single-case IPDR metrics
        ipdr = snap["summary"]["ipdr"]
        assert ipdr["total_sessions"] == 79  # 80 minus 1 bad IP row
        assert any(p["ip"] == SHARED_PUBLIC_IP for p in ipdr["top_public_ips"])
        assert len(ipdr["port_summary"]) > 0

        # Single-case Bank metrics
        bank = snap["summary"]["bank"]
        assert bank["total_transactions"] == 59  # 60 minus 1 bad date row
        assert len(bank["high_value_credits"]) > 0
        assert len(bank["round_amount_transfers"]) > 0
        assert len(bank["repeat_counterparties"]) > 0

        # Within-case CDR <-> CAF correlation & timeline provenance
        corr = snap["summary"]["correlation"]
        assert any(lk["phone_number"] == SHARED_PHONE_A for lk in corr["cdr_caf_links"])
        assert len(corr["timeline"]) > 0
        assert all(ev["citation"]["file_name"] and ev["citation"]["source_row_or_page"] >= 1 for ev in corr["timeline"])

        # Next-step leads cite triggering finding (FR-9.1, FR-9.2)
        assert len(snap["summary"]["next_steps"]) >= 2

        # Cross-case entity links between Case 1 and Case 2
        links = snap["cross_case_links"]
        assert len(links) >= 4
        types_found = {lk["entity_type"] for lk in links}
        assert {"PHONE", "IMEI", "PUBLIC_IP", "BANK_ACCOUNT_BIDX"}.issubset(types_found)

        # Verify masked display values & exact match_basis + provenance
        bank_link = next(lk for lk in links if lk["entity_type"] == "BANK_ACCOUNT_BIDX")
        assert bank_link["match_basis"] == "EXACT_BLIND_INDEX"
        assert SHARED_MULE_ACCT not in bank_link["display_value_masked"]
        assert bank_link["display_value_masked"].endswith("4321")
        assert bank_link["linked_case_id"] == case2_id
        assert len(bank_link["provenance_json"]) >= 2

        phone_link = next(lk for lk in links if lk["entity_type"] == "PHONE" and lk["display_value_masked"].endswith("2233"))
        assert phone_link["match_basis"] == "EXACT_IDENTIFIER"
        assert SHARED_PHONE_A not in phone_link["display_value_masked"]

        imei_link = next(lk for lk in links if lk["entity_type"] == "IMEI")
        assert imei_link["match_basis"] == "EXACT_IDENTIFIER"
        assert SHARED_IMEI not in imei_link["display_value_masked"]

        # 360° Entity profile endpoint (FR-8.1)
        prof = self.client.get(f"/api/cases/{case1_id}/analysis/entity/{SHARED_PHONE_A}", headers=self.io1_hdr)
        assert prof.status_code == 200
        assert prof.json()["cdr_summary"]["total_calls"] > 0
        assert len(prof.json()["caf_records"]) >= 1

        # RBAC: IO2 & ADMIN strictly denied 403 on all Phase 4 routes
        for hdr in (self.io2_hdr, self.admin_hdr):
            assert self.client.post(f"/api/cases/{case1_id}/analysis/run", headers=hdr).status_code == 403
            assert self.client.get(f"/api/cases/{case1_id}/analysis", headers=hdr).status_code == 403
            assert self.client.get(f"/api/cases/{case1_id}/cross-case-links", headers=hdr).status_code == 403
            assert self.client.get(f"/api/cases/{case1_id}/analysis/entity/{SHARED_PHONE_A}", headers=hdr).status_code == 403

        # Cross-case RBAC isolation: create a Case 3 owned by IO2 sharing SHARED_PHONE_B!
        io2_dir = self.temp_root / "io2_isolated_case"
        io2_dir.mkdir(parents=True, exist_ok=True)
        (io2_dir / "io2_cdr.csv").write_text(
            "Calling Number,Called Number,Date Time,Duration,Call Type,IMEI\n"
            f"{SHARED_PHONE_B},9888877777,2026-11-10 15:00:00,60,OUT,{SHARED_IMEI}\n",
            encoding="utf-8",
        )
        case3_id = self._create_scan_parse(self.io2_hdr, f"CR-ISO-{self.suffix}", "Cyber Cell Trichy", "Trichy", io2_dir)

        # IO2 runs analysis on Case 3 -> MUST find 0 cross-case links (cannot see IO1's cases!)
        a3 = self.client.post(f"/api/cases/{case3_id}/analysis/run", headers=self.io2_hdr)
        assert a3.status_code == 200
        assert a3.json()["cross_case_links"] == []

        # IO1 re-runs analysis on Case 1 -> MUST NOT see IO2's Case 3!
        a1_re = self.client.post(f"/api/cases/{case1_id}/analysis/run", headers=self.io1_hdr)
        assert a1_re.status_code == 200
        assert all(lk["linked_case_id"] != case3_id for lk in a1_re.json()["cross_case_links"])

        # Zero-PII audit log verification
        with SessionLocal() as db:
            audits = db.execute(
                select(AuditLog).where(AuditLog.case_id == uuid.UUID(case1_id))
            ).scalars().all()
            events = {a.event_type for a in audits}
            assert {"ANALYSIS_RUN", "ANALYSIS_QUERY"}.issubset(events)
            blob = json.dumps([a.details_json for a in audits])
            for pii in (SHARED_PHONE_A, SHARED_PHONE_B, SHARED_IMEI, SHARED_PUBLIC_IP, SHARED_MULE_ACCT, "Karthik Raja"):
                assert pii not in blob
