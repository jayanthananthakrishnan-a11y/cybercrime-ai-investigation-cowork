"""Read-only file-kind and record-type detection from magic bytes and content headers (FR-3.1, FR-3.4, FR-6.1)."""

from __future__ import annotations

import mimetypes
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

_OLE2_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_ZIP_MAGIC = b"PK\x03\x04"
_PDF_MAGIC = b"%PDF-"
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_JPEG_MAGIC = b"\xff\xd8\xff"
_GIF_MAGIC = b"GIF8"
_TIFF_LE_MAGIC = b"II*\x00"
_TIFF_BE_MAGIC = b"MM\x00*"
_BMP_MAGIC = b"BM"

_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp"}
_TEXT_EXTS = {".txt", ".log"}
_CSV_EXTS = {".csv", ".tsv"}
_XLSX_EXTS = {".xlsx", ".xlsm"}
_XLS_EXTS = {".xls"}
_PDF_EXTS = {".pdf"}

_SAMPLE_BYTES = 128 * 1024  # Read at most 128 KiB strictly read-only for header sniffing

_RECORD_KEYWORDS: dict[str, list[tuple[re.Pattern[str], int]]] = {
    "CDR": [
        (re.compile(r"\bcalling[\s_]*(?:number|party|no|num)\b|\ba[\s_]*party\b", re.I), 4),
        (re.compile(r"\bcalled[\s_]*(?:number|party|no|num)\b|\bb[\s_]*party\b", re.I), 4),
        (re.compile(r"\bimei\b", re.I), 3),
        (re.compile(r"\bimsi\b", re.I), 3),
        (re.compile(r"\bcell[\s_]*id\b|\bcgi\b|\blac\b", re.I), 3),
        (re.compile(r"\btower[\s_]*(?:location|address)\b|\bfirst[\s_]*cell\b", re.I), 3),
        (re.compile(r"\bcall[\s_]*type\b|\bduration\b|\bsms[\s_]*c\b|\broaming\b", re.I), 2),
    ],
    "IPDR": [
        (re.compile(r"\bipdr\b", re.I), 5),
        (re.compile(r"\b(?:src|source)[\s_]*ip\b|\bpublic[\s_]*ip\b|\bnat[\s_]*ip\b", re.I), 4),
        (re.compile(r"\b(?:dst|dest|destination)[\s_]*ip\b", re.I), 4),
        (re.compile(r"\b(?:src|dst|source|destination|nat)[\s_]*port\b", re.I), 3),
        (re.compile(r"\bsession[\s_]*(?:start|end)\b|\bstart[\s_]*time\b|\bend[\s_]*time\b", re.I), 2),
        (re.compile(r"\bdata[\s_]*volume\b|\buplink\b|\bdownlink\b|\bbytes\b", re.I), 2),
    ],
    "CAF": [
        (re.compile(r"\bcaf\b|\bcustomer\s+application\s+form\b", re.I), 5),
        (re.compile(r"\bfather[\s_/]*(?:spouse|husband)[\s_]*name\b", re.I), 4),
        (re.compile(r"\biccid\b|\bsim[\s_]*(?:no|number|id)\b", re.I), 4),
        (re.compile(r"\bactivation[\s_]*date\b|\bdate\s+of\s+activation\b", re.I), 4),
        (re.compile(r"\bsubscriber[\s_]*name\b|\bproof\s+of\s+(?:identity|address)\b|\bpoi\b|\bpoa\b", re.I), 3),
        (re.compile(r"\boperator\b|\bcircle\b|\bdob\b|\bdate\s+of\s+birth\b", re.I), 2),
    ],
    "BANK": [
        (re.compile(r"\bnarration\b|\bparticulars\b|\bdescription\b", re.I), 3),
        (re.compile(r"\bdebit\b|\bwithdrawal\b|\bdr\b", re.I), 3),
        (re.compile(r"\bcredit\b|\bdeposit\b|\bcr\b", re.I), 3),
        (re.compile(r"\b(?:closing|running|available)?\s*balance\b", re.I), 3),
        (re.compile(r"\bupi\b|\bneft\b|\brtgs\b|\bimps\b|\butr\b|\bifsc\b", re.I), 4),
        (re.compile(r"\baccount\s*(?:no|number|statement)\b|\btxn[\s_]*date\b|\bvalue[\s_]*date\b", re.I), 3),
    ],
}

_FILENAME_HINTS: dict[str, re.Pattern[str]] = {
    "CDR": re.compile(r"\bcdr\b|call[\s_\-]*detail", re.I),
    "IPDR": re.compile(r"\bipdr\b", re.I),
    "CAF": re.compile(r"\bcaf\b|subscriber", re.I),
    "BANK": re.compile(r"\bbank\b|statement|stmt|sbi|hdfc|icici|axis|canara|iob", re.I),
}


@dataclass(frozen=True)
class DetectionResult:
    file_kind: str  # CSV, XLSX, XLS, NATIVE_PDF, SCANNED_PDF, IMAGE, TEXT, UNSUPPORTED
    record_type: str  # CDR, IPDR, CAF, BANK, OTHER
    status: str  # READY, NEEDS_OCR, UNSUPPORTED
    mime_type: Optional[str]
    skip_reason: Optional[str] = None


def _is_image_magic(head: bytes) -> bool:
    if (
        head.startswith(_PNG_MAGIC)
        or head.startswith(_JPEG_MAGIC)
        or head.startswith(_GIF_MAGIC)
        or head.startswith(_TIFF_LE_MAGIC)
        or head.startswith(_TIFF_BE_MAGIC)
        or head.startswith(_BMP_MAGIC)
    ):
        return True
    return len(head) >= 12 and head[:4] == b"RIFF" and head[8:12] == b"WEBP"


def _read_tabular_office_sample(path: Path) -> str:
    """Read header/preamble text from first 40 rows of XLSX/XLS strictly read-only (FR-3.4)."""
    ext = path.suffix.lower()
    lines: list[str] = []
    try:
        if ext in _XLSX_EXTS:
            import openpyxl

            wb = openpyxl.load_workbook(filename=str(path), read_only=True, data_only=True)
            try:
                ws = wb.active
                for idx, row in enumerate(ws.iter_rows(values_only=True), start=1):
                    if idx > 40:
                        break
                    lines.append(" ".join(str(c) for c in row if c is not None))
            finally:
                wb.close()
        elif ext in _XLS_EXTS:
            import xlrd

            wb = xlrd.open_workbook(filename=str(path), on_demand=True)
            try:
                sheet = wb.sheet_by_index(0)
                for r in range(min(sheet.nrows, 40)):
                    lines.append(" ".join(str(sheet.cell_value(r, c)) for c in range(sheet.ncols)))
            finally:
                wb.release_resources()
    except Exception:
        return ""
    return "\n".join(lines)


def _pdf_has_text_layer(path: Path) -> tuple[bool, str]:
    """Detect whether a PDF has an extractable text layer without modifying the file.

    Uses PyMuPDF when installed (Phase 3+); falls back to a safe read-only byte scan.
    """
    try:
        import pymupdf

        doc = pymupdf.open(str(path))
        try:
            text_chars = 0
            sample_text_parts: list[str] = []
            for page_idx in range(min(len(doc), 5)):
                page_txt = doc[page_idx].get_text("text") or ""
                text_chars += len(page_txt.strip())
                if len(sample_text_parts) < 3:
                    sample_text_parts.append(page_txt[:4000])
            return text_chars >= 20, "\n".join(sample_text_parts)
        finally:
            doc.close()
    except ImportError:
        pass
    except Exception:
        return False, ""

    # Lightweight read-only PDF heuristic when PyMuPDF is not yet installed
    try:
        with open(path, "rb") as fh:
            raw = fh.read(_SAMPLE_BYTES)
        # Look for text-object markers (BT...ET) or font dictionaries plus actual Tj/TJ operators
        has_font = b"/Font" in raw
        has_text_op = bool(re.search(rb"\bBT\b[\s\S]{0,4000}?\b(Tj|TJ)\b", raw))
        # Extract ASCII literal strings inside PDF text blobs for rough record-type hints
        ascii_strings = " ".join(
            m.decode("latin-1", errors="ignore")
            for m in re.findall(rb"\(([A-Za-z0-9 _/\-:.@+]{3,120})\)", raw)[:200]
        )
        return (has_font and has_text_op), ascii_strings
    except OSError:
        return False, ""


def _score_record_type(file_name: str, sample_text: str) -> str:
    scores = {k: 0 for k in _RECORD_KEYWORDS}
    for rtype, pattern in _FILENAME_HINTS.items():
        if pattern.search(file_name):
            scores[rtype] += 3

    for rtype, rules in _RECORD_KEYWORDS.items():
        for regex, weight in rules:
            if regex.search(sample_text):
                scores[rtype] += weight

    best_type, best_score = max(scores.items(), key=lambda kv: kv[1])
    return best_type if best_score >= 4 else "OTHER"


def _read_text_sample(path: Path) -> str:
    with open(path, "rb") as fh:
        raw = fh.read(_SAMPLE_BYTES)
    for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            text = raw.decode(enc)
            lines = text.splitlines()[:60]
            return "\n".join(lines)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1", errors="ignore")


def detect_file(path: Path) -> DetectionResult:
    """Classify a readable regular file strictly in read-only mode."""
    ext = path.suffix.lower()
    guessed_mime, _ = mimetypes.guess_type(path.name)

    with open(path, "rb") as fh:
        head = fh.read(32)

    if len(head) == 0:
        return DetectionResult(
            file_kind="UNSUPPORTED",
            record_type="OTHER",
            status="UNSUPPORTED",
            mime_type=guessed_mime,
            skip_reason="Empty file (0 bytes).",
        )

    if ext in _CSV_EXTS:
        sample = _read_text_sample(path)
        return DetectionResult(
            file_kind="CSV",
            record_type=_score_record_type(path.name, sample),
            status="READY",
            mime_type=guessed_mime or "text/csv",
        )

    if ext in _XLSX_EXTS:
        if not head.startswith(_ZIP_MAGIC):
            return DetectionResult(
                file_kind="UNSUPPORTED",
                record_type="OTHER",
                status="UNSUPPORTED",
                mime_type=guessed_mime,
                skip_reason="Invalid XLSX file signature (corrupt or renamed file).",
            )
        sample = _read_tabular_office_sample(path)
        return DetectionResult(
            file_kind="XLSX",
            record_type=_score_record_type(path.name, sample),
            status="READY",
            mime_type=guessed_mime
            or "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

    if ext in _XLS_EXTS:
        if not head.startswith(_OLE2_MAGIC):
            return DetectionResult(
                file_kind="UNSUPPORTED",
                record_type="OTHER",
                status="UNSUPPORTED",
                mime_type=guessed_mime,
                skip_reason="Invalid XLS file signature (corrupt or renamed file).",
            )
        sample = _read_tabular_office_sample(path)
        return DetectionResult(
            file_kind="XLS",
            record_type=_score_record_type(path.name, sample),
            status="READY",
            mime_type=guessed_mime or "application/vnd.ms-excel",
        )

    if ext in _PDF_EXTS or head.startswith(_PDF_MAGIC):
        if not head.startswith(_PDF_MAGIC):
            return DetectionResult(
                file_kind="UNSUPPORTED",
                record_type="OTHER",
                status="UNSUPPORTED",
                mime_type="application/pdf",
                skip_reason="Invalid PDF header signature (corrupt or renamed file).",
            )
        has_text, sample_text = _pdf_has_text_layer(path)
        if has_text:
            return DetectionResult(
                file_kind="NATIVE_PDF",
                record_type=_score_record_type(path.name, sample_text),
                status="READY",
                mime_type="application/pdf",
            )
        return DetectionResult(
            file_kind="SCANNED_PDF",
            record_type=_score_record_type(path.name, sample_text),
            status="NEEDS_OCR",
            mime_type="application/pdf",
            skip_reason="No text layer detected; requires OCR (optional Phase 6 module).",
        )

    if ext in _IMAGE_EXTS or _is_image_magic(head):
        if not _is_image_magic(head):
            return DetectionResult(
                file_kind="UNSUPPORTED",
                record_type="OTHER",
                status="UNSUPPORTED",
                mime_type=guessed_mime,
                skip_reason="Invalid image file signature (corrupt or renamed file).",
            )
        return DetectionResult(
            file_kind="IMAGE",
            record_type=_score_record_type(path.name, ""),
            status="NEEDS_OCR",
            mime_type=guessed_mime or "image/octet-stream",
            skip_reason="Image file requires OCR to extract text (optional Phase 6 module).",
        )

    if ext in _TEXT_EXTS:
        # Reject clearly binary content masquerading as .txt
        if b"\x00" in head:
            return DetectionResult(
                file_kind="UNSUPPORTED",
                record_type="OTHER",
                status="UNSUPPORTED",
                mime_type=guessed_mime,
                skip_reason="Binary content detected inside text file.",
            )
        sample = _read_text_sample(path)
        return DetectionResult(
            file_kind="TEXT",
            record_type=_score_record_type(path.name, sample),
            status="READY",
            mime_type=guessed_mime or "text/plain",
        )

    return DetectionResult(
        file_kind="UNSUPPORTED",
        record_type="OTHER",
        status="UNSUPPORTED",
        mime_type=guessed_mime,
        skip_reason=f"Unsupported file extension '{ext or '(none)'}'.",
    )
