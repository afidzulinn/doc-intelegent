"""Real local database, encryption, digital PDF, HTTP and worker. No inference service."""

from pathlib import Path

import fitz
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.api import create_app
from app.config import settings
from app.ingest import IngestService, IngestWorker
from app.security import EncryptedFileStore, create_access_token
from app.synthetic import generate_digital_certificate_pdf

FULL = ["doc:read", "doc:review", "doc:upload", "pii:read_sensitive", "pii:read_unmasked", "confidential:read"]


def auth(tenant="one", permissions=FULL):
    return {"Authorization": "Bearer " + create_access_token("tester", tenant, "officer", permissions)}


@pytest.fixture
def system(pg_db, tmp_path: Path, monkeypatch):
    monkeypatch.setattr(settings, "ocr_device", "cpu")
    monkeypatch.setattr(settings, "agentic_ocr_enabled", True)
    monkeypatch.setattr(settings, "agentic_ocr_mode", "assisted")
    store = EncryptedFileStore(tmp_path / "private")
    return IngestService(pg_db, store), IngestWorker(pg_db, store), TestClient(create_app(pg_db, store))


def digital():
    with fitz.open() as pdf:
        page = pdf.new_page()
        for i, line in enumerate((
            "This is the company invoice for payment by bank transfer",
            "Account Number: 0004500", "Amount: USD 1,250.50", "Issue Date: August 17, 2026",
            "Company Name: SyntheticCanaryOnly",
        )):
            page.insert_text((50, 50 + 30 * i), line)
        return pdf.tobytes()


def test_assisted_roundtrip_with_idempotency_and_scope(system, pg_db):
    service, worker, api = system
    q = service.enqueue_upload("test.pdf", digital(), "one", "tester")
    assert worker.process_next_job()
    path = f"/api/v1/documents/{q.document_id}/agent-runs"
    assert api.get(path).status_code == 401
    assert api.get(path, headers=auth("two")).status_code == 404
    response = api.get(path, headers=auth())
    assert response.status_code == 200 and "SyntheticCanaryOnly" not in response.text
    data = response.json()["runs"][0]
    assert data["language"] == "en" and data["pages"][0]["page_type"] == "digital"
    assert data["route"] == "human_review" and data["has_candidates"]
    private = "/api/v1/agent-runs/" + data["run_id"]
    assert api.get(private + "/candidates", headers=auth(permissions=["doc:review"])).status_code == 403
    assert api.get(private + "/candidates", headers=auth("two")).status_code == 404
    evidence = api.get(private + "/candidates", headers=auth())
    assert evidence.headers["Cache-Control"] == "no-store"
    fields = {v["field_name"]: v for v in evidence.json()["candidates"]}
    assert fields["account_number"]["normalized"] == "0004500"
    assert fields["amount"]["normalized"] == "1250.50"
    assert fields["issue_date"]["normalized"] == "2026-08-17"
    review = api.post(private + "/review", headers=auth(), json={"action": "request_copy"})
    assert review.status_code == 200
    reclassified = api.patch(f"/api/v1/documents/{q.document_id}/review", headers=auth(), json={
        "target_type": "doc_type", "target_id": q.document_id, "new_value": "dokumen_umum",
    })
    assert reclassified.status_code == 200 and reclassified.json()["status"] == "needs_review"
    worker.reprocess_version_idempotent(q.version_id)
    assert api.get(path, headers=auth()).json()["runs"][0]["disposition"] == "request_copy"
    with pg_db.owner_session() as s:
        blob, summary = s.execute(text("SELECT encrypted_candidates, summary FROM agent_runs")).one()
        assert b"SyntheticCanaryOnly" not in bytes(blob) and "SyntheticCanaryOnly" not in str(summary)
        assert s.scalar(text("SELECT count(*) FROM training_labels")) == 0
    with pg_db.app_session(user_id="tester", tenant_id="two", allow_confidential=True) as s:
        assert s.scalar(text("SELECT count(*) FROM agent_runs")) == 0
    assert api.get("/api/v1/learning/strategy-performance", headers=auth()).json()["groups"][0]["documents"] == 1
    assert not api.get("/api/v1/learning/strategy-performance", headers=auth("two")).json()["groups"]
    assert api.get("/api/v1/agent-capabilities", headers=auth()).status_code == 200
    coverage = api.get("/api/v1/learning/calibration", headers=auth()).json()
    assert coverage["reviewed"] == 0 and coverage["audited_error_rate"] is None


def test_off_equals_shadow_and_duplicate_does_not_republish(system, pg_db, monkeypatch):
    service, worker, api = system
    pdf, _ = generate_digital_certificate_pdf(seed=11)
    snapshots = []
    for mode in ("off", "shadow"):
        monkeypatch.setattr(settings, "agentic_ocr_mode", mode)
        q = service.enqueue_upload("cert.pdf", pdf, "one", "tester")
        assert worker.process_next_job()
        with pg_db.owner_session() as s:
            snapshots.append(s.execute(text("""
                SELECT d.status, f.field_name, f.field_value, f.status FROM documents d
                JOIN extracted_fields f ON f.version_id = d.active_version_id WHERE d.id = :d ORDER BY f.field_name
            """), {"d": q.document_id}).all())
            assert s.scalar(text("SELECT count(*) FROM agent_runs")) == int(mode == "shadow")
    assert snapshots[0] and snapshots[0] == snapshots[1]
    worker.reprocess_version_idempotent(q.version_id)
    with pg_db.owner_session() as s:
        state, blob = s.execute(text("SELECT summary, encrypted_candidates FROM agent_runs")).one()
        assert state["route"] != "failed" and blob is None
        assert state["mode"] == "shadow"


def test_cancel_before_claim_and_during_inspection(system, pg_db):
    service, worker, api = system
    for in_flight in (False, True):
        q = service.enqueue_upload("test.pdf", digital(), "one", "tester")
        path = f"/api/v1/jobs/{q.job_id}/cancel"
        assert api.post(path, headers=auth("two")).status_code == 404
        if in_flight:
            worker.page_hook = lambda _: api.post(path, headers=auth()).raise_for_status()
            assert worker.process_next_job()
        else:
            assert api.post(path, headers=auth()).status_code == 200
            assert not worker.process_next_job()
        with pg_db.owner_session() as s:
            assert s.scalar(text("SELECT status FROM ingest_jobs WHERE id = :id"), {"id": q.job_id}) == "cancelled"
            assert not s.scalar(text("SELECT count(*) FROM agent_runs"))
            assert not s.scalar(text("SELECT count(*) FROM document_versions WHERE published_at IS NOT NULL"))


def test_missing_model_and_cache_resume(system, pg_db, monkeypatch):
    service, worker, api = system
    monkeypatch.setattr(settings, "agentic_ocr_mode", "active")
    with fitz.open(stream=digital(), filetype="pdf") as pdf:
        pdf.new_page()
        q = service.enqueue_upload("test.pdf", pdf.tobytes(), "one", "tester")
    original = worker._run_page_bounded
    calls = []
    def flaky(raw, page, mime):
        calls.append(page)
        if page == 1:
            if len(calls) == 2:
                raise TimeoutError
            raise FileNotFoundError
        return original(raw, page, mime)
    worker._run_page_bounded = flaky
    assert worker.process_next_job() and worker.process_next_job()
    assert calls == [0, 1, 1]
    data = api.get(f"/api/v1/documents/{q.document_id}/agent-runs", headers=auth()).json()["runs"][0]
    assert data["route"] == "incomplete" and data["document_status"] == "needs_review"
    assert data["decision"]["reason"] == "model_missing"


def test_review_creates_one_scoped_outcome_for_original_prediction(system, pg_db, monkeypatch):
    from app.learning.feedback import verified_fields
    monkeypatch.setattr("app.ml_loop.deterministic_label_split", lambda _: "train")
    service, worker, api = system
    pdf, _ = generate_digital_certificate_pdf(seed=19)
    q = service.enqueue_upload("test.pdf", pdf, "one", "tester")
    baseline = worker._run_page_bounded

    def simulated_scan(*args):
        inspected = baseline(*args)
        inspected.extraction_method = "paddleocr_ppocrv5"
        return inspected

    monkeypatch.setattr(worker, "_run_page_bounded", simulated_scan)
    assert worker.process_next_job()
    with pg_db.owner_session() as session:
        target = session.scalar(text("SELECT id FROM extracted_fields WHERE field_name = 'nomor_sertifikat' AND is_active"))
    assert target
    for value in ("SYNTH-REVIEW-1", "SYNTH-REVIEW-2"):
        response = api.patch(f"/api/v1/documents/{q.document_id}/review", headers=auth(), json={
            "target_type": "field", "target_id": target, "new_value": value, "is_audit_sample": True,
        })
        assert response.status_code == 200
    groups = {q.document_id: "synthetic-source"}
    with pg_db.app_session(user_id="tester", tenant_id="one", allow_confidential=True, allow_sensitive_pii=True) as s:
        assert not verified_fields(s, {})
        row, = verified_fields(s, groups)
        assert row.audit and not row.correct and row.source_group == "synthetic-source"
    with pg_db.app_session(user_id="tester", tenant_id="two", allow_confidential=True, allow_sensitive_pii=True) as s:
        assert not verified_fields(s, groups)
    # Another rendition of this source is part of the original frozen evaluation set.
    monkeypatch.setattr("app.ml_loop.deterministic_label_split", lambda _: "golden_holdout")
    second, _ = generate_digital_certificate_pdf(seed=21)
    other = service.enqueue_upload("second.pdf", second, "one", "tester")
    assert worker.process_next_job()
    with pg_db.owner_session() as session:
        other_target = session.scalar(text("""
            SELECT id FROM extracted_fields WHERE document_id = :doc AND field_name = 'nomor_sertifikat' AND is_active
        """), {"doc": other.document_id})
    response = api.patch(f"/api/v1/documents/{other.document_id}/review", headers=auth(), json={
        "target_type": "field", "target_id": other_target, "new_value": "SYNTH-REVIEW-3",
    })
    assert response.status_code == 200
    groups[other.document_id] = "synthetic-source"
    with pg_db.app_session(user_id="tester", tenant_id="one", allow_confidential=True, allow_sensitive_pii=True) as s:
        assert not verified_fields(s, groups)
        groups[other.document_id] = "independent-source"
        assert len(verified_fields(s, groups)) == 1


def test_shadow_storage_failure_keeps_baseline_publication(system, pg_db, monkeypatch):
    from app.agentic import persistence
    service, worker, _ = system
    monkeypatch.setattr(settings, "agentic_ocr_mode", "shadow")

    def break_summary(session, *_):
        session.execute(text("SELECT 1/0"))

    monkeypatch.setattr(persistence, "persist", break_summary)
    pdf, _ = generate_digital_certificate_pdf(seed=14)
    q = service.enqueue_upload("test.pdf", pdf, "one", "tester")
    assert worker.process_next_job()
    with pg_db.owner_session() as session:
        assert session.scalar(text("SELECT active_version_id FROM documents WHERE id = :id"), {"id": q.document_id}) == q.version_id
        assert not session.scalar(text("SELECT count(*) FROM agent_runs"))
