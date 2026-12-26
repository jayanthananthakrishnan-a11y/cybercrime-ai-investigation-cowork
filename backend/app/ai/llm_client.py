"""Loopback-only local LLM client (Ollama REST API on 127.0.0.1) — FR-14.2, FR-15.1."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlparse

import httpx

from app.core.config import LOOPBACK_HOSTS, get_settings


class NonLoopbackEndpointError(ValueError):
    """Raised if any code attempts to point the LLM client at a non-loopback host."""


class LocalLLMUnavailableError(RuntimeError):
    """Raised when the local Ollama daemon is unreachable or the requested model is missing."""


class LocalLLMTimeoutError(LocalLLMUnavailableError):
    """Raised when the local Ollama daemon is reachable but generation timed out."""


def validate_loopback_url(url: str) -> str:
    parsed = urlparse((url or "").strip())
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in {"http", "https"} or host not in LOOPBACK_HOSTS:
        raise NonLoopbackEndpointError(
            f"Refusing non-loopback LLM endpoint '{url}'. Only {sorted(LOOPBACK_HOSTS)} allowed (FR-14.2)."
        )
    return url.rstrip("/")


class LoopbackLLMClient:
    """Thin synchronous client strictly locked to loopback Ollama/compatible HTTP server."""

    def __init__(
        self,
        base_url: str | None = None,
        model_name: str | None = None,
        timeout_sec: float = 120.0,
        num_ctx: int = 4096,
        num_predict: int = 350,
    ) -> None:
        settings = get_settings()
        self.base_url = validate_loopback_url(base_url or settings.ollama_base_url)
        self.model_name = (model_name or settings.default_model_name).strip()
        self.timeout_sec = timeout_sec
        self.num_ctx = num_ctx
        self.num_predict = num_predict

    def check_status(self) -> dict[str, Any]:
        """Probe local Ollama /api/tags without sending any case data or PII."""
        validate_loopback_url(self.base_url)
        try:
            with httpx.Client(timeout=1.5, trust_env=False) as client:
                resp = client.get(f"{self.base_url}/api/tags")
                resp.raise_for_status()
                data = resp.json()
            models = [m.get("name", "") for m in data.get("models", []) if m.get("name")]
            installed = any(
                m == self.model_name or m.startswith(f"{self.model_name}:") for m in models
            )
            return {
                "base_url": self.base_url,
                "configured_model": self.model_name,
                "reachable": True,
                "installed_models": models,
                "active_model_installed": installed,
                "mode": "LOCAL_OLLAMA" if installed else "LOCAL_OLLAMA_MODEL_MISSING",
            }
        except Exception:
            return {
                "base_url": self.base_url,
                "configured_model": self.model_name,
                "reachable": False,
                "installed_models": [],
                "active_model_installed": False,
                "mode": "DETERMINISTIC_FALLBACK",
            }

    def generate_chat(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.1,
    ) -> str:
        """Send chat completion request strictly to loopback Ollama."""
        validate_loopback_url(self.base_url)
        payload = {
            "model": self.model_name,
            "messages": messages,
            "stream": False,
            "options": {
                "temperature": temperature,
                "num_ctx": self.num_ctx,
                "num_predict": self.num_predict,
            },
        }
        try:
            with httpx.Client(timeout=self.timeout_sec, trust_env=False) as client:
                resp = client.post(f"{self.base_url}/api/chat", json=payload)
                resp.raise_for_status()
                body = resp.json()
        except httpx.TimeoutException as exc:
            raise LocalLLMTimeoutError(
                f"Local LLM timed out after {self.timeout_sec:.0f}s at {self.base_url} ({type(exc).__name__})"
            ) from exc
        except httpx.ConnectError as exc:
            raise LocalLLMUnavailableError(
                f"Local LLM daemon unreachable at {self.base_url} ({type(exc).__name__})"
            ) from exc
        except Exception as exc:
            raise LocalLLMUnavailableError(
                f"Local LLM request failed at {self.base_url} ({type(exc).__name__})"
            ) from exc

        content = (body.get("message") or {}).get("content", "")
        if not isinstance(content, str) or not content.strip():
            raise LocalLLMUnavailableError("Local LLM returned an empty response.")
        return content.strip()
