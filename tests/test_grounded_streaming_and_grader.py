"""Short evidence labels, token streaming with withdrawal, and the tolerant automatic answer check."""

from __future__ import annotations

import json
from collections.abc import Iterator
from functools import partial
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app.api import create_app
from app.db import DatabaseManager
from app.evaluation import answer_matches_ground_truth
from app.evidence import EvidenceBlock
from app.inference import (
    AnswerFieldStreamer,
    DeterministicTestLLMClient,
    LlamaCppServerClient,
    LLMGenerationOutput,
    build_grounded_user_prompt,
    resolve_evidence_ids,
)
from app.ingest import IngestService
from app.ingest_worker import IngestWorker
from app.security import EncryptedFileStore, create_access_token
from app.synthetic import generate_confidential_policy_pdf

BLOCKS: list[EvidenceBlock] = [
    {"evidence_id": "11111111-aaaa-4bbb-8ccc-000000000001", "document_id": "d1", "filename": "sop.pdf", "page_num": 1, "content": "SLA 4 jam kerja."},
    {"evidence_id": "22222222-aaaa-4bbb-8ccc-000000000002", "document_id": "d2", "filename": "kebijakan.pdf", "page_num": 3, "content": "Plafon Rp 15 miliar."},
]
ID1, ID2 = BLOCKS[0]["evidence_id"], BLOCKS[1]["evidence_id"]


def test_prompt_uses_short_labels_and_citations_map_back_to_real_ids() -> None:
    prompt = build_grounded_user_prompt("Berapa plafon?", BLOCKS)
    assert "[B1 | halaman=1 | dokumen=sop.pdf]" in prompt and "[B2 | halaman=3 | dokumen=kebijakan.pdf]" in prompt
    assert ID1 not in prompt

    assert resolve_evidence_ids(["B2"], BLOCKS) == [ID2]
    assert resolve_evidence_ids(["[b1]", "B1"], BLOCKS) == [ID1]
    # What Qwen3-1.7B actually wrote on the GPU: the real id with a stray prefix
    assert resolve_evidence_ids([f"evidence_id={ID2}"], BLOCKS) == [ID2]
    assert resolve_evidence_ids([ID1], BLOCKS) == [ID1]
    # Unknown citations stay unknown so the caller still rejects the answer
    assert resolve_evidence_ids(["B7", "halaman 3"], BLOCKS) == ["B7", "halaman 3"]
    assert resolve_evidence_ids("B1", BLOCKS) == []


@pytest.mark.parametrize("step", [1, 2, 3, 7, 200])
def test_answer_field_streamer_emits_only_the_answer_value(step: int) -> None:
    raw = json.dumps({"status": "ok", "answer": 'Plafon "UKM" Rp 15 miliar\nper debitur é', "evidence_ids": ["B2"]})
    streamer = AnswerFieldStreamer()
    out = "".join(streamer.feed(raw[i : i + step]) for i in range(0, len(raw), step))
    assert out == 'Plafon "UKM" Rp 15 miliar\nper debitur é'


def _sse_body(content: str, step: int = 4) -> bytes:
    lines = [
        "data: " + json.dumps({"choices": [{"delta": {"content": content[i : i + step]}}]})
        for i in range(0, len(content), step)
    ]
    return ("\n\n".join([*lines, "data: [DONE]"]) + "\n\n").encode()


def test_iter_grounded_streams_answer_text_before_the_parsed_result(monkeypatch: pytest.MonkeyPatch) -> None:
    model_json = json.dumps({"status": "ok", "answer": "Rp 15 miliar", "evidence_ids": [f"evidence_id={ID2}"]})

    def serve(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        assert payload["stream"] is True
        return httpx.Response(200, content=_sse_body(model_json), headers={"content-type": "text/event-stream"})

    monkeypatch.setattr("app.inference.httpx.Client", partial(httpx.Client, transport=httpx.MockTransport(serve)))
    items = list(LlamaCppServerClient("http://127.0.0.1:8081", "test.gguf").iter_grounded("Berapa plafon?", BLOCKS))

    pieces, final = items[:-1], items[-1]
    assert len(pieces) > 1 and all(isinstance(p, str) for p in pieces)
    assert "".join(pieces) == "Rp 15 miliar"
    assert isinstance(final, LLMGenerationOutput)
    assert (final.status, final.answer, final.evidence_ids) == ("ok", "Rp 15 miliar", [ID2])


Q_PLAFON = "Berapa miliar batas plafon pembiayaan modal kerja ekspor segmen UKM pada kebijakan Revisi-2?"
Q_TOLERANSI = "Berapa persen batas toleransi diskrepansi nilai invoice komersial pada edisi 2025-V1 dan 2026-V2?"


@pytest.mark.parametrize(
    ("question", "truth", "answer", "expected"),
    [
        # The two real Qwen3-4B answers that the substring check marked wrong
        (Q_PLAFON, "Rp 15 miliar", "15", True),
        (Q_TOLERANSI, "5 persen dan 2 persen", "5 persen untuk 2025-V1 dan 2 persen untuk 2026-V2", True),
        (Q_TOLERANSI, "5 persen dan 2 persen", "Pada edisi 2025-V1 adalah 5 persen, dan pada edisi 2026-V2 adalah 2 persen.", True),
        (Q_PLAFON, "Rp 15 miliar", "Rp 15 miliar", True),
        ("Setiap berapa bulan audit dilaksanakan?", "6 bulan", "Setiap 6 bulan", True),
        ("Siapa penerbit sertifikat?", "Kementerian Perdagangan", "Diterbitkan oleh Kementerian Perdagangan RI", True),
        # Wrong value, wrong unit, missing half, or an extra value must still fail
        (Q_PLAFON, "Rp 15 miliar", "Rp 10 miliar", False),
        (Q_PLAFON, "Rp 15 miliar", "15 juta", False),
        (Q_TOLERANSI, "5 persen dan 2 persen", "5 persen", False),
        (Q_TOLERANSI, "5 persen dan 2 persen", "5 persen dan 2 persen atau 8 persen", False),
        ("Berapa jam batas pemeriksaan?", "4 jam kerja", "4 hari", False),
        ("Siapa penerbit sertifikat?", "Kementerian Perdagangan", "Kementerian Keuangan", False),
        (Q_PLAFON, "Rp 15 miliar", None, False),
    ],
)
def test_automatic_answer_check(question: str, truth: str, answer: str | None, expected: bool) -> None:
    assert answer_matches_ground_truth(question, truth, answer) is expected


def _parse_sse_events(raw_body: str) -> list[dict[str, Any]]:
    return [json.loads(line[6:]) for block in raw_body.split("\n\n") for line in block.splitlines() if line.startswith("data: ")]


class _TokenStreamingLLM:
    """Streams a fixed answer piece by piece, then reports it with or without valid citations."""

    def __init__(self, answer: str, *, cite: bool) -> None:
        self.answer, self.cite = answer, cite

    def generate_grounded(self, question: str, context_blocks: list[EvidenceBlock]) -> LLMGenerationOutput:
        return DeterministicTestLLMClient().generate_grounded(question, context_blocks)

    def iter_grounded(self, question: str, context_blocks: list[EvidenceBlock]) -> Iterator[str | LLMGenerationOutput]:
        words = self.answer.split(" ")
        for i, word in enumerate(words):
            yield word if i == 0 else f" {word}"
        yield LLMGenerationOutput(status="ok", answer=self.answer, evidence_ids=[context_blocks[0]["evidence_id"]] if self.cite else ["B9"])


def test_stream_route_sends_tokens_live_and_withdraws_an_ungrounded_answer(pg_db: DatabaseManager, tmp_path: Path) -> None:
    store = EncryptedFileStore(tmp_path / "priv_tok")
    pdf, meta = generate_confidential_policy_pdf(seed=41, workspace_label="SOP-TF", canary_code="TF-V2", sla_hours=4)
    IngestService(db=pg_db, store=store).enqueue_upload("SOP-Trade-Finance.pdf", pdf, "exim-demo", "u-staff", is_demo_data=True)
    worker = IngestWorker(db=pg_db, store=store, worker_id="w-tok")
    while worker.process_next_job():
        pass
    headers = {"Authorization": "Bearer " + create_access_token("u-staff", "exim-demo", "client", ["doc:read", "confidential:read", "search:query"])}

    def run(llm: Any) -> list[dict[str, Any]]:
        client = TestClient(create_app(db=pg_db, store=store, llm_client=llm))
        resp = client.post("/api/v1/query/stream", json={"question": meta["test_question"]}, headers=headers)
        assert resp.status_code == 200
        return _parse_sse_events(resp.text)

    good = run(_TokenStreamingLLM("4 jam kerja", cite=True))
    kinds = [e["event"] for e in good]
    assert kinds.count("delta") == 3 and "reset" not in kinds
    assert "".join(e["delta"] for e in good if e["event"] == "delta") == "4 jam kerja"
    assert good[-1]["event"] == "result" and good[-1]["status"] == "ok" and good[-1]["citations"]

    # Same text but an unknown citation: the provisional tokens are withdrawn before the abstention
    bad = run(_TokenStreamingLLM("4 jam kerja", cite=False))
    kinds = [e["event"] for e in bad]
    assert "delta" in kinds and "reset" in kinds
    assert kinds.index("reset") > max(i for i, k in enumerate(kinds) if k == "delta")
    assert bad[-1]["status"] == "bukti_tidak_cukup" and bad[-1]["answer"] is None and bad[-1]["citations"] == []
