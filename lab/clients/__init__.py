"""Model clients. make_client() builds one by name from the settings."""

from __future__ import annotations

from typing import Any

from lab.core.types import ModelClient

CLIENTS = ("lmstudio", "llamacpp", "anthropic", "fake")


def make_client(
    name: str,
    settings: dict[str, Any],
    *,
    use_anthropic: bool = False,
    max_cost_usd: float | None = None,
    model: str | None = None,
) -> ModelClient:
    if name == "lmstudio":
        from lab.clients.lmstudio import LMStudioClient

        table = settings.get("lmstudio", {})
        lms = table.get("lms", "auto") or None
        return LMStudioClient(table.get("url", "http://localhost:1234"), model or table.get("model"), lms)
    if name == "llamacpp":
        from lab.clients.llamacpp import LlamaCppClient

        return LlamaCppClient(settings.get("llamacpp", {}).get("url", "http://localhost:8080"))
    if name == "anthropic":
        from lab.clients.anthropic import build_anthropic

        return build_anthropic(settings, use_flag=use_anthropic, max_cost_usd=max_cost_usd, model=model)
    if name == "fake":
        from lab.clients.fake import FakeClient

        return FakeClient()
    raise ValueError(f"unknown client {name!r}; choose from {', '.join(CLIENTS)}")
