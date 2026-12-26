"""Idempotent PostgreSQL database bootstrap: create DB, schema, triggers, and default settings."""

from __future__ import annotations

import logging
from pathlib import Path

from sqlalchemy import create_engine, select, text

from app.core.config import get_settings
from app.db import models  # noqa: F401
from app.db.models import AppSetting, ModelRelease
from app.db.session import Base, SessionLocal, engine

logger = logging.getLogger("tnp_cowork.db")

TRIGGERS_SQL_PATH = Path(__file__).resolve().parent / "init_triggers.sql"


def ensure_database_exists() -> None:
    """Create the local PostgreSQL database if it does not yet exist."""
    settings = get_settings()
    maint_engine = create_engine(settings.maintenance_database_url, isolation_level="AUTOCOMMIT")
    try:
        with maint_engine.connect() as conn:
            exists = conn.execute(
                text("SELECT 1 FROM pg_database WHERE datname = :name"),
                {"name": settings.postgres_db},
            ).scalar()
            if not exists:
                safe_db_name = settings.postgres_db.replace('"', '""')
                conn.execute(text(f'CREATE DATABASE "{safe_db_name}" ENCODING \'UTF8\''))
                logger.info("Created local database", extra={"safe_extra": {"db": settings.postgres_db}})
    finally:
        maint_engine.dispose()


def apply_triggers() -> None:
    sql_text = TRIGGERS_SQL_PATH.read_text(encoding="utf-8")
    with engine.begin() as conn:
        conn.execute(text(sql_text))


def seed_defaults() -> None:
    settings = get_settings()
    with SessionLocal() as db:
        default_settings = {
            "inactivity_timeout_min": {"value": settings.default_inactivity_timeout_min},
            "ocr_min_confidence": {"value": 75},
            "call_bank_window_min": {"value": 30},
            "night_start_hour": {"value": 22},
            "night_end_hour": {"value": 5},
        }
        for key, val in default_settings.items():
            if db.get(AppSetting, key) is None:
                db.add(AppSetting(key=key, value_json=val))

        existing_model = db.execute(
            select(ModelRelease).where(ModelRelease.ollama_tag == settings.default_model_name)
        ).scalar_one_or_none()
        if existing_model is None:
            db.add(
                ModelRelease(
                    name="Qwen 2.5 7B Instruct",
                    version="2.5-7b-q4_k_m",
                    base_model="Qwen/Qwen2.5-7B-Instruct",
                    quantization="Q4_K_M",
                    license="Apache-2.0",
                    ollama_tag=settings.default_model_name,
                    sha256_hash=None,
                    status="PENDING_INSTALL",
                    is_active=False,
                    notes="Primary bilingual (Tamil/English/Tanglish) local model selected in Phase 0. Verified hash recorded on Phase 5 install.",
                )
            )
        db.commit()


def init_database() -> None:
    ensure_database_exists()
    Base.metadata.create_all(bind=engine)
    apply_triggers()
    seed_defaults()


if __name__ == "__main__":
    from app.core.logging_config import configure_logging

    configure_logging()
    init_database()
    print("Database initialized successfully (schema + append-only triggers + defaults).")
