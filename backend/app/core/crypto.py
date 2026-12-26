"""Field-level encryption (AES-256-GCM) with Windows DPAPI key protection and HMAC-SHA256 blind indexing (NFR-SEC)."""

from __future__ import annotations

import base64
import ctypes
import hashlib
import hmac
import os
import sys
from ctypes import wintypes
from pathlib import Path
from typing import Optional

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.config import get_settings

_KEY_BYTES = 32
_NONCE_BYTES = 12
_KEY_VERSION_PREFIX = "v1:"


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_char)),
    ]


def _dpapi_protect(data: bytes) -> bytes:
    """Protect bytes using Windows DPAPI (current user scope)."""
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    in_buf = ctypes.create_string_buffer(data, len(data))
    in_blob = _DATA_BLOB(len(data), in_buf)
    out_blob = _DATA_BLOB()
    ok = crypt32.CryptProtectData(
        ctypes.byref(in_blob),
        "TNPCybercrimeCoWorkMasterKey",
        None,
        None,
        None,
        0,
        ctypes.byref(out_blob),
    )
    if not ok:
        raise OSError("Windows DPAPI CryptProtectData failed")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


def _dpapi_unprotect(data: bytes) -> bytes:
    """Unprotect bytes using Windows DPAPI (current user scope)."""
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    in_buf = ctypes.create_string_buffer(data, len(data))
    in_blob = _DATA_BLOB(len(data), in_buf)
    out_blob = _DATA_BLOB()
    ok = crypt32.CryptUnprotectData(
        ctypes.byref(in_blob),
        None,
        None,
        None,
        None,
        0,
        ctypes.byref(out_blob),
    )
    if not ok:
        raise OSError("Windows DPAPI CryptUnprotectData failed")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


def _load_or_create_master_key() -> bytes:
    settings = get_settings()
    if settings.master_key_b64.strip():
        key = base64.b64decode(settings.master_key_b64.strip())
        if len(key) != _KEY_BYTES:
            raise ValueError("MASTER_KEY_B64 must decode to exactly 32 bytes")
        return key

    key_file: Path = settings.secrets_dir / (
        "master.key.dpapi" if sys.platform == "win32" else "master.key"
    )
    if key_file.exists():
        raw = key_file.read_bytes()
        if sys.platform == "win32":
            key = _dpapi_unprotect(raw)
        else:
            key = base64.b64decode(raw)
        if len(key) != _KEY_BYTES:
            raise ValueError("Stored master key length is invalid")
        return key

    new_key = os.urandom(_KEY_BYTES)
    settings.ensure_directories()
    if sys.platform == "win32":
        key_file.write_bytes(_dpapi_protect(new_key))
    else:
        key_file.write_bytes(base64.b64encode(new_key))
        os.chmod(key_file, 0o600)
    return new_key


def _derive_subkey(domain: bytes) -> bytes:
    master = _load_or_create_master_key()
    return hmac.new(master, domain, hashlib.sha256).digest()


def encrypt_value(plaintext: Optional[str]) -> Optional[str]:
    """Encrypt a sensitive string with AES-256-GCM; returns versioned base64 string."""
    if plaintext is None:
        return None
    enc_key = _derive_subkey(b"tnp-cowork:aes-gcm-field-key:v1")
    nonce = os.urandom(_NONCE_BYTES)
    ct = AESGCM(enc_key).encrypt(nonce, plaintext.encode("utf-8"), None)
    return _KEY_VERSION_PREFIX + base64.b64encode(nonce + ct).decode("ascii")


def decrypt_value(ciphertext: Optional[str]) -> Optional[str]:
    """Decrypt a versioned AES-256-GCM string."""
    if ciphertext is None:
        return None
    if not ciphertext.startswith(_KEY_VERSION_PREFIX):
        raise ValueError("Unsupported ciphertext format")
    raw = base64.b64decode(ciphertext[len(_KEY_VERSION_PREFIX) :])
    nonce, ct = raw[:_NONCE_BYTES], raw[_NONCE_BYTES:]
    enc_key = _derive_subkey(b"tnp-cowork:aes-gcm-field-key:v1")
    pt = AESGCM(enc_key).decrypt(nonce, ct, None)
    return pt.decode("utf-8")


def compute_blind_index(value: Optional[str]) -> Optional[str]:
    """Compute a deterministic HMAC-SHA256 blind index for exact matching on encrypted PII."""
    if value is None:
        return None
    normalized = "".join(ch for ch in value.strip().upper() if ch.isalnum())
    if not normalized:
        return None
    idx_key = _derive_subkey(b"tnp-cowork:blind-index-key:v1")
    return hmac.new(idx_key, normalized.encode("utf-8"), hashlib.sha256).hexdigest()


def sha256_bytes(data: bytes) -> str:
    """Compute SHA-256 hex digest of raw bytes."""
    return hashlib.sha256(data).hexdigest()
