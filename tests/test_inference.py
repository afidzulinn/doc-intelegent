"""Exercise the llama.cpp transport independently of PostgreSQL and model weights."""

from __future__ import annotations

import json
from functools import partial

import httpx
import pytest

from app.inference import LlamaCppServerClient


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
def test_llama_cpp_json_contract(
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
        assert "[evidence_id=page-1 | halaman=1 | dokumen=sertifikat.pdf]" in payload["messages"][1]["content"]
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
