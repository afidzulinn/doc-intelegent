"""Exercise local LangChain & httpx llama.cpp transports independently of PostgreSQL and model weights."""

from __future__ import annotations

import json
from functools import partial

import httpx
import pytest

from app.inference import LlamaCppServerClient, create_llm_client
from app.langchain_llm import (
    LocalInferenceError,
    RedactingLangfuseCallback,
    complete_with_langchain,
    validate_loopback_url,
)


@pytest.mark.parametrize(
    ("model_content", "expected_status", "expected_answer", "expected_ids"),
    [
        (
            '<think>internal text</think>{"status":"ok","answer":"12 bulan","evidence_ids":["page-1"]}',
            "ok",
            "12 bulan",
            ["page-1"],
        ),
        ("invalid JSON", "bukti_tidak_cukup", "", []),
    ],
)
def test_llama_cpp_json_contract_httpx(
    monkeypatch: pytest.MonkeyPatch,
    model_content: str,
    expected_status: str,
    expected_answer: str,
    expected_ids: list[str],
) -> None:
    def serve(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url == "http://127.0.0.1:8081/v1/chat/completions"
        payload = json.loads(request.content)
        assert payload["model"] == "test.gguf"
        assert payload["max_tokens"] == 48
        assert payload["response_format"] == {"type": "json_object"}
        assert payload["chat_template_kwargs"] == {"enable_thinking": False}
        assert "[B1 | halaman=1 | dokumen=sertifikat.pdf]" in payload["messages"][1]["content"]
        return httpx.Response(200, json={"choices": [{"message": {"content": model_content}}]})

    client_factory = partial(httpx.Client, transport=httpx.MockTransport(serve))
    monkeypatch.setattr("app.inference.httpx.Client", client_factory)
    client = LlamaCppServerClient("http://127.0.0.1:8081", "test.gguf", max_tokens=48)
    result = client.generate_grounded(
        "Berapa bulan siklus audit?",
        [{
            "evidence_id": "page-1",
            "document_id": "doc-1",
            "filename": "sertifikat.pdf",
            "page_num": 1,
            "content": "Audit setiap 12 bulan.",
        }],
    )

    assert result.status == expected_status
    assert result.answer == expected_answer
    assert result.evidence_ids == expected_ids


def test_langchain_transport_sends_openai_compatible_payload_and_strips_think(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[dict] = []

    def serve(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert str(request.url) == "http://127.0.0.1:8081/v1/chat/completions"
        body = json.loads(request.content)
        seen.append(body)
        assert body["model"] == "test.gguf"
        assert body["chat_template_kwargs"] == {"enable_thinking": False}
        assert body["response_format"] == {"type": "json_object"}
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-local-1",
                "object": "chat.completion",
                "created": 1700000000,
                "model": "test.gguf",
                "choices": [
                    {
                        "index": 0,
                        "message": {
                            "role": "assistant",
                            "content": '<think>hidden</think>{"status":"ok","answer":"14 hari kerja","evidence_ids":["chunk-1"]}',
                        },
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 42, "completion_tokens": 18, "total_tokens": 60},
            },
        )

    real_client = httpx.Client

    class MockedLoopbackClient(real_client):  # type: ignore[misc, valid-type]
        """Real httpx.Client subclass so the openai SDK isinstance() check still passes."""

        def __init__(self, *args, **kwargs) -> None:
            kwargs["transport"] = httpx.MockTransport(serve)
            super().__init__(*args, **kwargs)

    monkeypatch.setattr("app.langchain_llm.httpx.Client", MockedLoopbackClient)
    client = LlamaCppServerClient(
        "http://127.0.0.1:8081",
        "test.gguf",
        max_tokens=48,
        completion_transport=complete_with_langchain,
    )
    result = client.generate_grounded(
        "Berapa hari batas remediasi?",
        [{
            "evidence_id": "chunk-1",
            "document_id": "doc-1",
            "filename": "sertifikat.pdf",
            "page_num": 2,
            "content": "Batas remediasi temuan kritikal adalah 14 hari kerja.",
        }],
    )
    assert len(seen) == 1
    assert result.status == "ok"
    assert result.answer == "14 hari kerja"
    assert result.evidence_ids == ["chunk-1"]


def test_non_loopback_llm_or_langfuse_url_rejected_in_offline_mode() -> None:
    assert validate_loopback_url("http://127.0.0.1:8081", offline_mode=True) == "http://127.0.0.1:8081"
    assert validate_loopback_url("http://localhost:3000/", offline_mode=True) == "http://localhost:3000"
    with pytest.raises(LocalInferenceError, match="loopback"):
        validate_loopback_url("https://api.openai.com/v1", offline_mode=True)
    with pytest.raises(LocalInferenceError, match="loopback"):
        validate_loopback_url("https://cloud.langfuse.com", offline_mode=True)


def test_redacting_langfuse_callback_masks_nik_and_drops_raw_prompt_secrets() -> None:
    recorded: list[dict] = []
    cb = RedactingLangfuseCallback(sink=recorded.append)
    cb.on_llm_start(
        {"name": "ChatOpenAI"},
        ["Periksa NIK 3171011508900001 pada dokumen sertifikat"],
    )
    assert len(recorded) == 1
    assert "3171011508900001" not in json.dumps(recorded[0])
    assert "[REDACTED_NIK]" in json.dumps(recorded[0])


def test_create_llm_client_maps_legacy_ai_sdk_to_langchain(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.inference.settings.llm_transport", "ai_sdk")
    cli = create_llm_client("http://127.0.0.1:8081", "test.gguf")
    assert cli._complete is complete_with_langchain
