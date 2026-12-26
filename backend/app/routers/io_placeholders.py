"""IO-only protected route stubs enforcing FR-1.3 RBAC immediately in Phase 1.

Administrators strictly receive 403 Forbidden on all investigation routes.
Actual implementations land in Phases 2 through 6 (returning 501 Not Implemented for IO users).
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status

from app.auth.rbac import AuthContext, require_io

router = APIRouter(prefix="/api", tags=["io-investigation"])


@router.post("/files/parse")
def parse_files_stub(ctx: AuthContext = Depends(require_io)):
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="Record parsing will be implemented in Phase 3.",
    )


@router.post("/analysis/query")
def analysis_query_stub(ctx: AuthContext = Depends(require_io)):
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="Analysis and correlation will be implemented in Phase 4.",
    )


@router.post("/chat")
def chat_stub(ctx: AuthContext = Depends(require_io)):
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="Local LLM bilingual chat will be implemented in Phase 5.",
    )


@router.post("/documents/generate")
def generate_document_stub(ctx: AuthContext = Depends(require_io)):
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="Template-based document generation will be implemented in Phase 6.",
    )
