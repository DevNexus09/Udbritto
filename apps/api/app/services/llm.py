"""Gemini/OpenRouter fallback chain, shared by the listing parser and the assistant.

Routes are "provider:model,..." strings from settings: each call tries them in order and falls
back to the next on any error. Every provider is spoken to through its OpenAI-compatible
chat-completions endpoint.
"""

import asyncio
import logging
from collections.abc import Callable
from typing import Any

import httpx

from app.config import get_settings

ROUTE_TIMEOUT = 20.0  # seconds one route may take before falling back to the next
PROVIDER_URLS = {
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
    "openrouter": "https://openrouter.ai/api/v1/chat/completions",
}
log = logging.getLogger(__name__)


class LLMError(Exception):
    """Every route in the chain failed (or none has an API key)."""


def routes(raw: str) -> list[tuple[str, str]]:
    """A "provider:model,..." setting as (provider, model) pairs, in fallback order."""
    # Split on the first ":" only: OpenRouter model ids carry their own (":free").
    return [(p, m) for p, _, m in (r.strip().partition(":") for r in raw.split(",") if r.strip())]


_http: httpx.AsyncClient | None = None


def _client() -> httpx.AsyncClient:
    """One pooled client for all LLM calls, made on first use; app lifespan closes it."""
    global _http
    if _http is None or _http.is_closed:
        # Reads unbounded here: complete()'s per-route asyncio.timeout is the limit.
        _http = httpx.AsyncClient(timeout=httpx.Timeout(None, connect=10.0))
    return _http


async def close_http() -> None:
    if _http is not None:
        await _http.aclose()


async def _post(provider: str, model: str, body: dict[str, Any]) -> dict[str, Any]:
    """One chat-completions call; returns choices[0]. Raises on any HTTP or shape problem."""
    key = {"gemini": get_settings().gemini_api_key, "openrouter": get_settings().openrouter_api_key}
    if not key[provider]:
        raise LLMError(f"no API key for {provider}")
    r = await _client().post(
        PROVIDER_URLS[provider],
        json={**body, "model": model},
        headers={"Authorization": f"Bearer {key[provider]}"},
    )
    r.raise_for_status()
    choice: dict[str, Any] = r.json()["choices"][0]
    if not isinstance(choice.get("message"), dict):
        raise LLMError(f"{provider} reply has no message")
    return choice


async def complete[T](
    body: dict[str, Any],
    raw_routes: str,
    read: Callable[[dict[str, Any]], T],
    route_timeout: float = ROUTE_TIMEOUT,
) -> T:
    """First route whose reply `read` accepts; `read` raises ValueError to try the next one."""
    for provider, model in routes(raw_routes):
        try:
            async with asyncio.timeout(route_timeout):  # total, not per read like httpx's
                return read(await _post(provider, model, body))
        except (
            LLMError,
            TimeoutError,
            httpx.HTTPError,
            KeyError,
            IndexError,
            TypeError,
            ValueError,  # includes pydantic's ValidationError
        ) as e:
            log.warning("llm route %s:%s failed: %r", provider, model, e)
    raise LLMError("all routes failed")
