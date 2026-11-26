"""Tests for Task 1: Migration 0004, /auth/me view separation, page preview RBAC, and SSE streaming chat."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import text

from app.accounts import upsert_account
from app.api import create_app
from app.db import DatabaseManager
from app.evidence import EvidenceBlock
from app.inference import DeterministicTestLLMClient, LLMGenerationOutput
from app.ingest import IngestService
from app.ingest_worker import IngestWorker
from app.security import EncryptedFileStore, create_access_token
from app.synthetic import (
    generate_blurry_glare_skewed_ktp_image,
    generate_confidential_policy_pdf,
    generate_digital_certificate_pdf,
)


def _parse_sse_events(raw_body: str) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    for block in raw_body.split("\n\n"):
        for line in block.splitlines():
            if line.startswith("data: "):
                events.append(json.loads(line[6:]))
    return events


def test_auth_me_separates_client_vs_evaluator_views(pg_db: DatabaseManager, tmp_path: Path) -> None:
    store = EncryptedFileStore(tmp_path / "priv")
    app = create_app(db=pg_db, store=store, llm_client=DeterministicTestLLMClient())
    client = TestClient(app)

    upsert_account(
        pg_db,
        username="klien-demo",
        password="PasswordKlien123!",
        tenant_id="exim-demo",
        role="client",
        permissions=["doc:upload", "doc:read", "pii:read_sensitive", "search:query", "confidential:read"],
    )
    upsert_account(
        pg_db,
        username="evaluator-admin",
        password="PasswordEval123!",
        tenant_id="exim-demo",
        role="evaluator",
        permissions=[
            "doc:upload",
            "doc:read",
            "doc:review",
            "doc:delete",
            "pii:read_sensitive",
            "pii:read_unmasked",
            "confidential:read",
            "search:query",
            "eval:run",
            "dataset:export",
        ],
    )

    tok_client = client.post("/api/v1/auth/login", json={"username": "klien-demo", "password": "PasswordKlien123!"}).json()["access_token"]
    tok_eval = client.post("/api/v1/auth/login", json={"username": "evaluator-admin", "password": "PasswordEval123!"}).json()["access_token"]

    me_client = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok_client}"})
    assert me_client.status_code == 200
    body_c = me_client.json()
    assert body_c["username"] == "klien-demo"
    assert body_c["view_mode"] == "client"
    assert body_c["allowed_pages"] == ["dokumen", "chat"]

    me_eval = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok_eval}"})
    assert me_eval.status_code == 200
    body_e = me_eval.json()
    assert body_e["username"] == "evaluator-admin"
    assert body_e["view_mode"] == "evaluator"
    assert body_e["allowed_pages"] == ["dokumen", "chat", "evaluasi", "sizing"]


def test_demo_flag_ocr_summary_and_page_preview_rbac(pg_db: DatabaseManager, tmp_path: Path) -> None:
    store = EncryptedFileStore(tmp_path / "priv_prev")
    ingest = IngestService(db=pg_db, store=store)
    worker = IngestWorker(db=pg_db, store=store, worker_id="w-t1")

    cert_pdf, _ = generate_digital_certificate_pdf(seed=31)
    ktp_png, _ = generate_blurry_glare_skewed_ktp_image(seed=31, blurry=False, glare=False, skew_deg=0.0)

    q_cert = ingest.enqueue_upload("sertifikat-demo.pdf", cert_pdf, "exim-demo", "u-klien", is_demo_data=True)
    q_ktp = ingest.enqueue_upload("ktp-demo.png", ktp_png, "exim-demo", "u-klien", is_demo_data=True)
    while worker.process_next_job():
        pass

    app = create_app(db=pg_db, store=store, llm_client=DeterministicTestLLMClient())
    client = TestClient(app)

    tok_masked = create_access_token(
        "u-klien",
        "exim-demo",
        "client",
        ["doc:read", "pii:read_sensitive", "search:query"],
    )
    tok_unmasked = create_access_token(
        "u-reviewer",
        "exim-demo",
        "reviewer",
        ["doc:read", "doc:review", "pii:read_sensitive", "pii:read_unmasked", "search:query"],
    )

    listed = client.get("/api/v1/documents", headers={"Authorization": f"Bearer {tok_masked}"})
    assert listed.status_code == 200
    by_id = {d["document_id"]: d for d in listed.json()["documents"]}
    assert by_id[q_cert.document_id]["is_demo_data"] is True
    assert by_id[q_cert.document_id]["ocr_pages_count"] == 0
    assert by_id[q_cert.document_id]["page_count"] >= 1
    assert by_id[q_ktp.document_id]["is_demo_data"] is True
    assert by_id[q_ktp.document_id]["ocr_pages_count"] == 1
    assert by_id[q_ktp.document_id]["current_stage"] in ("Siap dicari", "Perlu review field")

    # General certificate page preview is allowed for client
    prev_cert = client.get(
        f"/api/v1/documents/{q_cert.document_id}/pages/1/preview",
        headers={"Authorization": f"Bearer {tok_masked}"},
    )
    assert prev_cert.status_code == 200
    assert prev_cert.headers["content-type"] == "image/png"
    assert prev_cert.content.startswith(b"\x89PNG")

    # KTP page preview requires pii:read_unmasked -> 403 for client, 200 for reviewer
    prev_ktp_denied = client.get(
        f"/api/v1/documents/{q_ktp.document_id}/pages/1/preview",
        headers={"Authorization": f"Bearer {tok_masked}"},
    )
    assert prev_ktp_denied.status_code == 403

    prev_ktp_ok = client.get(
        f"/api/v1/documents/{q_ktp.document_id}/pages/1/preview",
        headers={"Authorization": f"Bearer {tok_unmasked}"},
    )
    assert prev_ktp_ok.status_code == 200
    assert prev_ktp_ok.content.startswith(b"\x89PNG")

    # Backward compatibility: /evidence/{field_id} still returns 200 with crop_png_base64=None & masked NIK
    detail_ktp = client.get(
        f"/api/v1/documents/{q_ktp.document_id}",
        headers={"Authorization": f"Bearer {tok_masked}"},
    ).json()
    nik_field = next(f for f in detail_ktp["fields"] if f["field_name"] == "nik")
    ev_resp = client.get(
        f"/api/v1/documents/{q_ktp.document_id}/evidence/{nik_field['id']}",
        headers={"Authorization": f"Bearer {tok_masked}"},
    )
    assert ev_resp.status_code == 200
    assert ev_resp.json()["crop_png_base64"] is None
    assert "*" in (ev_resp.json()["field_value"] or "")


def test_query_sse_stream_citations_version_abstention_and_revocation_guard(pg_db: DatabaseManager, tmp_path: Path) -> None:
    store = EncryptedFileStore(tmp_path / "priv_sse")
    ingest = IngestService(db=pg_db, store=store)
    worker = IngestWorker(db=pg_db, store=store, worker_id="w-sse")

    v1_pdf, _ = generate_confidential_policy_pdf(seed=41, workspace_label="SOP-TF", canary_code="TF-V1", sla_hours=8)
    v2_pdf, meta_v2 = generate_confidential_policy_pdf(seed=41, workspace_label="SOP-TF", canary_code="TF-V2", sla_hours=4)

    q1 = ingest.enqueue_upload("SOP-Trade-Finance.pdf", v1_pdf, "exim-demo", "u-staff", is_demo_data=True)
    while worker.process_next_job():
        pass
    ingest.enqueue_upload(
        "SOP-Trade-Finance.pdf",
        v2_pdf,
        "exim-demo",
        "u-staff",
        replace_document_id=q1.document_id,
        is_demo_data=True,
    )
    while worker.process_next_job():
        pass

    app = create_app(db=pg_db, store=store, llm_client=DeterministicTestLLMClient())
    client = TestClient(app)
    tok = create_access_token("u-staff", "exim-demo", "client", ["doc:read", "confidential:read", "search:query"])

    resp_ok = client.post(
        "/api/v1/query/stream",
        json={"question": meta_v2["test_question"]},
        headers={"Authorization": f"Bearer {tok}"},
    )
    assert resp_ok.status_code == 200
    assert "text/event-stream" in resp_ok.headers["content-type"]
    events_ok = _parse_sse_events(resp_ok.text)
    types_ok = [e["event"] for e in events_ok]
    assert "meta" in types_ok and "result" in types_ok
    final_ok = next(e for e in events_ok if e["event"] == "result")
    assert final_ok["status"] == "ok"
    assert "4 jam" in (final_ok["answer"] or "")
    assert final_ok["citations"][0]["version"] == 2
    assert final_ok["retrieval_ms"] >= 0
    assert final_ok["ttft_ms"] >= 0
    assert final_ok["total_ms"] >= 0

    # Unanswerable question -> bukti_tidak_cukup
    resp_abs = client.post(
        "/api/v1/query/stream",
        json={"question": "Berapa suku bunga deposito planet Mars tahun 3010?"},
        headers={"Authorization": f"Bearer {tok}"},
    )
    events_abs = _parse_sse_events(resp_abs.text)
    final_abs = next(e for e in events_abs if e["event"] == "result")
    assert final_abs["status"] == "bukti_tidak_cukup"
    assert final_abs["citations"] == []

    # Mid-stream revocation guard: revoke access during LLM generation -> must emit error 403, zero citations
    class RevokingMidStreamLLM:
        def generate_grounded(self, question: str, context_blocks: list[EvidenceBlock]) -> LLMGenerationOutput:
            with pg_db.owner_session() as s:
                s.execute(
                    text("INSERT INTO access_revocations (tenant_id, user_id, permission) VALUES ('exim-demo', 'u-revoked', 'confidential:read') ON CONFLICT DO NOTHING")
                )
            return DeterministicTestLLMClient().generate_grounded(question, context_blocks)

    app_rev = create_app(db=pg_db, store=store, llm_client=RevokingMidStreamLLM())
    client_rev = TestClient(app_rev)
    tok_rev = create_access_token("u-revoked", "exim-demo", "client", ["doc:read", "confidential:read", "search:query"])
    resp_rev = client_rev.post(
        "/api/v1/query/stream",
        json={"question": meta_v2["test_question"]},
        headers={"Authorization": f"Bearer {tok_rev}"},
    )
    events_rev = _parse_sse_events(resp_rev.text)
    err_ev = next(e for e in events_rev if e["event"] == "error")
    assert err_ev["status_code"] == 403
    assert not any(e.get("event") == "result" and e.get("status") == "ok" for e in events_rev)
