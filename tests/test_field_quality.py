"""Accuracy on a client's own documents, measured from what reviewers change."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import text

from app.api import create_app
from app.certificate_samples import build_sample, render_pdf
from app.certificate_schemas import CERTIFICATE_SCHEMA_VERSION
from app.db import DatabaseManager
from app.field_quality import ReviewOutcome, beta_lower_bound_95, summarize, values_differ
from app.ingest import IngestService
from app.ingest_worker import IngestWorker
from app.security import EncryptedFileStore, create_access_token


def test_values_differ_ignores_case_and_spacing_only() -> None:
    assert not values_differ("PT  Maju Jaya", "pt maju jaya")
    assert values_differ("3208111303687480", "3208111303687481")
    assert values_differ(None, "baru")


def test_summary_separates_wrong_auto_accepts_from_useful_flags() -> None:
    outcomes = [
        ReviewOutcome("ktp", "nik", "ditemukan", False),
        ReviewOutcome("ktp", "nama", "ditemukan", True),  # a wrong value that would have gone through
        ReviewOutcome("ktp", "tanggal_lahir", "perlu_verifikasi", True),
        ReviewOutcome("ktp", "alamat", "perlu_verifikasi", False),
        ReviewOutcome("sertifikat:halal", "produk", "tidak_ditemukan", True),
    ]
    report = summarize(outcomes, {"ktp": 20, "sertifikat:halal": 5})
    overall = report["overall"]
    assert (overall["fields_reviewed"], overall["auto_accepted_reviewed"], overall["auto_accepted_corrected"]) == (5, 2, 1)
    assert overall["auto_accepted_accuracy"] == 0.5
    assert overall["flagged_really_wrong_rate"] == 0.5
    assert overall["missing_filled_by_reviewer"] == 1
    assert overall["review_coverage_of_auto_accepted"] == round(2 / 25, 4)
    assert report["by_field"][0]["field_name"] == "nama"  # the field with a wrong auto-accept comes first
    assert summarize([], {})["overall"]["auto_accepted_accuracy"] is None
    assert summarize([], {})["overall"]["auto_accepted_accuracy_lower_95"] is None
    # Exact Beta(3, 1) 5th percentile = 0.05^(1/3) = 0.3684; Beta(101, 1) = 0.05^(1/101) = 0.9708
    assert beta_lower_bound_95(2, 0) == 0.3684
    assert beta_lower_bound_95(100, 0) == 0.9708
    assert beta_lower_bound_95(0, 0) is None


def test_reviewer_corrections_become_accuracy_numbers_per_certificate_type(pg_db: DatabaseManager, tmp_path: Path) -> None:
    store = EncryptedFileStore(tmp_path / "priv")
    queued = IngestService(db=pg_db, store=store).enqueue_upload(
        "halal.pdf", render_pdf(build_sample("halal", "id", "colon")), "quality-t", "u-owner"
    )
    worker = IngestWorker(db=pg_db, store=store, worker_id="quality-worker")
    while worker.process_next_job():
        pass
    with pg_db.owner_session() as s:
        fields = {
            r.field_name: r.id
            for r in s.execute(text("SELECT id, field_name FROM extracted_fields WHERE document_id = :d AND is_active"), {"d": queued.document_id})
        }

    client = TestClient(create_app(db=pg_db, store=store))
    reviewer = {"Authorization": "Bearer " + create_access_token("u-rev", "quality-t", "reviewer", ["doc:read", "doc:review"])}
    url = f"/api/v1/documents/{queued.document_id}/review"
    # Confirm one auto-accepted value unchanged (marked as random audit sample), correct another
    assert client.patch(url, json={"target_type": "field", "target_id": fields["nomor_sertifikat"], "new_value": "ID00110012345670123", "reason": "Cocok", "is_audit_sample": True}, headers=reviewer).status_code == 200
    assert client.patch(url, json={"target_type": "field", "target_id": fields["nama_pemegang"], "new_value": "CV Sari Rasa Nusantara Abadi", "reason": "Nama lengkap"}, headers=reviewer).status_code == 200
    # A second review of the same field does not count again: the first one judged the system
    assert client.patch(url, json={"target_type": "field", "target_id": fields["nama_pemegang"], "new_value": "CV Sari Rasa", "reason": "Ralat"}, headers=reviewer).status_code == 200

    reader = {"Authorization": "Bearer " + create_access_token("u-read", "quality-t", "client", ["doc:read"])}
    report = client.get("/api/v1/quality/fields", headers=reader).json()
    halal = next(row for row in report["by_document_type"] if row["document_type"] == "sertifikat:halal")
    assert (halal["fields_reviewed"], halal["auto_accepted_reviewed"], halal["auto_accepted_corrected"]) == (2, 2, 1)
    assert halal["auto_accepted_accuracy"] == 0.5
    assert halal["auto_accepted_accuracy_lower_95"] == 0.1354
    assert halal["audit_sample_reviewed"] == 1
    assert halal["audit_sample_accuracy"] == 1.0
    assert halal["auto_accepted_total"] >= 5

    # Version slice records schema_version and ocr_engine
    ver_row = next(row for row in report["by_version"] if row["document_type"] == "sertifikat:halal")
    assert ver_row["schema_version"] == CERTIFICATE_SCHEMA_VERSION
    assert ver_row["ocr_engine"] == "pdf_text_layer"

    # Filtering by audit_only=true returns only the randomized audit sample
    audit_rep = client.get("/api/v1/quality/fields?audit_only=true", headers=reader).json()
    assert audit_rep["overall"]["fields_reviewed"] == 1
    assert audit_rep["overall"]["auto_accepted_accuracy"] == 1.0

    # Another workspace sees none of it
    outsider = {"Authorization": "Bearer " + create_access_token("u-out", "other-t", "client", ["doc:read"])}
    assert client.get("/api/v1/quality/fields", headers=outsider).json()["overall"]["fields_reviewed"] == 0
    assert client.get("/api/v1/quality/fields").status_code == 401


def test_benchmark_page_reads_only_overall_metrics_of_the_newest_run(pg_db: DatabaseManager, tmp_path: Path, monkeypatch) -> None:
    import json

    from app.config import settings

    def run(name: str, score: float) -> None:
        folder = tmp_path / name
        folder.mkdir()
        metric = {"name": "field_exact_match", "score": score, "breakdown": "all"}
        (folder / "metrics.json").write_text(json.dumps({
            "F: L4 fields": [metric, {**metric, "breakdown": "scenario=blur"}],
            "F: Breakdowns": [metric],
            "targets": [{"metric": "field_exact_match", "status": "FAIL"}],
        }), encoding="utf-8")
        (folder / "config.yaml").write_text(json.dumps({"split": "test"}), encoding="utf-8")
        (folder / "dataset_manifest.json").write_text(json.dumps({"dataset_version": "v1", "documents": [{"id": "x"}]}), encoding="utf-8")

    monkeypatch.setattr(settings, "evaluation_reports_dir", tmp_path)
    client = TestClient(create_app(db=pg_db, store=EncryptedFileStore(tmp_path / "store")))
    reader = {"Authorization": "Bearer " + create_access_token("u-read", "eval-t", "client", ["doc:read"])}

    assert client.get("/api/v1/quality/evaluation").status_code == 401
    assert client.get("/api/v1/quality/evaluation", headers=reader).json() == {"run": None}

    run("run_20261220T000000Z", 0.5)
    run("run_20261221T000000Z", 0.8)
    body = client.get("/api/v1/quality/evaluation", headers=reader).json()
    assert body["run"] == "run_20261221T000000Z"
    assert body["groups"] == {"F: L4 fields": [{"name": "field_exact_match", "score": 0.8, "breakdown": "all"}]}
    assert body["dataset"] == {"dataset_version": "v1"}
    assert body["targets"][0]["status"] == "FAIL"
