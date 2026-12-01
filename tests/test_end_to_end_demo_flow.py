"""End-to-end verification of A7 web flow: local UI asset serving, upload -> ready -> chat -> open citation,
unanswerable abstention (bukti_tidak_cukup), and role separation across distinct accounts.
"""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from app.api import create_app
from app.db import DatabaseManager
from app.demo_seeds import DEFAULT_DEMO_PASSWORD, seed_demo_environment
from app.inference import DeterministicTestLLMClient
from app.ingest_worker import IngestWorker
from app.security import EncryptedFileStore


def _make_custom_lc_amendment_pdf() -> bytes:
    import io

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    _, h = A4
    c.setFont("Helvetica-Bold", 13)
    c.drawString(50, h - 60, "ADENDUM PROSEDUR PENCAIRAN L/C EKSPOR KOMODITAS KAKAO")
    c.setFont("Helvetica", 10.5)
    c.drawString(
        50,
        h - 92,
        "Batas waktu verifikasi dokumen pengapalan kakao ditetapkan maksimal 3 jam kerja sejak penerimaan asli.",
    )
    c.drawString(
        50,
        h - 112,
        "Setiap pencairan wajib melampirkan sertifikat fumigasi karantina pelabuhan muat.",
    )
    c.showPage()
    c.save()
    return buf.getvalue()


def _parse_sse_events(raw_body: str) -> list[dict]:
    events = []
    for block in raw_body.split("\n\n"):
        for line in block.splitlines():
            if line.startswith("data: "):
                events.append(json.loads(line[6:]))
    return events


def _login(client: TestClient, username: str, password: str = DEFAULT_DEMO_PASSWORD) -> dict[str, str]:
    resp = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def test_full_a7_website_end_to_end_flow(pg_db: DatabaseManager, tmp_path: Path) -> None:
    file_store = EncryptedFileStore(tmp_path)
    seed_demo_environment(pg_db, file_store, include_ocr_demo=False)
    app = create_app(db=pg_db, store=file_store, llm_client=DeterministicTestLLMClient())
    worker = IngestWorker(db=pg_db, store=file_store, worker_id="e2e-test-worker")

    with TestClient(app) as client:
        # 1. Verify SPA index.html and local JS/CSS assets are served without external CDNs
        root_resp = client.get("/")
        assert root_resp.status_code == 200
        html = root_resp.text
        assert 'lang="id"' in html
        assert "https://" not in html and "http://" not in html

        # 2. Authenticate with three distinct roles: klien-demo, reviewer-demo, evaluator-admin
        klien_hdr = _login(client, "klien-demo")
        reviewer_hdr = _login(client, "reviewer-demo")
        eval_hdr = _login(client, "evaluator-admin")

        klien_me = client.get("/api/v1/auth/me", headers=klien_hdr).json()
        eval_me = client.get("/api/v1/auth/me", headers=eval_hdr).json()
        assert klien_me["allowed_pages"] == ["dokumen", "chat"]
        assert eval_me["allowed_pages"] == ["dokumen", "chat", "evaluasi", "sizing"]

        # Klien demo cannot access evaluator/sizing APIs
        assert client.get("/api/v1/eval/presets", headers=klien_hdr).status_code == 403
        assert client.get("/api/v1/benchmarks/catalog", headers=klien_hdr).status_code == 403

        # 3. Upload batch PDF -> worker processes to ready -> stream chat -> open citation evidence & preview
        pdf_bytes = _make_custom_lc_amendment_pdf()
        up_resp = client.post(
            "/api/v1/documents/batch",
            headers=klien_hdr,
            data={"is_demo_data": "false"},
            files=[("files", ("Adendum-LC-Kakao.pdf", pdf_bytes, "application/pdf"))],
        )
        assert up_resp.status_code == 202, up_resp.text
        new_doc_id = up_resp.json()["documents"][0]["document_id"]

        while worker.process_next_job():
            pass

        detail_resp = client.get(f"/api/v1/documents/{new_doc_id}", headers=klien_hdr)
        assert detail_resp.status_code == 200
        detail = detail_resp.json()
        assert detail["status"] == "ready"
        assert detail["is_demo_data"] is False
        assert detail["page_count"] == 1

        stream_resp = client.post(
            "/api/v1/query/stream",
            headers=klien_hdr,
            json={
                "question": "Berapa jam kerja batas waktu verifikasi dokumen pengapalan kakao?",
                "document_id": new_doc_id,
                "retrieval_mode": "hybrid",
                "context_reduction": "scr_medium",
            },
        )
        assert stream_resp.status_code == 200
        sse_events = _parse_sse_events(stream_resp.text)
        final_evt = next(e for e in sse_events if e["event"] == "result")
        assert final_evt["status"] == "ok"
        assert len(final_evt["citations"]) >= 1

        first_cit = final_evt["citations"][0]
        assert first_cit["document_id"] == new_doc_id
        assert first_cit["version"] == 1
        assert first_cit["page_num"] == 1

        ev_resp = client.get(
            f"/api/v1/documents/{new_doc_id}/evidence/{first_cit['evidence_id']}",
            headers=klien_hdr,
        )
        assert ev_resp.status_code == 200
        assert "3 jam kerja" in ev_resp.json()["content"]

        preview_resp = client.get(f"/api/v1/documents/{new_doc_id}/pages/1/preview", headers=klien_hdr)
        assert preview_resp.status_code == 200
        assert preview_resp.headers["content-type"] == "image/png"

        # 4. Question without supporting evidence returns bukti_tidak_cukup
        unans_resp = client.post(
            "/api/v1/query/stream",
            headers=klien_hdr,
            json={"question": "Berapa tarif pajak ekspor stasiun luar angkasa Mars tahun 2099?"},
        )
        assert unans_resp.status_code == 200
        unans_final = next(e for e in _parse_sse_events(unans_resp.text) if e["event"] == "result")
        assert unans_final["status"] == "bukti_tidak_cukup"
        assert unans_final["citations"] == []

        # 5. Permission separation on sensitive PII (KK-Debitur-Demo.pdf):
        #    klien-demo is blocked from raw page preview (403), while reviewer-demo gets 200 PNG
        docs_list = client.get("/api/v1/documents", headers=klien_hdr).json()["documents"]
        kk_doc = next(d for d in docs_list if d["filename"] == "KK-Debitur-Demo.pdf")
        assert kk_doc["is_demo_data"] is True

        klien_kk_preview = client.get(f"/api/v1/documents/{kk_doc['document_id']}/pages/1/preview", headers=klien_hdr)
        assert klien_kk_preview.status_code == 403

        reviewer_kk_preview = client.get(f"/api/v1/documents/{kk_doc['document_id']}/pages/1/preview", headers=reviewer_hdr)
        assert reviewer_kk_preview.status_code == 200
        assert reviewer_kk_preview.headers["content-type"] == "image/png"

        # 5b. KK member evidence endpoint & NIK review update
        kk_detail = client.get(f"/api/v1/documents/{kk_doc['document_id']}", headers=klien_hdr).json()
        assert kk_detail["processed_pages_count"] >= 1
        first_member = kk_detail["kk_members"][0]
        klien_member_ev = client.get(
            f"/api/v1/documents/{kk_doc['document_id']}/evidence/{first_member['id']}",
            headers=klien_hdr,
        ).json()
        assert klien_member_ev["type"] == "kk_member"
        assert klien_member_ev["crop_png_base64"] is None  # klien-demo lacks pii:read_unmasked
        assert "*" in (klien_member_ev["field_value"] or "")

        rev_member_patch = client.patch(
            f"/api/v1/documents/{kk_doc['document_id']}/review",
            headers=reviewer_hdr,
            json={
                "target_type": "kk_member",
                "target_id": first_member["id"],
                "new_value": "3201011205900007",
                "reason": "Verifikasi NIK anggota KK dari kartu sumber",
            },
        )
        assert rev_member_patch.status_code == 200
        assert rev_member_patch.json()["nik"] == "3201011205900007"

        # 6. Evaluator cannot run ground-truth compare on non-DEMO uploaded client document,
        #    and document_id=None queries never retrieve non-DEMO client chunks (Adendum-LC-Kakao.pdf).
        non_demo_eval = client.post(
            "/api/v1/eval/compare",
            headers=eval_hdr,
            json={
                "mode": "isolated_model",
                "preset_suite": "exim-demo",
                "models": ["Qwen3-4B-Q4_K_M.gguf"],
                "auto_spawn_gpu": False,
                "samples": [
                    {
                        "question": "Uji dokumen klien non-demo",
                        "ground_truth": "3 jam kerja",
                        "document_id": new_doc_id,
                    }
                ],
            },
        )
        assert non_demo_eval.status_code == 403

        unscoped_eval = client.post(
            "/api/v1/eval/compare",
            headers=eval_hdr,
            json={
                "mode": "isolated_model",
                "preset_suite": "exim-demo",
                "models": ["Qwen3-4B-Q4_K_M.gguf"],
                "auto_spawn_gpu": False,
                "samples": [
                    {
                        "question": "Berapa jam kerja batas waktu verifikasi dokumen pengapalan kakao?",
                        "ground_truth": "3 jam kerja",
                        "document_id": None,
                    }
                ],
            },
        )
        assert unscoped_eval.status_code == 200
        unscoped_out = unscoped_eval.json()["items"][0]["outputs"]["iso__Qwen3-4B-Q4_K_M__hybrid__full"]
        # Non-demo Adendum-LC-Kakao.pdf (new_doc_id, "3 jam kerja") must NEVER be retrieved or cited when demo_only=True
        assert all(c.get("document_id") != new_doc_id for c in unscoped_out.get("citations", []))
        assert "3 jam kerja" not in (unscoped_out.get("answer") or "")


def test_concurrent_embedding_and_tokenizer_thread_safety() -> None:
    """Ensure concurrent background ingest + live chat queries never raise Rust tokenizers 'Already borrowed'."""
    from concurrent.futures import ThreadPoolExecutor

    from app.chunking import chunk_narrative_sections
    from app.embeddings import EmbeddingEngine
    from app.extractors import NarrativeSection

    engine = EmbeddingEngine.shared()
    sample_sections = [
        NarrativeSection(
            page_num=1,
            section_title="Prosedur Pemeriksaan L/C Ekspor",
            content="Pemeriksaan kelengkapan dokumen pengapalan wajib diselesaikan dalam 4 jam kerja sejak diterima. " * 6,
            bbox=[40.0, 50.0, 500.0, 200.0],
        )
    ]

    def _worker_task(i: int) -> int:
        if i % 2 == 0:
            chunks = chunk_narrative_sections(sample_sections, engine.tokenizer, engine.max_sequence_length)
            vecs = engine.embed_passages([c.embedding_text for c in chunks])
            return len(vecs)
        q_vec = engine.embed_query(f"Berapa jam batas pemeriksaan dokumen pengapalan ekspor batch {i}?")
        return len(q_vec)

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(_worker_task, range(16)))
    assert all(r > 0 for r in results)

