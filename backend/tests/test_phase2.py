"""Phase 2 automated tests: Case CRUD + RBAC, Read-Only Folder Scanning, Chunked SHA-256,
Symlink/Error Handling, Output-Folder Exclusion, Record-Type Override, and Tamper/Missing Detection."""

from __future__ import annotations

import hashlib
import os
import secrets
import shutil
import tempfile
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app.auth.security import hash_password
from app.core.config import get_settings
from app.db.init_db import init_database
from app.db.models import AuditLog, Case, CaseFile, User
from app.db.session import SessionLocal
from app.main import app
from app.services.integrity import (
    DEFAULT_CHUNK_SIZE,
    EvidencePathError,
    compute_file_sha256_chunked,
    validate_evidence_folder,
)
from app.services.folder_scanner import get_forbidden_roots


def _snapshot_tree(root: Path) -> dict[str, tuple[int, int, str]]:
    """Capture (size, mtime_ns, sha256) of every regular file under root for read-only assertions."""
    snap: dict[str, tuple[int, int, str]] = {}
    for dirpath, _dirnames, filenames in os.walk(root, followlinks=False):
        for fname in filenames:
            p = Path(dirpath) / fname
            if p.is_symlink():
                continue
            st = p.stat()
            snap[p.relative_to(root).as_posix()] = (
                st.st_size,
                st.st_mtime_ns,
                hashlib.sha256(p.read_bytes()).hexdigest(),
            )
    return snap


def test_chunked_sha256_matches_full_hash(tmp_path: Path):
    """FR-4.1: Streaming chunked SHA-256 matches full-file digest on multi-chunk (>2.5 MiB) file."""
    data = os.urandom(int(DEFAULT_CHUNK_SIZE * 2.5) + 123)
    target = tmp_path / "large_cdr.bin"
    target.write_bytes(data)

    streamed_hex, total_bytes = compute_file_sha256_chunked(target, chunk_size=DEFAULT_CHUNK_SIZE)
    assert total_bytes == len(data)
    assert streamed_hex == hashlib.sha256(data).hexdigest()


def test_validate_evidence_folder_rejects_system_and_invalid_paths(tmp_path: Path):
    """FR-2.2 & FR-12.6: Reject missing paths, files, relative paths, and system-managed output dirs."""
    forbidden = get_forbidden_roots()

    with pytest.raises(EvidencePathError):
        validate_evidence_folder("", forbidden)
    with pytest.raises(EvidencePathError):
        validate_evidence_folder("relative/folder", forbidden)
    with pytest.raises(EvidencePathError):
        validate_evidence_folder(str(tmp_path / "does_not_exist"), forbidden)

    plain_file = tmp_path / "not_a_dir.csv"
    plain_file.write_text("a,b\n1,2\n", encoding="utf-8")
    with pytest.raises(EvidencePathError):
        validate_evidence_folder(str(plain_file), forbidden)

    settings = get_settings()
    nested_output = settings.outputs_dir / "pytest_nested_check"
    nested_output.mkdir(parents=True, exist_ok=True)
    try:
        with pytest.raises(EvidencePathError, match="FR-12.6"):
            validate_evidence_folder(str(settings.outputs_dir), forbidden)
        with pytest.raises(EvidencePathError, match="FR-12.6"):
            validate_evidence_folder(str(nested_output), forbidden)
    finally:
        shutil.rmtree(nested_output, ignore_errors=True)


class TestPhase2WithLocalPostgres:
    @classmethod
    def setup_class(cls):
        init_database()
        cls.client = TestClient(app)
        cls.suffix = uuid.uuid4().hex[:8]
        cls.admin_name = f"p2_admin_{cls.suffix}"
        cls.io1_name = f"p2_io1_{cls.suffix}"
        cls.io2_name = f"p2_io2_{cls.suffix}"
        cls.admin_pwd = "Adm#" + secrets.token_hex(6)
        cls.io1_pwd = "Io1#" + secrets.token_hex(6)
        cls.io2_pwd = "Io2#" + secrets.token_hex(6)
        cls.temp_root = Path(tempfile.mkdtemp(prefix="tnp_p2_"))
        cls.created_case_ids: list[str] = []

        with SessionLocal() as db:
            cls.admin_user = User(
                username=cls.admin_name,
                full_name="Phase2 Admin",
                role="ADMIN",
                password_hash=hash_password(cls.admin_pwd),
                is_active=True,
                inactivity_timeout_min=30,
            )
            cls.io1_user = User(
                username=cls.io1_name,
                full_name="Phase2 IO 1",
                role="IO",
                password_hash=hash_password(cls.io1_pwd),
                is_active=True,
                inactivity_timeout_min=30,
            )
            cls.io2_user = User(
                username=cls.io2_name,
                full_name="Phase2 IO 2",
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

        cls.admin_hdr = cls._login_hdr(cls.admin_name, cls.admin_pwd)
        cls.io1_hdr = cls._login_hdr(cls.io1_name, cls.io1_pwd)
        cls.io2_hdr = cls._login_hdr(cls.io2_name, cls.io2_pwd)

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
    def _login_hdr(cls, username: str, password: str) -> dict[str, str]:
        resp = cls.client.post("/api/auth/login", json={"username": username, "password": password})
        assert resp.status_code == 200, resp.text
        return {"Authorization": f"Bearer {resp.json()['access_token']}"}

    def _create_evidence_fixture(self, name: str) -> Path:
        folder = self.temp_root / name
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "cdr_airtel.csv").write_text(
            "Operator: Airtel Tamil Nadu\nGenerated: 2026-12-01\n\n"
            "Calling Number,Called Number,Date Time,Duration,Call Type,IMEI,IMSI,Cell ID,Tower Location\n"
            "9876543210,9123456789,2026-12-01 23:14:02,120,OUT,354891092837465,404450123456789,404-45-1234,T Nagar Chennai\n",
            encoding="utf-8",
        )
        (folder / "ipdr_sample.csv").write_text(
            "Source IP,Source Port,Destination IP,Destination Port,Session Start,Session End,Data Volume,Public IP\n"
            "10.1.1.5,54321,198.51.100.7,443,2026-12-01 22:00:00,2026-12-01 22:05:00,204800,103.21.244.10\n",
            encoding="utf-8",
        )
        (folder / "caf_subscriber.csv").write_text(
            "Subscriber Name,Father/Spouse Name,DOB,Address,ICCID,Activation Date,Operator,Circle\n"
            "Karthik Raja,Senthil Kumar,1992-04-12,Anna Nagar Chennai,8991000012345678901,2024-01-10,Jio,TN\n",
            encoding="utf-8",
        )
        (folder / "sbi_stmt.csv").write_text(
            "Txn Date,Narration,Debit,Credit,Balance,UPI Ref\n"
            "2026-12-01,UPI/CR/123456789012/RAHUL,,50000.00,75000.00,123456789012\n",
            encoding="utf-8",
        )
        (folder / "scan_id.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 64)
        import pymupdf

        native_pdf = pymupdf.open()
        p = native_pdf.new_page()
        p.insert_text((50, 72), "Customer Application Form Subscriber Name: Test User\nMobile Number: 9876543210\n", fontsize=11)
        native_pdf.save(str(folder / "text_layer.pdf"))
        native_pdf.close()

        scanned_pdf = pymupdf.open()
        scanned_pdf.new_page()
        scanned_pdf.save(str(folder / "scanned_only.pdf"))
        scanned_pdf.close()
        (folder / "unknown.exe").write_bytes(b"MZ" + b"\x00" * 64)
        (folder / "corrupt.xlsx").write_bytes(b"NOT_A_ZIP_FILE")
        return folder

    def test_case_crud_rbac_and_audit(self):
        """FR-2.1–2.3, FR-1.3, FR-13.1: CRUD, strict IO ownership isolation, Admin management view, audit events."""
        folder = self._create_evidence_fixture(f"case_crud_{self.suffix}")

        # Create case by IO1
        resp = self.client.post(
            "/api/cases",
            headers=self.io1_hdr,
            json={
                "crime_number": f"CR-{self.suffix}-01",
                "incident_date": "2026-12-01",
                "station": "CCB Chennai",
                "district": "Chennai",
                "description": "Online UPI phishing investigation",
                "evidence_folder_path": str(folder),
            },
        )
        assert resp.status_code == 201, resp.text
        case_data = resp.json()
        case_id = case_data["id"]
        self.created_case_ids.append(case_id)
        assert case_data["status"] == "OPEN"
        assert case_data["evidence_folder_path"] == str(folder.resolve())
        # System output folder must be separate from evidence folder (FR-12.6)
        assert Path(case_data["output_folder_path"]).resolve() != folder.resolve()

        # Duplicate crime_number + station for same IO rejected with 409
        dup = self.client.post(
            "/api/cases",
            headers=self.io1_hdr,
            json={
                "crime_number": f"CR-{self.suffix}-01",
                "station": "CCB Chennai",
                "district": "Chennai",
            },
        )
        assert dup.status_code == 409

        # Cannot reassign already-assigned folder (FR-2.2)
        reassign = self.client.post(
            f"/api/cases/{case_id}/assign-folder",
            headers=self.io1_hdr,
            json={"evidence_folder_path": str(folder)},
        )
        assert reassign.status_code == 409

        # IO2 cannot access or update IO1's case (strict ownership RBAC)
        assert self.client.get(f"/api/cases/{case_id}", headers=self.io2_hdr).status_code == 403
        assert (
            self.client.patch(
                f"/api/cases/{case_id}",
                headers=self.io2_hdr,
                json={"status": "CLOSED"},
            ).status_code
            == 403
        )
        assert self.client.post(f"/api/cases/{case_id}/scan", headers=self.io2_hdr).status_code == 403
        assert self.client.get("/api/cases", headers=self.io2_hdr).json() == []

        # ADMIN receives 403 on IO case endpoints, 200 on read-only /api/admin/cases
        assert self.client.get(f"/api/cases/{case_id}", headers=self.admin_hdr).status_code == 403
        assert self.client.post(f"/api/cases/{case_id}/scan", headers=self.admin_hdr).status_code == 403
        admin_cases = self.client.get("/api/admin/cases", headers=self.admin_hdr)
        assert admin_cases.status_code == 200
        assert any(c["id"] == case_id and c["owner_username"] == self.io1_name for c in admin_cases.json())

        # IO1 views detail and updates status
        detail = self.client.get(f"/api/cases/{case_id}", headers=self.io1_hdr)
        assert detail.status_code == 200
        upd = self.client.patch(
            f"/api/cases/{case_id}",
            headers=self.io1_hdr,
            json={"status": "UNDER_ANALYSIS", "description": "Updated note"},
        )
        assert upd.status_code == 200
        assert upd.json()["status"] == "UNDER_ANALYSIS"

        # Verify audit events written without dropping anything
        with SessionLocal() as db:
            events = set(
                db.execute(
                    select(AuditLog.event_type).where(AuditLog.case_id == uuid.UUID(case_id))
                ).scalars().all()
            )
        assert {"CASE_CREATED", "FOLDER_ASSIGNED", "CASE_ACCESSED", "CASE_UPDATED"}.issubset(events)

    def test_readonly_scan_detection_override_and_tamper_detection(self):
        """FR-3.1–3.5, FR-4.1–4.2: Read-only guarantee, detection, override, tamper & missing file audit."""
        folder = self._create_evidence_fixture(f"case_scan_{self.suffix}")
        before_snap = _snapshot_tree(folder)

        resp = self.client.post(
            "/api/cases",
            headers=self.io1_hdr,
            json={
                "crime_number": f"CR-{self.suffix}-02",
                "station": "Cyber Cell Coimbatore",
                "district": "Coimbatore",
            },
        )
        assert resp.status_code == 201
        case_id = resp.json()["id"]
        self.created_case_ids.append(case_id)

        assign = self.client.post(
            f"/api/cases/{case_id}/assign-folder",
            headers=self.io1_hdr,
            json={"evidence_folder_path": str(folder)},
        )
        assert assign.status_code == 200

        scan = self.client.post(f"/api/cases/{case_id}/scan", headers=self.io1_hdr)
        assert scan.status_code == 200, scan.text
        summary = scan.json()
        assert summary["files_total"] == 9
        assert summary["files_new"] == 9
        assert summary["files_ready"] == 5  # cdr, ipdr, caf, bank, text_layer.pdf
        assert summary["files_needs_ocr"] == 2  # scan_id.png, scanned_only.pdf
        assert summary["files_unsupported"] == 2  # unknown.exe, corrupt.xlsx
        assert summary["hash_mismatches"] == 0
        assert summary["missing_files"] == 0

        # Verify source files completely untouched (size, mtime_ns, SHA-256) (FR-4.2)
        after_snap = _snapshot_tree(folder)
        assert after_snap == before_snap

        # Verify exact classification + raw-byte SHA-256 match
        by_name = {f["file_name"]: f for f in summary["files"]}
        assert by_name["cdr_airtel.csv"]["detected_record_type"] == "CDR"
        assert by_name["ipdr_sample.csv"]["detected_record_type"] == "IPDR"
        assert by_name["caf_subscriber.csv"]["detected_record_type"] == "CAF"
        assert by_name["sbi_stmt.csv"]["detected_record_type"] == "BANK"
        assert by_name["text_layer.pdf"]["detected_file_kind"] == "NATIVE_PDF"
        assert by_name["scanned_only.pdf"]["detected_file_kind"] == "SCANNED_PDF"
        assert by_name["scanned_only.pdf"]["status"] == "NEEDS_OCR"
        assert by_name["scan_id.png"]["detected_file_kind"] == "IMAGE"
        assert by_name["corrupt.xlsx"]["status"] == "UNSUPPORTED"

        orig_cdr_hash = before_snap["cdr_airtel.csv"][2]
        assert by_name["cdr_airtel.csv"]["sha256_hash"] == orig_cdr_hash

        # Record-type override (FR-3.4)
        cdr_id = by_name["cdr_airtel.csv"]["id"]
        ov = self.client.patch(
            f"/api/cases/{case_id}/files/{cdr_id}",
            headers=self.io1_hdr,
            json={"record_type": "OTHER"},
        )
        assert ov.status_code == 200
        assert ov.json()["effective_record_type"] == "OTHER"
        assert ov.json()["detected_record_type"] == "CDR"

        # Tamper with cdr_airtel.csv and delete ipdr_sample.csv -> verify detects BOTH!
        (folder / "cdr_airtel.csv").write_text(
            (folder / "cdr_airtel.csv").read_text(encoding="utf-8") + "TAMPERED_LINE\n",
            encoding="utf-8",
        )
        (folder / "ipdr_sample.csv").unlink()

        verify = self.client.post(f"/api/cases/{case_id}/verify-integrity", headers=self.io1_hdr)
        assert verify.status_code == 200, verify.text
        vsum = verify.json()
        assert vsum["hash_mismatches"] == 1
        assert vsum["missing_files"] == 1

        v_by_name = {f["file_name"]: f for f in vsum["files"]}
        assert v_by_name["cdr_airtel.csv"]["status"] == "HASH_MISMATCH"
        assert v_by_name["cdr_airtel.csv"]["previous_sha256_hash"] == orig_cdr_hash
        assert v_by_name["cdr_airtel.csv"]["sha256_hash"] != orig_cdr_hash
        assert v_by_name["ipdr_sample.csv"]["status"] == "MISSING"
        assert v_by_name["ipdr_sample.csv"]["is_missing"] is True

        with SessionLocal() as db:
            events = set(
                db.execute(
                    select(AuditLog.event_type).where(AuditLog.case_id == uuid.UUID(case_id))
                ).scalars().all()
            )
        assert {"FOLDER_SCAN", "RECORD_TYPE_OVERRIDDEN", "INTEGRITY_VERIFIED", "HASH_MISMATCH", "FILE_MISSING"}.issubset(events)

    def test_symlink_and_permission_error_handling(self, monkeypatch):
        """FR-3.5: Symlinks and permission errors are recorded cleanly without crashing the scan."""
        folder = self.temp_root / f"case_errors_{self.suffix}"
        folder.mkdir(parents=True, exist_ok=True)
        good_file = folder / "valid_cdr.csv"
        good_file.write_text("Calling Number,Called Number,IMEI\n9876543210,9123456789,123456789012345\n", encoding="utf-8")
        locked_file = folder / "unreadable.csv"
        locked_file.write_text("secret\n", encoding="utf-8")
        link_file = folder / "sym_link.csv"

        resp = self.client.post(
            "/api/cases",
            headers=self.io1_hdr,
            json={
                "crime_number": f"CR-{self.suffix}-03",
                "station": "Cyber Cell Madurai",
                "district": "Madurai",
                "evidence_folder_path": str(folder),
            },
        )
        assert resp.status_code == 201
        case_id = resp.json()["id"]
        self.created_case_ids.append(case_id)

        # Simulate symlink detection (works reliably even without Windows Developer Mode symlink privilege)
        from app.services import folder_scanner as scanner_mod

        real_is_symlink = scanner_mod.is_symlink_or_reparse
        link_file.write_text("placeholder symlink target\n", encoding="utf-8")

        def fake_is_symlink(path: Path) -> bool:
            if path.name == "sym_link.csv":
                return True
            return real_is_symlink(path)

        real_hash = scanner_mod.compute_file_sha256_chunked

        def fake_hash(path: Path):
            if path.name == "unreadable.csv":
                raise PermissionError("Simulated OS permission denial")
            return real_hash(path)

        monkeypatch.setattr(scanner_mod, "is_symlink_or_reparse", fake_is_symlink)
        monkeypatch.setattr(scanner_mod, "compute_file_sha256_chunked", fake_hash)

        scan = self.client.post(f"/api/cases/{case_id}/scan", headers=self.io1_hdr)
        assert scan.status_code == 200, scan.text
        summary = scan.json()
        assert summary["files_total"] == 3
        assert summary["files_ready"] == 1
        assert summary["files_failed"] == 1
        assert summary["files_skipped_symlink"] == 1

        by_name = {f["file_name"]: f for f in summary["files"]}
        assert by_name["valid_cdr.csv"]["status"] == "READY"
        assert by_name["unreadable.csv"]["status"] == "FAILED"
        assert by_name["unreadable.csv"]["sha256_hash"] is None
        assert by_name["sym_link.csv"]["status"] == "SKIPPED_SYMLINK"
        assert by_name["sym_link.csv"]["detected_file_kind"] == "SYMLINK"
        assert by_name["sym_link.csv"]["sha256_hash"] is None
