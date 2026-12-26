"""IO-only Template-Based Document Generation, Versioning, Download & Optional OCR API (FR-4.3, FR-4.4, FR-6, FR-12)."""

from __future__ import annotations

import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import FileResponse, HTMLResponse
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.auth.rbac import AuthContext, require_io
from app.db.models import CaseFile, GeneratedDocument
from app.db.session import get_db
from app.parsers.ocr import detect_tesseract_status, run_optional_ocr_for_file
from app.routers.cases import _get_owned_case
from app.schemas import (
    DocTemplateItem,
    GenerateDocumentRequest,
    GeneratedDocumentItem,
    OcrStatusResponse,
)
from app.services.audit import record_event
from app.services.doc_generator import (
    generate_case_document,
    list_builtin_templates,
    render_document_html_for_record,
)
from app.services.integrity import is_within_root

router = APIRouter(prefix="/api", tags=["documents"])

_MEDIA_TYPES = {
    "PDF": "application/pdf",
    "DOCX": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "TXT": "text/plain; charset=utf-8",
}


@router.get("/documents/templates", response_model=list[DocTemplateItem])
def get_templates(ctx: AuthContext = Depends(require_io)) -> list[DocTemplateItem]:
    return [DocTemplateItem(**t) for t in list_builtin_templates()]


@router.get("/ocr/status", response_model=OcrStatusResponse)
def get_ocr_status(ctx: AuthContext = Depends(require_io)) -> OcrStatusResponse:
    return OcrStatusResponse(**detect_tesseract_status())


@router.post("/cases/{case_id}/documents/generate", response_model=GeneratedDocumentItem, status_code=status.HTTP_201_CREATED)
def generate_document_endpoint(
    case_id: uuid.UUID,
    payload: GenerateDocumentRequest,
    ctx: AuthContext = Depends(require_io),
    db: Session = Depends(get_db),
) -> GeneratedDocumentItem:
    case = _get_owned_case(db, case_id, ctx.user)
    try:
        doc = generate_case_document(
            db,
            case,
            ctx.user,
            template_key=payload.template_key,
            file_format=payload.file_format,
            language=payload.language,
            include_legal_refs=payload.include_legal_refs,
            extra_fields=payload.extra_fields,
        )
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return GeneratedDocumentItem.model_validate(doc)


@router.get("/cases/{case_id}/documents", response_model=list[GeneratedDocumentItem])
def list_case_documents(
    case_id: uuid.UUID,
    ctx: AuthContext = Depends(require_io),
    db: Session = Depends(get_db),
) -> list[GeneratedDocumentItem]:
    case = _get_owned_case(db, case_id, ctx.user)
    rows = db.execute(
        select(GeneratedDocument)
        .where(GeneratedDocument.case_id == case.id)
        .order_by(desc(GeneratedDocument.created_at), desc(GeneratedDocument.version))
    ).scalars().all()
    return [GeneratedDocumentItem.model_validate(r) for r in rows]


@router.get("/cases/{case_id}/documents/{doc_id}/download")
def download_case_document(
    case_id: uuid.UUID,
    doc_id: uuid.UUID,
    ctx: AuthContext = Depends(require_io),
    db: Session = Depends(get_db),
):
    case = _get_owned_case(db, case_id, ctx.user)
    doc = db.get(GeneratedDocument, doc_id)
    if doc is None or doc.case_id != case.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Generated document not found.")

    out_dir = Path(case.output_folder_path).resolve()
    target = Path(doc.output_path).resolve()
    if not is_within_root(target, out_dir) or not target.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Generated file missing from output folder.")

    record_event(
        db,
        "DOCUMENT_DOWNLOADED",
        user=ctx.user,
        case_id=case.id,
        source_file_ref=doc.file_name,
        model_version=doc.model_version,
        details={"document_id": str(doc.id), "version": doc.version, "file_format": doc.file_format},
    )
    return FileResponse(
        path=str(target),
        media_type=_MEDIA_TYPES.get(doc.file_format, "application/octet-stream"),
        filename=doc.file_name,
    )


@router.get("/cases/{case_id}/documents/{doc_id}/html", response_class=HTMLResponse)
def get_case_document_html(
    case_id: uuid.UUID,
    doc_id: uuid.UUID,
    ctx: AuthContext = Depends(require_io),
    db: Session = Depends(get_db),
) -> HTMLResponse:
    """Expose standalone UTF-8 HTML for Electron Chromium printToPDF HarfBuzz Tamil shaping."""
    case = _get_owned_case(db, case_id, ctx.user)
    doc = db.get(GeneratedDocument, doc_id)
    if doc is None or doc.case_id != case.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Generated document not found.")
    html_text = render_document_html_for_record(db, case, ctx.user, doc)
    return HTMLResponse(content=html_text, media_type="text/html; charset=utf-8")


@router.post("/cases/{case_id}/files/{file_id}/ocr")
def trigger_optional_ocr(
    case_id: uuid.UUID,
    file_id: uuid.UUID,
    ctx: AuthContext = Depends(require_io),
    db: Session = Depends(get_db),
) -> dict:
    case = _get_owned_case(db, case_id, ctx.user)
    cf = db.get(CaseFile, file_id)
    if cf is None or cf.case_id != case.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Case file not found.")
    if not case.evidence_folder_path:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No evidence folder assigned.")

    root = Path(case.evidence_folder_path).resolve()
    source = (root / cf.relative_path).resolve()
    if not is_within_root(source, root) or not source.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source evidence file not found.")

    result = run_optional_ocr_for_file(db, cf, source)
    record_event(
        db,
        "OCR_RUN",
        user=ctx.user,
        case_id=case.id,
        source_file_ref=cf.relative_path,
        details={"ocr_ran": result["ocr_ran"], "pages_processed": result["pages_processed"], "status": result["status"]},
    )
    return result
