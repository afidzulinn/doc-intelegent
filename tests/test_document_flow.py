"""The Alur page: the steps one document took, built from what the database recorded."""

from __future__ import annotations

from pathlib import Path

import fitz
from fastapi.testclient import TestClient

from app.api import create_app
from app.certificate_samples import build_sample, render_pdf
from app.db import DatabaseManager
from app.ingest import IngestService
from app.ingest_worker import IngestWorker
from app.security import EncryptedFileStore, create_access_token


def _steps(body: dict) -> dict[str, dict]:
    return {step["id"]: step for step in body["steps"]}


def test_flow_shows_the_branch_each_document_took(pg_db: DatabaseManager, tmp_path: Path) -> None:
    store = EncryptedFileStore(tmp_path / "priv")
    service = IngestService(db=pg_db, store=store)
    memo = fitz.open()
    memo.new_page().insert_text((60, 90), "Notulen rapat tim logistik. Biaya angkut disepakati USD 2.350 per kontainer.", fontsize=11)
    narrative = service.enqueue_upload("notulen.pdf", memo.tobytes(), "flow-t", "u-flow")
    polis = build_sample("polis_penjaminan", "id", "colon")
    reversed_dates = type(polis)(polis.schema_key, polis.language, polis.layout, polis.title,
                                 tuple((label, "1 Januari 2020" if label == "Periode Berakhir" else value) for label, value in polis.lines), polis.expected)
    certificate = service.enqueue_upload("polis.pdf", render_pdf(reversed_dates), "flow-t", "u-flow")
    worker = IngestWorker(db=pg_db, store=store, worker_id="flow-worker")
    while worker.process_next_job():
        pass

    client = TestClient(create_app(db=pg_db, store=store))
    headers = {"Authorization": "Bearer " + create_access_token("u-flow", "flow-t", "client", ["doc:read", "confidential:read"])}

    # Plain writing: text taken directly, no OCR, no values, nothing to check, ready for export
    body = client.get(f"/api/v1/documents/{narrative.document_id}/flow", headers=headers).json()
    steps = _steps(body)
    assert [s["id"] for s in body["steps"]] == ["terima", "baca_teks", "baca_gambar", "kenali", "ambil_nilai", "periksa", "simpan"]
    assert (steps["baca_teks"]["state"], steps["baca_gambar"]["state"]) == ("done", "skipped")
    assert steps["ambil_nilai"]["state"] == "skipped" and steps["periksa"]["state"] == "done"
    assert steps["simpan"]["state"] == "done" and body["ready_for_export"] is True
    assert "rahasia" in steps["kenali"]["detail"] and "Dienkripsi" in steps["terima"]["detail"]
    assert body["total_ms"] is not None and body["total_ms"] >= 0
    assert steps["baca_teks"]["duration_ms"] is not None and steps["simpan"]["duration_ms"] is None

    # A certificate with dates out of order: values extracted, held for a person to check
    body = client.get(f"/api/v1/documents/{certificate.document_id}/flow", headers=headers).json()
    steps = _steps(body)
    assert steps["ambil_nilai"]["state"] == "attention" and "perlu dicek" in steps["ambil_nilai"]["detail"]
    assert steps["periksa"]["state"] == "attention" and "dicek" in steps["periksa"]["detail"]
    assert steps["simpan"]["state"] == "attention" and body["ready_for_export"] is False

    # Another workspace cannot see the path, and neither can an anonymous caller
    outsider = {"Authorization": "Bearer " + create_access_token("u-x", "other-t", "client", ["doc:read", "confidential:read"])}
    assert client.get(f"/api/v1/documents/{narrative.document_id}/flow", headers=outsider).status_code == 404
    assert client.get(f"/api/v1/documents/{narrative.document_id}/flow").status_code == 401
