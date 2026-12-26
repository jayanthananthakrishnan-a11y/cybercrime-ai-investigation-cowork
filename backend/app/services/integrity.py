"""Read-only evidence integrity helpers and chunked SHA-256 hashing (FR-4.1, FR-4.2, FR-12.6)."""

from __future__ import annotations

import hashlib
import os
import stat
from pathlib import Path
from typing import Iterable

DEFAULT_CHUNK_SIZE = 1024 * 1024  # 1 MiB streaming reads


class EvidencePathError(ValueError):
    """Raised when an evidence folder path is invalid, unreadable, or forbidden."""


def is_within_root(candidate: Path, root: Path) -> bool:
    """Return True if candidate path equals or lies inside root (case-insensitive on Windows)."""
    cand_norm = os.path.normcase(str(candidate.resolve(strict=False)))
    root_norm = os.path.normcase(str(root.resolve(strict=False)))
    try:
        return os.path.commonpath([cand_norm, root_norm]) == root_norm
    except ValueError:
        return False


def is_symlink_or_reparse(path: Path) -> bool:
    """Detect POSIX symlinks as well as Windows symlinks/NTFS junctions (reparse points)."""
    try:
        if path.is_symlink():
            return True
        st = os.lstat(path)
        if stat.S_ISLNK(st.st_mode):
            return True
        file_attrs = getattr(st, "st_file_attributes", 0)
        reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x0400)
        return bool(file_attrs & reparse_flag)
    except OSError:
        return False


def validate_evidence_folder(raw_path: str, forbidden_roots: Iterable[Path]) -> Path:
    """Validate and canonicalize a manually chosen evidence folder (FR-2.2, FR-4.2, FR-12.6).

    Rejects relative paths, missing directories, files, symlinks/junctions at root,
    and any path overlapping system-managed output/secret/log folders.
    """
    cleaned = (raw_path or "").strip()
    if not cleaned:
        raise EvidencePathError("Evidence folder path cannot be empty.")

    candidate = Path(cleaned)
    if not candidate.is_absolute():
        raise EvidencePathError("Evidence folder path must be an absolute path.")

    if not candidate.exists():
        raise EvidencePathError("Evidence folder does not exist or drive is disconnected.")

    if is_symlink_or_reparse(candidate):
        raise EvidencePathError("Evidence folder cannot be a symbolic link or junction point.")

    resolved = candidate.resolve(strict=True)
    if not resolved.is_dir():
        raise EvidencePathError("Evidence folder path must point to a directory, not a file.")

    # Verify read access without attempting any write
    try:
        with os.scandir(resolved) as it:
            next(it, None)
    except PermissionError as exc:
        raise EvidencePathError("Permission denied reading the evidence folder.") from exc
    except OSError as exc:
        raise EvidencePathError(f"Evidence folder is not readable: {exc.strerror or 'OS error'}") from exc

    for forbidden in forbidden_roots:
        if is_within_root(resolved, forbidden) or is_within_root(forbidden, resolved):
            raise EvidencePathError(
                "System-managed output, log, or secret folders cannot be assigned as evidence folders (FR-12.6)."
            )

    return resolved


def compute_file_sha256_chunked(path: Path, chunk_size: int = DEFAULT_CHUNK_SIZE) -> tuple[str, int]:
    """Compute SHA-256 of a file's raw bytes using strict read-only streaming chunks (FR-4.1, FR-4.2).

    Returns (hex_digest, total_bytes_read).
    """
    hasher = hashlib.sha256()
    total_bytes = 0
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(chunk_size)
            if not chunk:
                break
            hasher.update(chunk)
            total_bytes += len(chunk)
    return hasher.hexdigest(), total_bytes
