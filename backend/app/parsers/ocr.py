"""Optional gracefully degrading local OCR module for scanned PDFs/images (FR-6.1–6.5).

Uses local Tesseract OCR (`eng+tam`) if installed on the workstation.
If absent, cleanly keeps files marked NEEDS_OCR with an actionable offline install hint.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.db.models import CaseFile, OcrPage

_WINDOWS_DEFAULT_TESSERACT = Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe")
_OFFLINE_INSTALL_HINT = (
    "Local Tesseract OCR is not installed. To enable optional OCR (FR-6), install Tesseract 5 "
    "offline with English ('eng') and Tamil ('tam') traineddata packs, then retry."
)


def detect_tesseract_status() -> dict[str, Any]:
    binary = shutil.which("tesseract")
    if not binary and _WINDOWS_DEFAULT_TESSERACT.exists():
        binary = str(_WINDOWS_DEFAULT_TESSERACT)
    if not binary:
        return {
            "available": False,
            "engine": "tesseract",
            "binary_path": None,
            "tamil_pack_available": False,
            "install_hint": _OFFLINE_INSTALL_HINT,
        }

    tamil_ok = False
    try:
        proc = subprocess.run(
            [binary, "--list-langs"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        langs = {line.strip().lower() for line in (proc.stdout + "\n" + proc.stderr).splitlines()}
        tamil_ok = "tam" in langs
    except Exception:
        tamil_ok = False

    return {
        "available": True,
        "engine": "tesseract",
        "binary_path": binary,
        "tamil_pack_available": tamil_ok,
        "install_hint": None if tamil_ok else "Install 'tam.traineddata' into tessdata folder for Tamil OCR support.",
    }


def run_optional_ocr_for_file(
    db: Session,
    cf: CaseFile,
    source_path: Path,
    *,
    min_confidence: float = 75.0,
) -> dict[str, Any]:
    """Run local page-by-page OCR only when explicitly requested and Tesseract is available.

    If Tesseract is absent, keeps `cf.status == 'NEEDS_OCR'` and returns an actionable hint.
    """
    status = detect_tesseract_status()
    if not status["available"]:
        cf.status = "NEEDS_OCR"
        cf.skip_reason = status["install_hint"]
        db.commit()
        return {
            "status": "NEEDS_OCR",
            "ocr_ran": False,
            "pages_processed": 0,
            "message": status["install_hint"],
        }

    # Tesseract is installed: process strictly read-only into separate OcrPage rows
    lang_arg = "eng+tam" if status["tamil_pack_available"] else "eng"
    pages_processed = 0
    import pymupdf

    if source_path.suffix.lower() == ".pdf":
        doc = pymupdf.open(str(source_path))
        try:
            for idx in range(len(doc)):
                pix = doc[idx].get_pixmap(dpi=200)
                img_bytes = pix.tobytes("png")
                proc = subprocess.run(
                    [status["binary_path"], "stdin", "stdout", "-l", lang_arg, "tsv"],
                    input=img_bytes,
                    capture_output=True,
                    timeout=60,
                    check=False,
                )
                text_words: list[str] = []
                confs: list[float] = []
                for line in proc.stdout.decode("utf-8", errors="ignore").splitlines()[1:]:
                    parts = line.split("\t")
                    if len(parts) >= 12 and parts[11].strip():
                        text_words.append(parts[11].strip())
                        try:
                            c = float(parts[10])
                            if c >= 0:
                                confs.append(c)
                        except ValueError:
                            pass
                avg_conf = round(sum(confs) / len(confs), 1) if confs else 0.0
                db.add(
                    OcrPage(
                        case_id=cf.case_id,
                        case_file_id=cf.id,
                        page_number=idx + 1,
                        label="processed extract (OCR)",
                        extracted_text=" ".join(text_words),
                        confidence_score=avg_conf,
                        needs_review=avg_conf < min_confidence,
                    )
                )
                pages_processed += 1
        finally:
            doc.close()
        db.commit()

    return {
        "status": "OCR_COMPLETED",
        "ocr_ran": True,
        "pages_processed": pages_processed,
        "message": f"Processed {pages_processed} page(s) using local Tesseract ({lang_arg}).",
    }
