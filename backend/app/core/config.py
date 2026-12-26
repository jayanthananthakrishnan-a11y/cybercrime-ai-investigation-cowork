"""Application settings with strict loopback-only enforcement (FR-14.1, FR-14.2, NFR-SEC)."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote_plus, urlparse

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
BACKEND_ROOT = Path(__file__).resolve().parents[2]


def _default_app_data_dir() -> Path:
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        return Path(local_app_data) / "TNPCybercrimeCoWork"
    return Path.home() / ".tnp_cybercrime_cowork"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(BACKEND_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # PostgreSQL (local loopback ONLY)
    postgres_host: str = "127.0.0.1"
    postgres_port: int = 5432
    postgres_db: str = "tnp_cybercrime_db"
    postgres_user: str = "postgres"
    postgres_password: str = ""

    # FastAPI server (local loopback ONLY)
    app_host: str = "127.0.0.1"
    app_port: int = 8765
    app_env: str = "development"
    app_version: str = "0.1.0"

    # Security & session defaults (FR-1.4)
    default_inactivity_timeout_min: int = 30
    session_max_age_hours: int = 12

    # Local storage directories (never inside evidence folders — FR-12.6)
    app_data_dir: str = ""

    # Local Ollama inference (loopback ONLY — FR-14.2, FR-15.1)
    ollama_base_url: str = "http://127.0.0.1:11434"
    default_model_name: str = "qwen2.5:7b-instruct"

    # Optional explicit 32-byte key (base64). Blank on Windows -> DPAPI key file.
    master_key_b64: str = ""

    @field_validator("app_host")
    @classmethod
    def validate_app_host_loopback(cls, v: str) -> str:
        host = v.strip().lower()
        if host not in LOOPBACK_HOSTS:
            raise ValueError(
                f"APP_HOST must be a loopback address {sorted(LOOPBACK_HOSTS)} (NFR-SEC); got '{v}'"
            )
        return host

    @field_validator("postgres_host")
    @classmethod
    def validate_postgres_host_loopback(cls, v: str) -> str:
        host = v.strip().lower()
        if host not in LOOPBACK_HOSTS:
            raise ValueError(
                f"POSTGRES_HOST must be a loopback address {sorted(LOOPBACK_HOSTS)} (FR-14.1, NFR-SEC); got '{v}'"
            )
        return host

    @field_validator("ollama_base_url")
    @classmethod
    def validate_ollama_loopback(cls, v: str) -> str:
        parsed = urlparse(v.strip())
        if parsed.scheme not in {"http", "https"} or (parsed.hostname or "").lower() not in LOOPBACK_HOSTS:
            raise ValueError(
                f"OLLAMA_BASE_URL must point to loopback {sorted(LOOPBACK_HOSTS)} (FR-14.2); got '{v}'"
            )
        return v.rstrip("/")

    @field_validator("default_inactivity_timeout_min")
    @classmethod
    def validate_timeout(cls, v: int) -> int:
        if v < 1 or v > 240:
            raise ValueError("DEFAULT_INACTIVITY_TIMEOUT_MIN must be between 1 and 240 minutes")
        return v

    @property
    def resolved_app_data_dir(self) -> Path:
        base = Path(self.app_data_dir) if self.app_data_dir.strip() else _default_app_data_dir()
        return base.resolve()

    @property
    def outputs_dir(self) -> Path:
        return self.resolved_app_data_dir / "outputs"

    @property
    def templates_dir(self) -> Path:
        return self.resolved_app_data_dir / "templates"

    @property
    def logs_dir(self) -> Path:
        return self.resolved_app_data_dir / "logs"

    @property
    def secrets_dir(self) -> Path:
        return self.resolved_app_data_dir / "secrets"

    @property
    def database_url(self) -> str:
        user = quote_plus(self.postgres_user)
        pwd = quote_plus(self.postgres_password)
        return (
            f"postgresql+psycopg://{user}:{pwd}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @property
    def maintenance_database_url(self) -> str:
        user = quote_plus(self.postgres_user)
        pwd = quote_plus(self.postgres_password)
        return (
            f"postgresql+psycopg://{user}:{pwd}"
            f"@{self.postgres_host}:{self.postgres_port}/postgres"
        )

    def ensure_directories(self) -> None:
        for path in (
            self.resolved_app_data_dir,
            self.outputs_dir,
            self.templates_dir,
            self.logs_dir,
            self.secrets_dir,
        ):
            path.mkdir(parents=True, exist_ok=True)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    settings = Settings()
    settings.ensure_directories()
    return settings
