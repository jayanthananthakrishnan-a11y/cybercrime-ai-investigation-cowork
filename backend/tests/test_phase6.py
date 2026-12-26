"""Phase 6 automated tests: DOCX/PDF/TXT generation strictly inside output_folder_path,
FR-4.3 Report vs Letter/Email Draft rules, sequential non-overwriting versioning,
Admin anonymisation export (zero raw PII) + RBAC, eval script smoke run, graceful OCR fallback,
and zero-PII audit logging."""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import shutil
import sys
import tempfile
import uuid
from pathlib import Path

import pymupdf
from docx import Document as DocxDocument
from fastapi.testclient import TestClient
from sqlalchemy import select, text

SCRIPTS_DIR = Path(__file__).resolve().parents[2] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from eval_local_llm import run_evaluation

from app.auth.security import hash_password
from app.db.init_db import init_database
from app.db.models import AuditLog, Case, User
from app.db.session import SessionLocal
from app.main import app
from app.parsers import ocr as ocr_mod
from app.services.doc_generator import EXACT_REPORT_DISCLAIMER


def _snapshot_tree(root: Path) -> dict[str, tuple[int, int, str]]:
    snap: dict[str, tuple[int, int, str]] = {}
    for dirpath, _dirnames, filenames in os.walk(root, followlinks=False):
        for fname in filenames:
            p = Path(dirpath) / fname
            st = p.stat()
            snap[p.relative_to(root).as_posix()] = (
                st.st_size,
                st.st_mtime_ns,
                hashlib.sha256(p.read_bytes()).hexdigest(),
            )
    return snap


def test_eval_local_llm_smoke():
    """FR-15.11: Offline evaluation script passes language, legal-gate, refusal, and anti-fabrication checks."""
    report = run_evaluation()
    assert report["overall_pass"] is True
    assert report["metrics"]["language_detection_accuracy"] == 1.0
    assert report["metrics"]["legal_gate_accuracy"] == 1.0
    assert report["metrics"]["refusal_accuracy"] == 1.0
    assert report["metrics"]["fabrication_block_rate"] == 1.0


class TestPhase6DocsAnonymizeAndOcr:
    @classmethod
    def setup_class(cls):
        init_database()
        cls.client = TestClient(app)
        cls.suffix = uuid.uuid4().hex[:8]
        cls.admin_name = f"p6_admin_{cls.suffix}"
        cls.io1_name = f"p6_io1_{cls.suffix}"
        cls.io2_name = f"p6_io2_{cls.suffix}"
        cls.admin_pwd = "Adm#" + secrets.token_hex(6)
        cls.io1_pwd = "Io1#" + secrets.token_hex(6)
        cls.io2_pwd = "Io2#" + secrets.token_hex(6)
        cls.temp_root = Path(tempfile.mkdtemp(prefix="tnp_p6_"))
        cls.created_case_ids: list[str] = []

        with SessionLocal() as db:
            cls.admin_user = User(
                username=cls.admin_name,
                full_name="Phase6 Admin",
                role="ADMIN",
                password_hash=hash_password(cls.admin_pwd),
                is_active=True,
                inactivity_timeout_min=30,
            )
            cls.io1_user = User(
                username=cls.io1_name,
                full_name="Phase6 IO 1",
                role="IO",
                password_hash=hash_password(cls.io1_pwd),
                is_active=True,
                inactivity_timeout_min=30,
            )
            cls.io2_user = User(
                username=cls.io2_name,
                full_name="Phase6 IO 2",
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

    def test_documents_versioning_fr43_anonymized_export_ocr_rbac_and_audit(self, monkeypatch):
        folder = self.temp_root / "ev_p6"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "cdr_p6.csv").write_text(
            "Calling Number,Called Number,Date Time,Duration,Call Type,IMEI\n"
            "9840099887,9000776655,2026-12-01 02:15:00,120,OUT,354891092837465\n",
            encoding="utf-8",
        )
        (folder / "caf_p6.csv").write_text(
            "Mobile Number,Subscriber Name,Address,ID Type,ID Number,Operator,Circle\n"
            "9840099887,UniqueTestPerson,42 Secret Street Chennai,Aadhaar,9888-7777-6666,Airtel,TN\n",
            encoding="utf-8",
        )
        (folder / "sbi_p6.csv").write_text(
            "Bank Name: State Bank of India\nAccount No: 60100998877665\n\n"
            "Txn Date,Narration,Debit,Credit,Balance\n"
            "2026-12-01 02:20:00,UPI/CR/631111222299/SRC/OKSBI,,50000.00,50000.00\n",
            encoding="utf-8",
        )
        scan_pdf = pymupdf.open()
        scan_pdf.new_page()
        scan_pdf.save(str(folder / "scanned_doc.pdf"))
        scan_pdf.close()

        before_snap = _snapshot_tree(folder)

        c = self.client.post(
            "/api/cases",
            headers=self.io1_hdr,
            json={"crime_number": f"CR-P6-{self.suffix}", "station": "CCB Chennai", "district": "Chennai", "evidence_folder_path": str(folder)},
        )
        assert c.status_code == 201
        case_id = c.json()["id"]
        out_dir = Path(c.json()["output_folder_path"]).resolve()
        self.created_case_ids.append(case_id)

        scan = self.client.post(f"/api/cases/{case_id}/scan", headers=self.io1_hdr)
        assert scan.status_code == 200
        by_name = {f["file_name"]: f for f in scan.json()["files"]}
        cdr_hash = by_name["cdr_p6.csv"]["sha256_hash"]
        scanned_file_id = by_name["scanned_doc.pdf"]["id"]

        assert self.client.post(f"/api/cases/{case_id}/parse", headers=self.io1_hdr).status_code == 200
        assert self.client.post(f"/api/cases/{case_id}/analysis/run", headers=self.io1_hdr).status_code == 200

        # Add a chat message containing raw PII so anonymization export proves it strips chat prompt text
        sess = self.client.post(f"/api/cases/{case_id}/chat/sessions", headers=self.io1_hdr, json={"title": "Test"}).json()
        self.client.post(
            f"/api/cases/{case_id}/chat/sessions/{sess['id']}/messages",
            headers=self.io1_hdr,
            json={"content": "Show CDR for 9840099887 UniqueTestPerson"},
        )

        # 1. RBAC checks: ADMIN & IO2 get 403 on IO document routes; IO gets 403 on Admin anonymized export
        for hdr in (self.admin_hdr, self.io2_hdr):
            assert self.client.get(f"/api/cases/{case_id}/documents", headers=hdr).status_code == 403
            assert self.client.post(
                f"/api/cases/{case_id}/documents/generate",
                headers=hdr,
                json={"template_key": "case_summary_report", "file_format": "TXT"},
            ).status_code == 403
        assert self.client.post("/api/admin/exports/anonymized", headers=self.io1_hdr).status_code == 403

        # 2. Generate REPORT in DOCX, PDF, and TXT (v1) + regenerate TXT (v2)
        docx_v1 = self.client.post(
            f"/api/cases/{case_id}/documents/generate",
            headers=self.io1_hdr,
            json={"template_key": "case_summary_report", "file_format": "DOCX", "include_legal_refs": True},
        )
        assert docx_v1.status_code == 201, docx_v1.text
        assert docx_v1.json()["version"] == 1

        pdf_v1 = self.client.post(
            f"/api/cases/{case_id}/documents/generate",
            headers=self.io1_hdr,
            json={"template_key": "evidence_integrity_log", "file_format": "PDF"},
        )
        assert pdf_v1.status_code == 201, pdf_v1.text

        txt_v1 = self.client.post(
            f"/api/cases/{case_id}/documents/generate",
            headers=self.io1_hdr,
            json={"template_key": "technical_analysis_report", "file_format": "TXT"},
        )
        txt_v2 = self.client.post(
            f"/api/cases/{case_id}/documents/generate",
            headers=self.io1_hdr,
            json={"template_key": "technical_analysis_report", "file_format": "TXT"},
        )
        assert txt_v1.status_code == 201 and txt_v2.status_code == 201
        assert txt_v1.json()["version"] == 1
        assert txt_v2.json()["version"] == 2
        assert txt_v1.json()["file_name"] != txt_v2.json()["file_name"]

        # Verify FR-4.3 REPORT contains source file name, SHA-256 hash, and exact disclaimer
        dl_txt = self.client.get(f"/api/cases/{case_id}/documents/{txt_v1.json()['id']}/download", headers=self.io1_hdr)
        assert dl_txt.status_code == 200
        assert hashlib.sha256(dl_txt.content).hexdigest() == txt_v1.json()["sha256_hash"]
        report_text = dl_txt.content.decode("utf-8")
        assert "cdr_p6.csv" in report_text
        assert cdr_hash in report_text
        assert EXACT_REPORT_DISCLAIMER in report_text

        # Verify DOCX & PDF bytes are valid & non-empty inside output_folder_path
        dl_docx = self.client.get(f"/api/cases/{case_id}/documents/{docx_v1.json()['id']}/download", headers=self.io1_hdr)
        assert dl_docx.status_code == 200
        docx_path = out_dir / docx_v1.json()["file_name"]
        assert docx_path.exists()
        doc_obj = DocxDocument(str(docx_path))
        assert any(EXACT_REPORT_DISCLAIMER in p.text for p in doc_obj.paragraphs)

        dl_pdf = self.client.get(f"/api/cases/{case_id}/documents/{pdf_v1.json()['id']}/download", headers=self.io1_hdr)
        assert dl_pdf.status_code == 200 and dl_pdf.content.startswith(b"%PDF-")

        # 3. FR-4.3 EMAIL_DRAFT / LETTER must OMIT source file names, hashes, and report disclaimer;
        # FR-12.3 missing mandatory fields must return 400
        bad_email = self.client.post(
            f"/api/cases/{case_id}/documents/generate",
            headers=self.io1_hdr,
            json={"template_key": "bank_request_email_draft", "file_format": "TXT", "extra_fields": {}},
        )
        assert bad_email.status_code == 400

        email_ok = self.client.post(
            f"/api/cases/{case_id}/documents/generate",
            headers=self.io1_hdr,
            json={
                "template_key": "bank_request_email_draft",
                "file_format": "TXT",
                "extra_fields": {"recipient_bank": "State Bank of India", "account_reference": "XXXX7665"},
            },
        )
        assert email_ok.status_code == 201
        dl_email = self.client.get(f"/api/cases/{case_id}/documents/{email_ok.json()['id']}/download", headers=self.io1_hdr)
        email_text = dl_email.content.decode("utf-8")
        assert f"CR-P6-{self.suffix}" in email_text
        assert "cdr_p6.csv" not in email_text
        assert cdr_hash not in email_text
        assert EXACT_REPORT_DISCLAIMER not in email_text

        # Source evidence folder MUST remain 100% untouched (FR-4.2, FR-12.6)
        assert _snapshot_tree(folder) == before_snap

        # 4. Graceful OCR fallback when Tesseract binary is absent (FR-6)
        monkeypatch.setattr(ocr_mod.shutil, "which", lambda _name: None)
        monkeypatch.setattr(ocr_mod, "_WINDOWS_DEFAULT_TESSERACT", Path(self.temp_root / "missing_tesseract.exe"))
        ocr_resp = self.client.post(f"/api/cases/{case_id}/files/{scanned_file_id}/ocr", headers=self.io1_hdr)
        assert ocr_resp.status_code == 200
        assert ocr_resp.json()["status"] == "NEEDS_OCR"
        assert ocr_resp.json()["ocr_ran"] is False
        assert "Tesseract" in ocr_resp.json()["message"]

        # 5. Admin Anonymized Export strips ALL raw PII (FR-15.6)
        anon_resp = self.client.post("/api/admin/exports/anonymized", headers=self.admin_hdr)
        assert anon_resp.status_code == 200
        anon_text = anon_resp.content.decode("utf-8")
        for secret_pii in (
            "9840099887",
            "9000776655",
            "354891092837465",
            "UniqueTestPerson",
            "42 Secret Street",
            "9888-7777-6666",
            "60100998877665",
            "Show CDR for 9840099887",
        ):
            assert secret_pii not in anon_text, f"Leaked PII in anonymized export: {secret_pii}"

        # 6. Zero-PII audit log verification
        with SessionLocal() as db:
            audits = db.execute(select(AuditLog).where(AuditLog.case_id == uuid.UUID(case_id))).scalars().all()
            events = {a.event_type for a in audits}
            assert {"DOCUMENT_GENERATED", "DOCUMENT_DOWNLOADED", "OCR_RUN"}.issubset(events)
            admin_audits = db.execute(select(AuditLog).where(AuditLog.event_type == "ANONYMIZED_EXPORT")).scalars().all()
            assert len(admin_audits) >= 1
            blob = json.dumps([a.details_json for a in audits])
            for secret_pii in ("9840099887", "UniqueTestPerson", "60100998877665", "9888-7777-6666"):
                assert secret_pii not in blob

        # 7. Tamil (language='ta') PDF + DOCX + HTML generation check (Nirmala UI w:cs + clean HarfBuzz shaping)
        ta_pdf = self.client.post(
            f"/api/cases/{case_id}/documents/generate",
            headers=self.io1_hdr,
            json={"template_key": "case_summary_report", "file_format": "PDF", "language": "ta", "include_legal_refs": True},
        )
        assert ta_pdf.status_code == 201, ta_pdf.text
        ta_pdf_path = out_dir / ta_pdf.json()["file_name"]
        pdf_doc = pymupdf.open(str(ta_pdf_path))
        try:
            ta_text = "\n".join(pg.get_text("text") for pg in pdf_doc)
        finally:
            pdf_doc.close()
        assert "வழக்கு சுருக்க அறிக்கை" in ta_text
        assert EXACT_REPORT_DISCLAIMER in ta_text
        assert cdr_hash in ta_text

        ta_html = self.client.get(
            f"/api/cases/{case_id}/documents/{ta_pdf.json()['id']}/html",
            headers=self.io1_hdr,
        )
        assert ta_html.status_code == 200
        assert "வழக்கு சுருக்க அறிக்கை" in ta_html.text

        ta_docx = self.client.post(
            f"/api/cases/{case_id}/documents/generate",
            headers=self.io1_hdr,
            json={"template_key": "case_summary_report", "file_format": "DOCX", "language": "ta"},
        )
        assert ta_docx.status_code == 201, ta_docx.text
        ta_docx_path = out_dir / ta_docx.json()["file_name"]
        import zipfile
        with zipfile.ZipFile(str(ta_docx_path)) as zf:
            styles_xml = zf.read("word/styles.xml").decode("utf-8")
            doc_xml = zf.read("word/document.xml").decode("utf-8")
        assert 'w:cs="Nirmala UI"' in styles_xml
        assert 'w:cs="Nirmala UI"' in doc_xml
        assert "வழக்கு சுருக்க அறிக்கை" in doc_xml
