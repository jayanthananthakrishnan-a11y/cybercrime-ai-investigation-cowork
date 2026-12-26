"""FastAPI application entrypoint — strictly loopback-only offline desktop backend (FR-14.1, NFR-SEC)."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.core.config import LOOPBACK_HOSTS, get_settings
from app.core.logging_config import configure_logging
from app.db.session import engine
from app.routers import admin, analysis, auth, cases, chat, documents, io_placeholders, parsing

configure_logging()
logger = logging.getLogger("tnp_cowork.main")


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    if settings.app_host not in LOOPBACK_HOSTS:
        raise RuntimeError("Refusing to start on non-loopback interface (NFR-SEC)")
    logger.info(
        "Backend starting",
        extra={
            "safe_extra": {
                "host": settings.app_host,
                "port": settings.app_port,
                "version": settings.app_version,
            }
        },
    )
    yield
    logger.info("Backend stopped")


app = FastAPI(
    title="AI Investigation Chat & CoWork System",
    version=get_settings().app_version,
    docs_url="/api/docs",
    redoc_url=None,
    lifespan=lifespan,
)

# Restrict CORS strictly to local loopback UI origins
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://127.0.0.1:5173",
        "http://localhost:5173",
        "null",  # Electron file:// origin in production builds
    ],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)


@app.middleware("http")
async def security_headers_middleware(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/api/health")
def health_check() -> JSONResponse:
    settings = get_settings()
    db_ok = False
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        db_ok = True
    except Exception:
        db_ok = False
    payload = {
        "status": "ok" if db_ok else "degraded",
        "database": "connected" if db_ok else "unreachable",
        "host": settings.app_host,
        "offline_mode": True,
        "version": settings.app_version,
    }
    return JSONResponse(status_code=200 if db_ok else 503, content=payload)


app.include_router(auth.router)
app.include_router(admin.router)
app.include_router(cases.router)
app.include_router(parsing.router)
app.include_router(analysis.router)
app.include_router(chat.router)
app.include_router(documents.router)
app.include_router(io_placeholders.router)
