"""Phase 1 automated tests: Loopback guard, crypto/blind-index, Zero-PII logger, Auth/RBAC, Lock, and PostgreSQL Append-Only Audit Trigger."""

from __future__ import annotations

import secrets
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.auth.security import hash_password, verify_password
from app.core.config import Settings, get_settings
from app.core.crypto import compute_blind_index, decrypt_value, encrypt_value
from app.core.logging_config import redact_text
from app.db.init_db import init_database
from app.db.models import AuditLog, User, UserSession
from app.db.session import SessionLocal, engine
from app.main import app


def _postgres_reachable() -> bool:
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
    except Exception:
        return False


def test_loopback_config_enforcement():
    """NFR-SEC / FR-14.1 / FR-14.2: reject non-loopback app host, DB host, and Ollama URL."""
    with pytest.raises(ValidationError):
        Settings(app_host="0.0.0.0")
    with pytest.raises(ValidationError):
        Settings(postgres_host="192.168.1.50")
    with pytest.raises(ValidationError):
        Settings(ollama_base_url="https://api.example.com")

    s = get_settings()
    assert s.app_host in {"127.0.0.1", "localhost", "::1"}
    assert s.postgres_host in {"127.0.0.1", "localhost", "::1"}


def test_bcrypt_password_hashing():
    """FR-1.4: passwords stored as bcrypt hash, never plaintext."""
    pw = "Tnp@Test!" + secrets.token_hex(4)
    digest = hash_password(pw)
    assert digest.startswith("$2")
    assert pw not in digest
    assert verify_password(pw, digest) is True
    assert verify_password("wrong-password", digest) is False


def test_aes_gcm_encryption_and_blind_index():
    """NFR-SEC: field encryption round-trip and deterministic blind index."""
    secret_id = "1234-5678-9012"
    ct1 = encrypt_value(secret_id)
    ct2 = encrypt_value(secret_id)
    assert ct1 != ct2  # random nonce
    assert secret_id not in (ct1 or "")
    assert decrypt_value(ct1) == secret_id
    assert compute_blind_index("1234-5678-9012") == compute_blind_index(" 123456789012 ")


def test_zero_pii_log_redaction():
    """NFR-SEC: phone numbers, IMEIs, Aadhaar-like IDs, and emails scrubbed from log text."""
    raw = "Call from +91 9876543210 IMEI 354891092837465 email suspect@example.com id 1234 5678 9012"
    redacted = redact_text(raw)
    assert "9876543210" not in redacted
    assert "354891092837465" not in redacted
    assert "suspect@example.com" not in redacted
    assert "1234 5678 9012" not in redacted


def test_unauthenticated_access_returns_401():
    """FR-1.1: all protected endpoints deny unauthenticated callers."""
    client = TestClient(app)
    for method, path in [
        ("GET", "/api/auth/me"),
        ("GET", "/api/cases"),
        ("POST", "/api/chat"),
        ("POST", "/api/files/parse"),
        ("POST", "/api/documents/generate"),
        ("POST", "/api/analysis/query"),
        ("GET", "/api/admin/users"),
        ("GET", "/api/admin/audit"),
    ]:
        resp = client.request(method, path)
        assert resp.status_code == 401, f"Expected 401 for {method} {path}, got {resp.status_code}"


def test_no_audit_mutation_routes_registered():
    """FR-13.2: API must never expose PUT/PATCH/DELETE endpoints on audit logs."""
    for route in app.routes:
        path = getattr(route, "path", "")
        methods = getattr(route, "methods", set())
        if "/audit" in path:
            assert not (methods & {"PUT", "PATCH", "DELETE"}), f"Forbidden method {methods} on {path}"


requires_pg = pytest.mark.skipif(
    not _postgres_reachable(),
    reason="Local PostgreSQL password not yet configured in backend/.env",
)


@requires_pg
class TestWithLocalPostgres:
    @classmethod
    def setup_class(cls):
        init_database()
        cls.client = TestClient(app)
        cls.suffix = uuid.uuid4().hex[:8]
        cls.admin_username = f"pytest_admin_{cls.suffix}"
        cls.io_username = f"pytest_io_{cls.suffix}"
        cls.admin_pwd = "Admin#" + secrets.token_hex(6)
        cls.io_pwd = "Officer#" + secrets.token_hex(6)

        with SessionLocal() as db:
            cls.admin_user = User(
                username=cls.admin_username,
                full_name="Pytest Admin",
                role="ADMIN",
                password_hash=hash_password(cls.admin_pwd),
                is_active=True,
                inactivity_timeout_min=30,
            )
            cls.io_user = User(
                username=cls.io_username,
                full_name="Pytest IO",
                role="IO",
                password_hash=hash_password(cls.io_pwd),
                is_active=True,
                inactivity_timeout_min=30,
            )
            db.add_all([cls.admin_user, cls.io_user])
            db.commit()
            db.refresh(cls.admin_user)
            db.refresh(cls.io_user)

    @classmethod
    def teardown_class(cls):
        with SessionLocal() as db:
            db.execute(text("DELETE FROM user_sessions WHERE user_id IN (:a, :b)"), {"a": cls.admin_user.id, "b": cls.io_user.id})
            db.execute(text("DELETE FROM users WHERE id IN (:a, :b)"), {"a": cls.admin_user.id, "b": cls.io_user.id})
            db.commit()

    def _login(self, username: str, password: str) -> str:
        resp = self.client.post("/api/auth/login", json={"username": username, "password": password})
        assert resp.status_code == 200, resp.text
        return resp.json()["access_token"]

    def test_health_connected(self):
        resp = self.client.get("/api/health")
        assert resp.status_code == 200
        assert resp.json()["database"] == "connected"
        assert resp.json()["offline_mode"] is True

    def test_rbac_strict_backend_enforcement(self):
        """FR-1.3: ADMIN denied 403 on IO routes; IO denied 403 on ADMIN routes."""
        admin_tok = self._login(self.admin_username, self.admin_pwd)
        io_tok = self._login(self.io_username, self.io_pwd)

        admin_hdr = {"Authorization": f"Bearer {admin_tok}"}
        io_hdr = {"Authorization": f"Bearer {io_tok}"}

        # Real Phase 2 endpoint: IO gets 200, ADMIN gets 403
        assert self.client.get("/api/cases", headers=admin_hdr).status_code == 403
        assert self.client.get("/api/cases", headers=io_hdr).status_code == 200

        # Remaining Phase 3-6 stubs: ADMIN gets 403, IO gets 501
        for method, path in [
            ("POST", "/api/chat"),
            ("POST", "/api/files/parse"),
            ("POST", "/api/documents/generate"),
            ("POST", "/api/analysis/query"),
        ]:
            assert self.client.request(method, path, headers=admin_hdr).status_code == 403
            assert self.client.request(method, path, headers=io_hdr).status_code == 501

        for method, path in [
            ("GET", "/api/admin/users"),
            ("GET", "/api/admin/audit"),
            ("GET", "/api/admin/audit/export?format=json"),
        ]:
            assert self.client.request(method, path, headers=io_hdr).status_code == 403
            assert self.client.request(method, path, headers=admin_hdr).status_code == 200

    def test_inactivity_lock_and_password_unlock(self):
        """FR-1.4: Locked session returns 423 until unlocked with correct password."""
        tok = self._login(self.io_username, self.io_pwd)
        hdr = {"Authorization": f"Bearer {tok}"}

        # Simulate inactivity past timeout directly in DB
        with SessionLocal() as db:
            sess = db.query(UserSession).filter(UserSession.user_id == self.io_user.id, UserSession.is_revoked.is_(False)).order_by(UserSession.created_at.desc()).first()
            sess.last_activity_at = datetime.now(timezone.utc) - timedelta(minutes=31)
            db.commit()

        assert self.client.get("/api/cases", headers=hdr).status_code == 423
        assert self.client.post("/api/auth/unlock", headers=hdr, json={"password": "wrong"}).status_code == 401
        assert self.client.post("/api/auth/unlock", headers=hdr, json={"password": self.io_pwd}).status_code == 200
        # Unlocked again (reaches real Phase 2 endpoint instead of 423)
        assert self.client.get("/api/cases", headers=hdr).status_code == 200

    def test_audit_log_append_only_trigger(self):
        """FR-13.2: UPDATE and DELETE on audit_logs MUST fail at the PostgreSQL trigger level."""
        with SessionLocal() as db:
            entry = AuditLog(
                event_type="PYTEST_IMMUTABLE_CHECK",
                username=self.admin_username,
                role="ADMIN",
                computer_name="pytest-host",
                details_json={"check": True},
            )
            db.add(entry)
            db.commit()
            db.refresh(entry)
            target_id = entry.id

        with SessionLocal() as db:
            with pytest.raises(DBAPIError, match="append-only"):
                db.execute(
                    text("UPDATE audit_logs SET event_type = 'TAMPERED' WHERE id = :id"),
                    {"id": target_id},
                )
                db.commit()
            db.rollback()

            with pytest.raises(DBAPIError, match="append-only"):
                db.execute(text("DELETE FROM audit_logs WHERE id = :id"), {"id": target_id})
                db.commit()
            db.rollback()
