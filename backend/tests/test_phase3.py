"""Phase 3 automated tests: Deterministic CDR, IPDR, CAF (CSV+PDF), Bank (CSV+XLSX+PDF) parsers,
preamble/alias handling, malformed-row rejection, AES-GCM encryption & blind indexes,
scanned-PDF graceful flag, idempotency, RBAC, read-only guarantee, and zero-PII audit logs."""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import shutil
import tempfile
import uuid
from pathlib import Path

import fitz
import openpyxl
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app.auth.security import hash_password
from app.core.crypto import compute_blind_index, decrypt_value
from app.db.init_db import init_database
from app.db.models import (
    AuditLog,
    Case,
    ParseRejection,
    ParsedBankTxn,
    ParsedCAF,
    ParsedCDR,
    ParsedIPDR,
    User,
)
from app.db.session import SessionLocal
from app.main import app
from app.parsers.base import parse_amount, parse_datetime_deterministic, normalize_phone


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


def test_deterministic_normalizers():
    assert normalize_phone("+91 98765-43210") == "9876543210"
    assert normalize_phone("09876543210") == "9876543210"
    assert normalize_phone("VM-HDFCBK") == "VM-HDFCBK"
    assert str(parse_amount("₹1,25,000.50")) == "125000.50"
    assert str(parse_amount("Rs. 450.00 DR")) == "450.00"
    assert parse_amount("-") is None
    dt1 = parse_datetime_deterministic("15-11-2026 23:30:00")
    dt2 = parse_datetime_deterministic("2026-11-15 23:30:00")
    assert dt1 is not None and dt1 == dt2  # both IST -> same UTC instant


class TestPhase3ParsersAndAPI:
    @classmethod
    def setup_class(cls):
        init_database()
        cls.client = TestClient(app)
        cls.suffix = uuid.uuid4().hex[:8]
        cls.admin_name = f"p3_admin_{cls.suffix}"
        cls.io1_name = f"p3_io1_{cls.suffix}"
        cls.io2_name = f"p3_io2_{cls.suffix}"
        cls.admin_pwd = "Adm#" + secrets.token_hex(6)
        cls.io1_pwd = "Io1#" + secrets.token_hex(6)
        cls.io2_pwd = "Io2#" + secrets.token_hex(6)
        cls.temp_root = Path(tempfile.mkdtemp(prefix="tnp_p3_"))
        cls.created_case_ids: list[str] = []

        with SessionLocal() as db:
            cls.admin_user = User(
                username=cls.admin_name,
                full_name="Phase3 Admin",
                role="ADMIN",
                password_hash=hash_password(cls.admin_pwd),
                is_active=True,
                inactivity_timeout_min=30,
            )
            cls.io1_user = User(
                username=cls.io1_name,
                full_name="Phase3 IO 1",
                role="IO",
                password_hash=hash_password(cls.io1_pwd),
                is_active=True,
                inactivity_timeout_min=30,
            )
            cls.io2_user = User(
                username=cls.io2_name,
                full_name="Phase3 IO 2",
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

    def _build_fixture_folder(self) -> Path:
        folder = self.temp_root / f"evidence_{self.suffix}"
        folder.mkdir(parents=True, exist_ok=True)

        # 1. CDR CSV with 3 preamble lines, alias headers (A Party / B Party), mixed dates, CF flag, 2 bad rows
        (folder / "airtel_cdr.csv").write_text(
            "Operator: Airtel Tamil Nadu\n"
            "Circle: Tamil Nadu\n"
            "Generated: 2026-12-01\n"
            "A Party,B Party,Call Date Time,Duration,Call Type,IMEI,IMSI,Cell ID,Tower Location\n"
            "+91 9840011223,9000112233,01-12-2026 23:14:02,120,OUT,354891092837465,404450123456789,404-45-1234,T Nagar Chennai\n"
            "9000112233,9840011223,2026/12/02 02:15:00,02:30,CF,354891092837465,404450123456789,404-45-1235,Velachery Chennai\n"
            ",9840011223,2026-12-02 10:00:00,30,IN,354891092837465,404450123456789,404-45-1235,Velachery\n"
            "9840011223,9000445566,2026-12-02 11:00:00,-5,OUT,354891092837465,404450123456789,404-45-1235,Velachery\n",
            encoding="utf-8",
        )

        # 2. IPDR CSV with preamble & 1 invalid IP row
        (folder / "ipdr_airtel.csv").write_text(
            "ISP: Airtel Broadband\n\n"
            "MSISDN,Source IP,Source Port,Destination IP,Destination Port,Session Start,Session End,Data Volume Bytes,Public IP,NAT Port\n"
            "9840011223,10.1.1.5,54321,198.51.100.7,443,2026-12-01 22:00:00,2026-12-01 22:05:00,204800,103.21.244.88,45001\n"
            "9840011223,999.999.0.1,54322,198.51.100.8,443,2026-12-01 22:10:00,2026-12-01 22:15:00,1024,103.21.244.88,45002\n",
            encoding="utf-8",
        )

        # 3. CAF CSV with sensitive PII (ID number + address)
        (folder / "caf_jio.csv").write_text(
            "Operator: Jio\nCircle: Tamil Nadu\n\n"
            "Mobile Number,Subscriber Name,Father/Spouse Name,DOB,Address,ID Type,ID Number,ICCID,IMEI at Activation,Activation Date\n"
            "9840011223,Karthik Raja,Senthil Kumar,12-04-1992,\"12 Anna Nagar Chennai\",Aadhaar,9111-2222-3333,8991000012345678901,354891092837465,10-01-2024\n"
            ",,,12-04-1992,Missing Key Row,PAN,ABCDE1234F,,,\n",
            encoding="utf-8",
        )

        # 4. CAF Native PDF
        pdf_doc = fitz.open()
        page = pdf_doc.new_page()
        page.insert_text(
            (50, 72),
            "CUSTOMER APPLICATION FORM\n"
            "Mobile Number: 9000445566\n"
            "Subscriber Name: Priya Dharshini\n"
            "Father/Spouse Name: Natarajan K\n"
            "DOB: 05-08-1995\n"
            "Address: 88 RS Puram Coimbatore\n"
            "ID Type: Aadhaar\n"
            "ID Number: 9444-5555-6666\n"
            "ICCID: 8991450099887766554\n"
            "IMEI at Activation: 359000112233445\n"
            "Activation Date: 20/02/2025\n"
            "Operator: Airtel\n"
            "Circle: Tamil Nadu\n",
            fontsize=11,
        )
        pdf_doc.save(str(folder / "airtel_caf.pdf"))
        pdf_doc.close()

        # 5. Bank Statement CSV (SBI style with preamble & malformed row)
        (folder / "sbi_stmt.csv").write_text(
            "Bank Name: State Bank of India\n"
            "Account No: 50100987654321\n\n"
            "Txn Date,Particulars,Withdrawal,Deposit,Balance\n"
            "01/12/2026,UPI/CR/631234567890/MULE SENDER/OKSBI,,\"₹50,000.00\",\"75,000.00\"\n"
            "02-12-2026,IMPS/DR/631234567891/UNKNOWN BEN/HDFC,\"49,000.00\",,\"26,000.00\"\n"
            "INVALID_DATE,Bad row,500.00,,25500.00\n",
            encoding="utf-8",
        )

        # 6. Bank Statement XLSX (HDFC style)
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(["Bank Name: HDFC Bank"])
        ws.append(["Account No: 50100987654321"])
        ws.append([])
        ws.append(["Date", "Narration", "Debit", "Credit", "Closing Balance"])
        ws.append(["2026-12-03", "UPI/DR/639998887776/MERCHANT/YBL", 12500.50, None, 13499.50])
        wb.save(str(folder / "hdfc_stmt.xlsx"))
        wb.close()

        # 7. Scanned-only PDF (must be flagged NEEDS_OCR, never fail)
        scanned = fitz.open()
        scanned.new_page()  # blank image-like page with zero text layer
        scanned.save(str(folder / "scanned_bank.pdf"))
        scanned.close()

        return folder

    def test_full_parse_pipeline_encryption_idempotency_rbac_and_zero_pii_audit(self):
        folder = self._build_fixture_folder()
        before_snap = _snapshot_tree(folder)

        # Create & scan case
        c_resp = self.client.post(
            "/api/cases",
            headers=self.io1_hdr,
            json={
                "crime_number": f"CR-P3-{self.suffix}",
                "station": "CCB Chennai",
                "district": "Chennai",
                "evidence_folder_path": str(folder),
            },
        )
        assert c_resp.status_code == 201, c_resp.text
        case_id = c_resp.json()["id"]
        self.created_case_ids.append(case_id)

        scan = self.client.post(f"/api/cases/{case_id}/scan", headers=self.io1_hdr)
        assert scan.status_code == 200, scan.text
        by_name = {f["file_name"]: f for f in scan.json()["files"]}

        # Note: XLSX/PDF filename hints set record types automatically; ensure hdfc_stmt.xlsx -> BANK & airtel_caf.pdf -> CAF
        assert by_name["airtel_cdr.csv"]["detected_record_type"] == "CDR"
        assert by_name["ipdr_airtel.csv"]["detected_record_type"] == "IPDR"
        assert by_name["caf_jio.csv"]["detected_record_type"] == "CAF"
        assert by_name["airtel_caf.pdf"]["detected_record_type"] == "CAF"
        assert by_name["sbi_stmt.csv"]["detected_record_type"] == "BANK"
        assert by_name["hdfc_stmt.xlsx"]["detected_record_type"] == "BANK"
        assert by_name["scanned_bank.pdf"]["status"] == "NEEDS_OCR"

        # RBAC: ADMIN & IO2 denied 403 on all Phase 3 routes
        for hdr in (self.admin_hdr, self.io2_hdr):
            assert self.client.post(f"/api/cases/{case_id}/parse", headers=hdr).status_code == 403
            assert self.client.get(f"/api/cases/{case_id}/import-summary", headers=hdr).status_code == 403
            assert self.client.get(f"/api/cases/{case_id}/records/CDR", headers=hdr).status_code == 403
            assert self.client.get(f"/api/cases/{case_id}/rejections", headers=hdr).status_code == 403

        # Parse all READY files
        p_resp = self.client.post(f"/api/cases/{case_id}/parse", headers=self.io1_hdr)
        assert p_resp.status_code == 200, p_resp.text
        job = p_resp.json()
        assert job["status"] == "COMPLETED"
        assert job["files_completed"] == 6
        assert job["rows_parsed"] == 2 + 1 + 1 + 1 + 2 + 1  # 8 valid rows total
        assert job["rows_rejected"] == 2 + 1 + 1 + 1  # 5 malformed rows total

        # Source evidence folder strictly untouched (FR-4.2)
        assert _snapshot_tree(folder) == before_snap

        # Verify Import Summary API
        sum_resp = self.client.get(f"/api/cases/{case_id}/import-summary", headers=self.io1_hdr)
        assert sum_resp.status_code == 200
        summary = sum_resp.json()
        assert summary["counts_by_record_type"] == {"CDR": 2, "IPDR": 1, "CAF": 2, "BANK": 3}
        assert summary["needs_ocr_files"] == 1
        assert summary["total_rows_rejected"] == 5

        # Verify normalized CDR values + source_row provenance
        cdr_resp = self.client.get(f"/api/cases/{case_id}/records/CDR", headers=self.io1_hdr)
        assert cdr_resp.status_code == 200
        cdr_items = cdr_resp.json()["items"]
        assert len(cdr_items) == 2
        assert cdr_items[0]["calling_number"] == "9840011223"
        assert cdr_items[0]["source_row"] == 5  # 3 preamble + 1 header + row 1
        assert cdr_items[1]["duration_sec"] == 150  # 02:30
        assert cdr_items[1]["is_call_forwarded"] is True

        # Verify rejections tracked (never silently discarded)
        rej_resp = self.client.get(f"/api/cases/{case_id}/rejections", headers=self.io1_hdr)
        assert rej_resp.status_code == 200
        codes = {r["reason_code"] for r in rej_resp.json()}
        assert {"MISSING_NUMBER", "INVALID_DURATION", "INVALID_IP", "MISSING_SUBSCRIBER_KEY", "INVALID_TXN_DATE"}.issubset(codes)

        # Verify PII encryption & blind indexes in PostgreSQL directly (never plaintext!)
        with SessionLocal() as db:
            caf_rows = db.execute(select(ParsedCAF).where(ParsedCAF.case_id == uuid.UUID(case_id))).scalars().all()
            assert len(caf_rows) == 2
            jio_caf = next(r for r in caf_rows if r.phone_number == "9840011223")
            assert jio_caf.id_number_enc is not None and "9111-2222-3333" not in jio_caf.id_number_enc
            assert decrypt_value(jio_caf.id_number_enc) == "9111-2222-3333"
            assert jio_caf.id_number_bidx == compute_blind_index("911122223333")
            assert jio_caf.id_number_masked == "XXXXXXXXXX3333"
            assert jio_caf.address_enc is not None and "Anna Nagar" not in jio_caf.address_enc
            assert decrypt_value(jio_caf.address_enc) == "12 Anna Nagar Chennai"

            bank_rows = db.execute(select(ParsedBankTxn).where(ParsedBankTxn.case_id == uuid.UUID(case_id))).scalars().all()
            assert len(bank_rows) == 3
            assert all(b.account_no_enc is not None and "50100987654321" not in b.account_no_enc for b in bank_rows)
            assert len({b.account_no_bidx for b in bank_rows}) == 1  # SBI + HDFC match same blind index!
            assert all(b.account_no_masked == "XXXXXXXXXX4321" for b in bank_rows)

            # Rejections raw preview also encrypted inside DB
            rejs = db.execute(select(ParseRejection).where(ParseRejection.case_id == uuid.UUID(case_id))).scalars().all()
            assert all(r.raw_preview_enc is not None and "9840011223" not in r.raw_preview_enc for r in rejs)

            # Audit log contains zero raw PII
            audit_rows = db.execute(select(AuditLog).where(AuditLog.case_id == uuid.UUID(case_id))).scalars().all()
            audit_events = {a.event_type for a in audit_rows}
            assert {"PARSE_STARTED", "PARSE_COMPLETED"}.issubset(audit_events)
            audit_blob = json.dumps([a.details_json for a in audit_rows])
            for forbidden_pii in ("9840011223", "9111-2222-3333", "50100987654321", "Karthik Raja", "Priya Dharshini"):
                assert forbidden_pii not in audit_blob

        # Idempotent re-parse of a single file must not duplicate rows
        cdr_file_id = by_name["airtel_cdr.csv"]["id"]
        rep = self.client.post(f"/api/cases/{case_id}/files/{cdr_file_id}/parse", headers=self.io1_hdr)
        assert rep.status_code == 200
        with SessionLocal() as db:
            cdr_cnt = db.execute(text("SELECT count(*) FROM parsed_cdr WHERE case_id = :c"), {"c": case_id}).scalar()
            assert cdr_cnt == 2
