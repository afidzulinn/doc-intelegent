"""The Alur page: the 10-step reference flow and Read -> Learn -> Release loop trace for one document."""

from __future__ import annotations

from pathlib import Path

import fitz
from fastapi.testclient import TestClient

from app.api import create_app
from app.certificate_samples import build_sample, render_pdf
from app.config import settings
from app.db import DatabaseManager
from app.ingest import IngestService
from app.ingest_worker import IngestWorker
from app.security import EncryptedFileStore, create_access_token

EXPECTED_STEP_IDS = [
    "unggah",
    "enkripsi_antrean",
    "cek_teks_digital",
    "ocr_gpu",
    "checkpoint",
    "kenali_jenis",
    "ekstrak_nilai",
    "validasi",
    "tetapkan_status",
    "terbitkan",
]


def _steps(body: dict) -> dict[str, dict]:
    return {step["id"]: step for step in body["steps"]}


def test_flow_shows_ten_steps_and_loop_trace_per_document(pg_db: DatabaseManager, tmp_path: Path) -> None:
    store = EncryptedFileStore(tmp_path / "priv")
    service = IngestService(db=pg_db, store=store)
    memo = fitz.open()
    memo.new_page().insert_text(
        (60, 90),
        "Notulen rapat tim logistik. Biaya angkut disepakati USD 2.350 per kontainer.",
        fontsize=11,
    )
    narrative = service.enqueue_upload("notulen.pdf", memo.tobytes(), "flow-t", "u-flow")
    polis = build_sample("polis_penjaminan", "id", "colon")
    reversed_dates = type(polis)(
        polis.schema_key,
        polis.language,
        polis.layout,
        polis.title,
        tuple((label, "1 Januari 2020" if label == "Periode Berakhir" else value) for label, value in polis.lines),
        polis.expected,
    )
    certificate = service.enqueue_upload("polis.pdf", render_pdf(reversed_dates), "flow-t", "u-flow")
    worker = IngestWorker(db=pg_db, store=store, worker_id="flow-worker")
    while worker.process_next_job():
        pass

    client = TestClient(create_app(db=pg_db, store=store))
    headers = {
        "Authorization": "Bearer " + create_access_token("u-flow", "flow-t", "client", ["doc:read", "confidential:read"])
    }

    # Plain writing: digital text taken directly, OCR skipped, no structured fields, ready for export
    resp = client.get(f"/api/v1/documents/{narrative.document_id}/flow", headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    steps = _steps(body)

    assert [s["id"] for s in body["steps"]] == EXPECTED_STEP_IDS
    assert [s["step_number"] for s in body["steps"]] == list(range(1, 11))
    assert [s["phase"] for s in body["steps"][:5]] == ["pembacaan"] * 5
    assert [s["phase"] for s in body["steps"][5:]] == ["pemahaman"] * 5

    # The OCR slot follows the configured device even when a digital PDF skips it.
    assert steps["ocr_gpu"]["compute"] == settings.ocr_device
    assert all(s["compute"] == "cpu" for s in body["steps"] if s["id"] != "ocr_gpu")

    assert (steps["cek_teks_digital"]["state"], steps["ocr_gpu"]["state"]) == ("done", "skipped")
    assert steps["enkripsi_antrean"]["state"] == "done" and "Fernet" in steps["enkripsi_antrean"]["detail"]
    assert steps["checkpoint"]["state"] == "done"
    assert steps["ekstrak_nilai"]["state"] == "skipped"
    assert steps["validasi"]["state"] == "done"
    assert steps["tetapkan_status"]["state"] == "done"
    assert steps["terbitkan"]["state"] == "done" and body["ready_for_export"] is True
    assert "confidential" in steps["kenali_jenis"]["detail"]
    assert body["doc_type"] == "dokumen_umum"
    assert body["total_ms"] is not None and body["total_ms"] >= 0
    assert steps["cek_teks_digital"]["duration_ms"] is not None and steps["terbitkan"]["duration_ms"] is None

    trace = body["loop_trace"]
    assert trace["registry_status"] == "unregistered"
    assert trace["live_model_version"] is None
    assert trace["live_review_threshold"] is None
    assert trace["label_split"] in ("train", "golden_holdout")
    assert trace["flagged_values_open"] == 0
    assert trace["officer_reviews_count"] == 0
    assert trace["spot_checks_count"] == 0
    assert trace["labels_recorded"] == 0
    assert trace["shadow_comparison"] is None

    # A certificate with dates out of order: values extracted, flagged by validation, held for officer review
    cert_resp = client.get(f"/api/v1/documents/{certificate.document_id}/flow", headers=headers)
    assert cert_resp.status_code == 200
    body = cert_resp.json()
    steps = _steps(body)
    assert [s["id"] for s in body["steps"]] == EXPECTED_STEP_IDS
    assert steps["ekstrak_nilai"]["state"] == "done"
    assert steps["validasi"]["state"] == "attention" and "flagged" in steps["validasi"]["detail"]
    assert steps["tetapkan_status"]["state"] == "attention" and "Officer Review" in steps["tetapkan_status"]["detail"]
    assert steps["terbitkan"]["state"] == "attention" and body["ready_for_export"] is False
    assert body["loop_trace"]["flagged_values_open"] > 0
    assert body["loop_trace"]["auto_accepted_values"] > 0

    # Another workspace cannot see the path, and neither can an anonymous caller
    outsider = {
        "Authorization": "Bearer " + create_access_token("u-x", "other-t", "client", ["doc:read", "confidential:read"])
    }
    assert client.get(f"/api/v1/documents/{narrative.document_id}/flow", headers=outsider).status_code == 404
    assert client.get(f"/api/v1/documents/{narrative.document_id}/flow").status_code == 401
