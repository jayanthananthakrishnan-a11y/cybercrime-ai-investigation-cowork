"""Zero-PII structured JSON logging (NFR-SEC: no case data written to logs outside the database)."""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from typing import Any

from app.core.config import get_settings

SENSITIVE_KEYS = frozenset(
    {
        "password",
        "password_hash",
        "current_password",
        "new_password",
        "token",
        "authorization",
        "cookie",
        "phone",
        "phone_number",
        "calling_number",
        "called_number",
        "imei",
        "imsi",
        "account_no",
        "bank_account",
        "upi_ref_no",
        "narration",
        "address",
        "id_number",
        "subscriber_name",
        "father_spouse_name",
        "prompt",
        "message",
        "chat",
        "content",
        "body",
        "raw_preview",
        "raw_row",
        "extracted_text",
    }
)

_REDACTION_PATTERNS = [
    # Bearer / opaque tokens
    (re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._\-]{12,}"), r"\1[REDACTED]"),
    # 15-digit IMEI / IMSI
    (re.compile(r"\b\d{14,16}\b"), "[REDACTED_ID15]"),
    # 12-digit Aadhaar-like numbers
    (re.compile(r"\b\d{4}[\s\-]?\d{4}[\s\-]?\d{4}\b"), "[REDACTED_ID12]"),
    # Indian mobile numbers (+91 or 10-digit starting 6-9)
    (re.compile(r"(?:\+91[\s\-]?)?\b[6-9]\d{9}\b"), "[REDACTED_PHONE]"),
    # Email addresses
    (re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b"), "[REDACTED_EMAIL]"),
]


def redact_text(text: str) -> str:
    redacted = text
    for pattern, repl in _REDACTION_PATTERNS:
        redacted = pattern.sub(repl, redacted)
    return redacted


def _sanitize_value(key: str, value: Any) -> Any:
    if key.lower() in SENSITIVE_KEYS:
        return "[REDACTED]"
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, dict):
        return {k: _sanitize_value(str(k), v) for k, v in value.items()}
    if isinstance(value, list):
        return [_sanitize_value(key, item) for item in value]
    return value


class ZeroPIIJsonFormatter(logging.Formatter):
    """Formats operational events as single-line JSON with PII scrubbed."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "msg": redact_text(record.getMessage()),
        }
        extra = getattr(record, "safe_extra", None)
        if isinstance(extra, dict):
            payload["meta"] = {k: _sanitize_value(str(k), v) for k, v in extra.items()}
        if record.exc_info:
            exc_type = record.exc_info[0].__name__ if record.exc_info[0] else "Exception"
            # Log exception class name only to avoid leaking DB row values in tracebacks (NFR-SEC)
            payload["error_type"] = exc_type
        return json.dumps(payload, ensure_ascii=False)


def configure_logging() -> None:
    settings = get_settings()
    settings.ensure_directories()

    root = logging.getLogger("tnp_cowork")
    if root.handlers:
        return
    root.setLevel(logging.INFO)
    formatter = ZeroPIIJsonFormatter()

    console = logging.StreamHandler()
    console.setFormatter(formatter)
    root.addHandler(console)

    log_file = settings.logs_dir / "app.jsonl"
    file_handler = RotatingFileHandler(
        log_file, maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8"
    )
    file_handler.setFormatter(formatter)
    root.addHandler(file_handler)
    root.propagate = False
