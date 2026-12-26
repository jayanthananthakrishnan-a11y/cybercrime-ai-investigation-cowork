"""Idempotent local development user seed script.

Generates strong random passwords if not provided via CLI/env and prints them ONCE in stdout.
Never commits or stores plaintext passwords in source code.
"""

from __future__ import annotations

import argparse
import os
import secrets
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import select

from app.auth.security import hash_password
from app.db.init_db import init_database
from app.db.models import User
from app.db.session import SessionLocal
from app.services.audit import record_event


def _gen_password() -> str:
    return secrets.token_urlsafe(12)


def seed_user(db, username: str, full_name: str, badge_no: str, role: str, password: str) -> bool:
    existing = db.execute(select(User).where(User.username == username)).scalar_one_or_none()
    if existing is not None:
        return False
    user = User(
        username=username,
        full_name=full_name,
        badge_no=badge_no,
        role=role,
        password_hash=hash_password(password),
        is_active=True,
        inactivity_timeout_min=30,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    record_event(
        db,
        "USER_CREATED",
        username="system_seed",
        role="ADMIN",
        details={
            "target_user_id": str(user.id),
            "target_username": user.username,
            "target_role": user.role,
            "source": "seed_dev_users.py",
        },
    )
    return True


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed initial ADMIN and IO accounts in local PostgreSQL.")
    parser.add_argument("--admin-password", default=os.environ.get("SEED_ADMIN_PASSWORD"))
    parser.add_argument("--io-password", default=os.environ.get("SEED_IO_PASSWORD"))
    args = parser.parse_args()

    init_database()

    admin_pwd = args.admin_password or _gen_password()
    io_pwd = args.io_password or _gen_password()

    with SessionLocal() as db:
        created_admin = seed_user(
            db,
            username="admin",
            full_name="System Administrator",
            badge_no="ADM-001",
            role="ADMIN",
            password=admin_pwd,
        )
        created_io = seed_user(
            db,
            username="io_officer",
            full_name="Investigating Officer",
            badge_no="TNP-CC-101",
            role="IO",
            password=io_pwd,
        )

    print("=== Local Dev User Seed ===")
    if created_admin:
        print(f"Created ADMIN  -> username: admin       | password: {admin_pwd}")
    else:
        print("ADMIN account 'admin' already exists (unchanged).")
    if created_io:
        print(f"Created IO     -> username: io_officer  | password: {io_pwd}")
    else:
        print("IO account 'io_officer' already exists (unchanged).")
    print("Store these credentials safely; they are not written to any file.")


if __name__ == "__main__":
    main()
