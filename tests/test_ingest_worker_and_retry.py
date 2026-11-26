"""TDD tests for isolated ingest worker, per-page idempotent retry, parallel worker safety, and version replacement."""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import text

from app.db import DatabaseManager
from app.ingest import IngestService, IngestWorker
from app.security import EncryptedFileStore
from app.synthetic import (
    generate_digital_certificate_pdf,
    generate_mixed_digital_and_scan_pdf,
    generate_unrecognized_memo_pdf,
)


def test_per_page_retry_is_idempotent_and_uses_checkpoint(pg_db: DatabaseManager, tmp_path: Path) -> None:
    store = EncryptedFileStore(tmp_path / "private")
    service = IngestService(db=pg_db, store=store)
    pdf_bytes, meta = generate_mixed_digital_and_scan_pdf(seed=101)

    queued = service.enqueue_upload(
        filename="mixed_bundle.pdf",
        raw_bytes=pdf_bytes,
        tenant_id="corp-a",
        owner_id="u-hr",
    )
    assert queued.status == "queued"

    # First worker fails transiently on page 2 after checkpointing page 1
    fail_once_state = {"failed": False}

    def flaky_hook(page_num: int) -> None:
        if page_num == 2 and not fail_once_state["failed"]:
            fail_once_state["failed"] = True
            raise RuntimeError("Simulated transient OCR timeout on page 2")

    worker = IngestWorker(db=pg_db, store=store, worker_id="w-1", page_hook=flaky_hook)
    processed = worker.process_next_job()
    assert processed is True

    with pg_db.owner_session() as s:
        p1_status = s.execute(
            text("SELECT status FROM document_pages WHERE version_id = :v AND page_num = 1"),
            {"v": queued.version_id},
        ).scalar_one()
        assert p1_status == "completed"

    # Second run retries from checkpoint and succeeds with exactly one active chunk/field set
    worker_clean = IngestWorker(db=pg_db, store=store, worker_id="w-2")
    assert worker_clean.process_next_job() is True

    with pg_db.owner_session() as s:
        doc_status, active_ver = s.execute(
            text("SELECT status, active_version_id FROM documents WHERE id = :d"),
            {"d": queued.document_id},
        ).one()
        assert doc_status in ("ready", "needs_review")
        assert active_ver == queued.version_id


def test_parallel_or_duplicate_publish_produces_single_active_set_and_replaces_old_version(
    pg_db: DatabaseManager, tmp_path: Path
) -> None:
    store = EncryptedFileStore(tmp_path / "private")
    service = IngestService(db=pg_db, store=store)
    worker = IngestWorker(db=pg_db, store=store, worker_id="w-main")

    cert_v1, meta_v1 = generate_digital_certificate_pdf(seed=1, cert_no="CERT/V1/001")
    q1 = service.enqueue_upload(
        filename="cert.pdf",
        raw_bytes=cert_v1,
        tenant_id="corp-a",
        owner_id="u-hr",
    )
    worker.process_next_job()
    # Re-run publish/idempotent processing on v1 explicitly to verify no duplicate active rows
    worker.reprocess_version_idempotent(q1.version_id)

    with pg_db.owner_session() as s:
        v1_field_count = s.execute(
            text(
                "SELECT count(*) FROM extracted_fields WHERE document_id = :d AND is_active = true AND field_name = 'nomor_sertifikat'"
            ),
            {"d": q1.document_id},
        ).scalar_one()
        assert v1_field_count == 1

    # Upload replacement v2 for the same document_id
    cert_v2, meta_v2 = generate_digital_certificate_pdf(seed=2, cert_no="CERT/V2/999")
    q2 = service.enqueue_upload(
        filename="cert.pdf",
        raw_bytes=cert_v2,
        tenant_id="corp-a",
        owner_id="u-hr",
        replace_document_id=q1.document_id,
    )
    worker.process_next_job()

    with pg_db.owner_session() as s:
        active_vals = s.execute(
            text(
                "SELECT field_value FROM extracted_fields WHERE document_id = :d AND is_active = true AND field_name = 'nomor_sertifikat'"
            ),
            {"d": q1.document_id},
        ).scalars().all()
        assert active_vals == ["CERT/V2/999"]

        old_active_chunks = s.execute(
            text("SELECT count(*) FROM document_chunks WHERE version_id = :v1 AND is_active = true"),
            {"v1": q1.version_id},
        ).scalar_one()
        assert old_active_chunks == 0


def test_unknown_upload_is_indexed_as_confidential_general_document_and_blank_scan_is_quarantined(
    pg_db: DatabaseManager, tmp_path: Path
) -> None:
    import fitz

    store = EncryptedFileStore(tmp_path / "private")
    service = IngestService(db=pg_db, store=store)
    worker = IngestWorker(db=pg_db, store=store, worker_id="w-1")

    # A canteen note matches no known document type, but a client may upload anything and ask about it
    memo = service.enqueue_upload("unknown_receipt.pdf", generate_unrecognized_memo_pdf(), tenant_id="corp-a", owner_id="u-hr")
    scrap_pdf = fitz.open()
    scrap_pdf.new_page().insert_text((72, 100), "xx 12 ok", fontsize=11)
    scrap = service.enqueue_upload("scrap.pdf", scrap_pdf.tobytes(), tenant_id="corp-a", owner_id="u-hr")
    while worker.process_next_job():
        pass

    def state(document_id: str) -> tuple[str, str, str, int]:
        with pg_db.owner_session() as s:
            row = s.execute(text("SELECT status, doc_type, sensitivity FROM documents WHERE id = :d"), {"d": document_id}).one()
            chunks = s.execute(
                text("SELECT count(*) FROM document_chunks WHERE document_id = :d AND is_active = true"), {"d": document_id}
            ).scalar_one()
        return row.status, row.doc_type, row.sensitivity, int(chunks)

    status, doc_type, sensitivity, chunks = state(memo.document_id)
    assert (status, doc_type, sensitivity) == ("ready", "dokumen_umum", "confidential")
    assert chunks >= 1

    # Too little readable text to answer from: stays quarantined and unindexed
    assert state(scrap.document_id) == ("needs_review", "unrecognized", "confidential", 0)