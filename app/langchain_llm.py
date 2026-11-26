"""Pure-Python local LangChain transport for loopback llama.cpp with optional NIK-redacted loopback Langfuse tracing."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from urllib.parse import urlparse

import httpx
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from app.config import settings
from app.security import LOOPBACK_HOSTS, NIK_PATTERN


class LocalInferenceError(RuntimeError):
    """Raised when local LangChain inference fails or violates loopback policy."""


def validate_loopback_url(url: str, *, offline_mode: bool | None = None) -> str:
    """Validate that a local service URL targets loopback when OFFLINE_MODE is active."""
    cleaned = url.strip().rstrip("/")
    parsed = urlparse(cleaned)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise LocalInferenceError(f"URL layanan lokal tidak valid: {url!r}")
    enforce_offline = settings.offline_mode if offline_mode is None else offline_mode
    host = parsed.hostname.lower()
    if enforce_offline and not (host in LOOPBACK_HOSTS or host.startswith("127.")):
        raise LocalInferenceError(f"Akses non-loopback ditolak saat OFFLINE_MODE aktif: {host}")
    return cleaned


class RedactingLangfuseCallback(BaseCallbackHandler):
    """Redacts 16-digit NIKs before forwarding span metadata to a loopback-only Langfuse sink."""

    def __init__(self, sink: Callable[[dict[str, Any]], None] | None = None) -> None:
        self._sink = sink

    @staticmethod
    def _scrub(value: str) -> str:
        return NIK_PATTERN.sub("[REDACTED_NIK]", value)

    def on_llm_start(
        self,
        serialized: dict[str, Any],
        prompts: list[str],
        **kwargs: Any,
    ) -> None:
        if self._sink is None:
            return
        self._sink(
            {
                "event": "llm_start",
                "model": serialized.get("name", "local_llm"),
                "prompt_count": len(prompts),
                "preview": [self._scrub(p[:120]) for p in prompts[:2]],
            }
        )


def _optional_callbacks() -> list[BaseCallbackHandler]:
    if not settings.langfuse_enabled:
        return []
    host = validate_loopback_url(settings.langfuse_host, offline_mode=settings.offline_mode)
    try:
        from langfuse import Langfuse  # type: ignore[import-untyped]

        client = Langfuse(
            host=host,
            public_key=settings.langfuse_public_key or "local-pk",
            secret_key=settings.langfuse_secret_key or "local-sk",
        )

        def _record_span(event: dict[str, Any]) -> None:
            try:
                client.event(name=event["event"], metadata=event)
            except Exception:
                pass

        return [RedactingLangfuseCallback(sink=_record_span)]
    except Exception:
        return [RedactingLangfuseCallback(sink=None)]


def build_local_chat_model(
    base_url: str,
    model_name: str,
    max_tokens: int,
    timeout_seconds: float,
    *,
    http_client: httpx.Client | None = None,
    http_async_client: httpx.AsyncClient | None = None,
    extra_body: dict[str, Any] | None = None,
    response_format: dict[str, Any] | None = None,
) -> ChatOpenAI:
    """Create a loopback-locked LangChain ChatOpenAI client targeting local llama-server."""
    safe_base = validate_loopback_url(base_url, offline_mode=settings.offline_mode)
    openai_base = safe_base if safe_base.endswith("/v1") else f"{safe_base}/v1"
    client = http_client or httpx.Client(timeout=timeout_seconds, trust_env=False)
    async_client = http_async_client or httpx.AsyncClient(timeout=timeout_seconds, trust_env=False)
    model_kwargs: dict[str, Any] = {}
    if response_format is not None:
        model_kwargs["response_format"] = response_format

    return ChatOpenAI(
        model=model_name,
        api_key="local-llama-cpp",
        base_url=openai_base,
        temperature=0.0,
        max_tokens=max_tokens,
        timeout=timeout_seconds,
        max_retries=0,
        http_client=client,
        http_async_client=async_client,
        extra_body=extra_body or {},
        model_kwargs=model_kwargs,
        callbacks=_optional_callbacks(),
    )


def complete_with_langchain(base_url: str, payload: dict[str, Any], timeout_seconds: float) -> str:
    """Invoke local llama-server via LangChain ChatOpenAI with strict loopback & zero-proxy isolation."""
    safe_base = validate_loopback_url(base_url, offline_mode=settings.offline_mode)
    raw_messages = payload.get("messages") or []
    lc_messages = []
    for msg in raw_messages:
        role = msg.get("role")
        content = str(msg.get("content") or "")
        if role == "system":
            lc_messages.append(SystemMessage(content=content))
        else:
            lc_messages.append(HumanMessage(content=content))

    extra_body: dict[str, Any] = {}
    if "chat_template_kwargs" in payload:
        extra_body["chat_template_kwargs"] = payload["chat_template_kwargs"]
    if "top_p" in payload:
        extra_body["top_p"] = payload["top_p"]

    http_client = httpx.Client(timeout=timeout_seconds, trust_env=False)
    try:
        chat = build_local_chat_model(
            base_url=safe_base,
            model_name=str(payload.get("model") or settings.llm_model_name),
            max_tokens=int(payload.get("max_tokens") or settings.llm_max_tokens),
            timeout_seconds=timeout_seconds,
            http_client=http_client,
            extra_body=extra_body,
            response_format=payload.get("response_format"),
        )
        result = chat.invoke(lc_messages)
        content = result.content
        if isinstance(content, str):
            return content
        return "".join(str(part) for part in content)
    except LocalInferenceError:
        raise
    except Exception as exc:
        raise LocalInferenceError(f"Inferensi LangChain lokal gagal: {type(exc).__name__}") from exc
    finally:
        http_client.close()
