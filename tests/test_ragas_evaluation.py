"""Offline Ragas evaluation: E5 LangChain adapter, API limits & revocation, and loopback-only judge."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Iterator

import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.api import create_app
from app.db import DatabaseManager
from app.embeddings import EmbeddingEngine
from app.evaluation import METRICS, LocalE5LangChainEmbeddings, evaluate_rag_samples
from app.ingest import IngestService, IngestWorker
from app.rag import DeterministicTestLLMClient, SearchAndRAGService
from app.security import EncryptedFileStore, Principal, create_access_token, enable_offline_network_guard
from app.synthetic import generate_confidential_policy_pdf, generate_digital_certificate_pdf

EVALUATOR = ["doc:read", "search:query", "confidential:read", "eval:run"]


def test_local_e5_langchain_adapter_prefixes_and_stays_offline() -> None:
    seen: list[list[str]] = []

    class FakeSentenceTransformer:
        def encode(self, texts: list[str], **_: Any) -> np.ndarray:
            seen.append(list(texts))
            return np.ones((len(texts), 4), dtype=np.float32) / 2.0

    engine = EmbeddingEngine(model_path="unused-in-test")
    engine._model = FakeSentenceTransformer()
    adapter = LocalE5LangChainEmbeddings(engine)
    with enable_offline_network_guard():
        docs = adapter.embed_documents(["Audit setiap 12 bulan.", " Komite kredit "])
        query = adapter.embed_query("Berapa bulan audit?")
    assert seen == [
        ["passage: Audit setiap 12 bulan.", "passage: Komite kredit"],
        ["query: Berapa bulan audit?"],
    ]
    assert len(docs) == 2 and len(query) == 4


@pytest.fixture()
def corpus(pg_db: DatabaseManager, tmp_path: Path) -> dict[str, Any]:
    store = EncryptedFileStore(tmp_path / "private")
    service = IngestService(pg_db, store)
    cert, cert_truth = generate_digital_certificate_pdf(seed=21, cert_no="CERT-EXIM-001")
    policy, policy_truth = generate_confidential_policy_pdf(
        seed=9, workspace_label="DIVISI-KREDIT", canary_code="CANARY-KREDIT", sla_hours=4,
    )
    cert_id = service.enqueue_upload("sertifikat.pdf", cert, "corp-a", "admin").document_id
    policy_id = service.enqueue_upload("kebijakan.pdf", policy, "corp-a", "admin").document_id
    worker = IngestWorker(pg_db, store, worker_id="ragas-test")
    while worker.process_next_job():
        pass
    qa = cert_truth["qa_pairs"][0]
    return {
        "store": store,
        "samples": [
            {"question": qa["question"], "ground_truth": qa["expected_substring"], "document_id": cert_id},
            {
                "question": policy_truth["test_question"],
                "ground_truth": policy_truth["expected_answer_substring"],
                "document_id": policy_id,
            },
            {"question": "Siapa gubernur Sulawesi pada tahun 2073?", "ground_truth": None},
        ],
    }


def _auth(user: str, perms: list[str]) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user, 'corp-a', 'fixture', perms)}"}


def test_ragas_api_limits_permissions_scores_and_mid_run_revocation(
    pg_db: DatabaseManager, corpus: dict[str, Any],
) -> None:
    client = TestClient(create_app(pg_db, corpus["store"], DeterministicTestLLMClient()))
    evaluator = _auth("evaluator", EVALUATOR)
    body = {"samples": corpus["samples"]}

    too_many = {"samples": [corpus["samples"][0]] * 11}
    assert client.post("/api/v1/eval/ragas", headers=evaluator, json=too_many).status_code == 422
    assert client.post("/api/v1/eval/ragas", headers=_auth("staff", ["search:query"]), json=body).status_code == 403

    resp = client.post("/api/v1/eval/ragas", headers=evaluator, json=body)
    assert resp.status_code == 200, resp.text
    report = resp.json()
    assert report["judge_mode"] == "deterministic_offline"
    assert report["sample_count"] == 3
    assert set(report["aggregate"]) == set(METRICS)
    cert_s, policy_s, absent_s = report["samples"]
    for s in (cert_s, policy_s):
        assert s["status"] == "ok"
        assert s["metrics"]["citation_accuracy"] == 1.0
        assert s["metrics"]["abstention_accuracy"] == 1.0
        assert s["metrics"]["context_recall"] == 1.0
        assert s["metrics"]["faithfulness"] > 0.5
    assert absent_s["status"] == "bukti_tidak_cukup"
    assert absent_s["metrics"]["abstention_accuracy"] == 1.0
    assert absent_s["metrics"]["context_recall"] is None
    assert report["aggregate"]["abstention_accuracy"] == 1.0

    # A caller without confidential clearance gets an honest abstention on the confidential sample.
    restricted = client.post("/api/v1/eval/ragas", headers=_auth("restricted", ["search:query", "eval:run"]), json=body)
    assert restricted.json()["samples"][1]["status"] == "bukti_tidak_cukup"
    assert restricted.json()["samples"][1]["metrics"]["abstention_accuracy"] == 0.0

    class RevokingLLM(DeterministicTestLLMClient):
        def generate_grounded(self, question, context_blocks):
            with pg_db.owner_session() as s:
                s.execute(text("""
                    INSERT INTO access_revocations (tenant_id, user_id, permission)
                    VALUES ('corp-a', 'evaluator', 'confidential:read') ON CONFLICT DO NOTHING
                """))
            return super().generate_grounded(question, context_blocks)

    revoking = TestClient(create_app(pg_db, corpus["store"], RevokingLLM()))
    aborted = revoking.post("/api/v1/eval/ragas", headers=evaluator, json=body)
    assert aborted.status_code == 403
    assert "aggregate" not in aborted.text


class _FakeJudge(BaseHTTPRequestHandler):
    """OpenAI-compatible loopback judge that answers each Ragas prompt by its output schema."""

    calls: list[str] = []

    def log_message(self, *_: Any) -> None:  # keep pytest output clean
        return

    def do_POST(self) -> None:  # noqa: N802
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        prompt = "\n".join(str(m.get("content")) for m in body["messages"])
        if "noncommittal" in prompt:
            kind, content = "relevancy", {"question": "Berapa bulan siklus audit pengawasan?", "noncommittal": 0}
        elif "attributed" in prompt:
            kind, content = "recall", {"classifications": [{"statement": "s", "reason": "r", "attributed": 1}]}
        elif "statements" in prompt and "verdict" in prompt:
            kind, content = "nli", {"statements": [{"statement": "s", "reason": "r", "verdict": 1}]}
        elif "statements" in prompt:
            kind, content = "statements", {"statements": ["Siklus audit adalah 12 bulan."]}
        else:
            kind, content = "precision", {"reason": "r", "verdict": 1}
        type(self).calls.append(kind)
        payload = json.dumps({
            "id": "chatcmpl-judge", "object": "chat.completion", "created": 1700000000, "model": body["model"],
            "choices": [{"index": 0, "finish_reason": "stop",
                         "message": {"role": "assistant", "content": json.dumps(content)}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 10, "total_tokens": 20},
        }).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


@pytest.fixture()
def loopback_judge() -> Iterator[str]:
    _FakeJudge.calls = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), _FakeJudge)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()


def test_ragas_judge_runs_against_loopback_server_under_offline_guard(
    pg_db: DatabaseManager, corpus: dict[str, Any], loopback_judge: str,
) -> None:
    rag = SearchAndRAGService(pg_db, DeterministicTestLLMClient())
    principal = Principal("evaluator", "corp-a", "fixture", frozenset(EVALUATOR))
    with enable_offline_network_guard():
        report = evaluate_rag_samples(rag, principal, corpus["samples"][:2], judge_base_url=loopback_judge)
    assert report["judge_mode"] == "ragas_local_llm", report
    assert {"relevancy", "recall", "nli", "statements", "precision"} <= set(_FakeJudge.calls)
    for s in report["samples"]:
        assert s["metrics"]["context_recall"] == 1.0
        assert s["metrics"]["faithfulness"] == 1.0
        assert s["metrics"]["context_precision"] is not None
        assert s["metrics"]["answer_relevancy"] is not None

    with pytest.raises(Exception, match="loopback"):
        evaluate_rag_samples(rag, principal, corpus["samples"][:1], judge_base_url="https://api.openai.com")
