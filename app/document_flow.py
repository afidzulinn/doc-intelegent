"""The 10-step path one document took through the pipeline plus its position in the Read -> Learn -> Release loop.

Matches the 10-stage reference architecture (Slide 5 & Slide 6):
  Reading (1-5):
    1. Upload (CPU)
    2. Enkripsi dan antrean (CPU)
    3. Periksa teks PDF (CPU)
    4. Conditional local OCR (legacy ocr_gpu key, not device telemetry)
    5. Checkpoint (CPU)
  Understanding and checking (6-10):
    6. Kenali jenis (CPU)
    7. Ekstraksi nilai (CPU)
    8. Validasi aturan (CPU)
    9. Tetapkan status (CPU)
   10. Publikasi versi (CPU)

Every step is built strictly from recorded database facts for that document. Nothing is re-run and
nothing is fabricated; unrecorded durations stay None.
"""

from __future__ import annotations

from collections import Counter
from typing import Any

from sqlalchemy import text

from app.config import settings
from app.db import DatabaseManager
from app.ml_loop import deterministic_label_split
from app.ocr import reader_configuration
from app.ocr_engines import active_engine
from app.security import Principal

OCR_METHOD = "paddleocr_ppocrv5"
PAGE_TYPE_LABELS = {
    "ktp": "KTP",
    "kk": "Family Card (KK)",
    "npwp": "NPWP",
    "akta_lahir": "birth certificate",
    "invoice_kesehatan": "health invoice",
    "sertifikat": "certificate",
    "dokumen_umum": "general document",
    "unrecognized": "unrecognized",
    "dilewati": "skipped (not selected)",
}
DOC_TYPE_LABELS = {
    "ktp": "KTP (National ID)",
    "kk": "Family Card (KK)",
    "npwp": "Tax ID (NPWP)",
    "akta_lahir": "Birth certificate",
    "invoice_kesehatan": "Health invoice or receipt",
    "sertifikat": "Certificate",
    "dokumen_umum": "General document",
    "unrecognized": "Unrecognized",
    "campuran": "Mixed file",
}
ACCESS_LABELS = {"general": "general", "confidential": "confidential", "sensitive_pii": "personal data (PII)"}
FILE_KIND_LABELS = {
    "application/pdf": "PDF",
    "image/png": "PNG image",
    "image/jpeg": "JPEG image",
    "image/webp": "WebP image",
    "image/tiff": "TIFF image",
}


def _step(
    step_id: str,
    step_number: int,
    phase: str,
    compute: str,
    title: str,
    subtitle: str,
    state: str,
    detail: str,
    ms: float | None = None,
) -> dict[str, Any]:
    """state: done | skipped | attention | waiting | idle."""
    return {
        "id": step_id,
        "step_number": step_number,
        "phase": phase,
        "compute": compute,
        "title": title,
        "subtitle": subtitle,
        "state": state,
        "detail": detail,
        "duration_ms": None if ms is None else round(ms),
    }


def _plural(count: int, singular: str, plural: str | None = None) -> str:
    word = singular if count == 1 else (plural or f"{singular}s")
    return f"{count} {word}"


def _active_ocr_summary(worker_id: str | None = None) -> tuple[str, str]:
    eng = active_engine()
    device, precision = reader_configuration(worker_id)
    return f"{eng.label} ({precision.upper()}, {device.upper()})", device


def _upload_step(doc: Any, version: Any, pages: list[Any]) -> dict[str, Any]:
    size_kb = round((version.file_size_bytes if version is not None else 0) / 1024)
    page_count = int(version.page_count) if version is not None and version.page_count else len(pages)
    kind_label = FILE_KIND_LABELS.get(doc.mime_type, doc.mime_type)
    return _step(
        "unggah",
        1,
        "pembacaan",
        "cpu",
        "Unggah",
        "PDF, PNG, JPEG, WebP, TIFF, DOCX, XLSX",
        "done",
        f"{kind_label}, {size_kb} KB, {_plural(max(page_count, 1), 'page')}.",
    )


def _encrypt_queue_step(doc: Any, job: Any) -> dict[str, Any]:
    if job is None:
        return _step(
            "enkripsi_antrean",
            2,
            "pembacaan",
            "cpu",
            "Enkripsi dan antrean",
            "Fernet, PostgreSQL SKIP LOCKED",
            "done",
            "Encrypted with Fernet before saving to local storage.",
        )
    attempts = int(job.attempts or 0)
    worker_note = f" by {job.worker_id}" if job.worker_id else ""
    if job.status == "queued":
        return _step(
            "enkripsi_antrean",
            2,
            "pembacaan",
            "cpu",
            "Enkripsi dan antrean",
            "Fernet, PostgreSQL SKIP LOCKED",
            "waiting",
            "Encrypted with Fernet and waiting for a worker in the PostgreSQL queue.",
        )
    if job.status == "processing":
        return _step(
            "enkripsi_antrean",
            2,
            "pembacaan",
            "cpu",
            "Enkripsi dan antrean",
            "Fernet, PostgreSQL SKIP LOCKED",
            "done",
            f"Encrypted with Fernet and actively running{worker_note} (attempt {max(attempts, 1)}).",
        )
    if job.status == "failed":
        return _step(
            "enkripsi_antrean",
            2,
            "pembacaan",
            "cpu",
            "Enkripsi dan antrean",
            "Fernet, PostgreSQL SKIP LOCKED",
            "attention",
            f"Encrypted with Fernet, but queue processing stopped after {_plural(max(attempts, 1), 'attempt')}.",
        )
    return _step(
        "enkripsi_antrean",
        2,
        "pembacaan",
        "cpu",
        "Enkripsi dan antrean",
        "Fernet, PostgreSQL SKIP LOCKED",
        "done",
        f"Encrypted with Fernet and completed from the queue{worker_note}.",
    )


def _digital_text_step(pages: list[Any], doc_status: str) -> dict[str, Any]:
    digital = [p for p in pages if p.extraction_method == "digital_text"]
    pending = [p for p in pages if not p.extraction_method]
    if digital:
        ms = sum(float(p.processing_ms or 0) for p in digital)
        return _step(
            "cek_teks_digital",
            3,
            "pembacaan",
            "cpu",
            "Periksa teks PDF",
            "PyMuPDF text layer",
            "done",
            f"{_plural(len(digital), 'page')} contained native digital text and skipped OCR.",
            ms,
        )
    if pending and doc_status in ("queued", "processing"):
        return _step(
            "cek_teks_digital",
            3,
            "pembacaan",
            "cpu",
            "Periksa teks PDF",
            "PyMuPDF text layer",
            "waiting",
            f"Inspecting digital text layer across {_plural(len(pending), 'page')}.",
        )
    return _step(
        "cek_teks_digital",
        3,
        "pembacaan",
        "cpu",
        "Periksa teks PDF",
        "PyMuPDF text layer",
        "skipped",
        "Tidak ada lapisan teks yang dapat langsung dipakai.",
    )


def _ocr_gpu_step(pages: list[Any], doc_status: str, device: str) -> dict[str, Any]:
    # Keep the historical step identifier for saved clients. Compute describes
    # the configured local reader, not a measurement of device use on the page.
    scanned = [p for p in pages if p.extraction_method == OCR_METHOD]
    pending = [p for p in pages if not p.extraction_method]
    if any(p.status == "failed" for p in pages):
        return _step("ocr_gpu", 4, "pembacaan", device, "OCR lokal", "Halaman pindai",
                     "attention", "Ada halaman yang gagal dibaca. Periksa model dan status pekerjaan.")
    if scanned and pending and doc_status in ("queued", "processing"):
        ms = sum(float(p.processing_ms or 0) for p in scanned)
        return _step(
            "ocr_gpu",
            4,
            "pembacaan",
            device,
            "OCR lokal",
            "Gambar yang memerlukan pengenalan teks",
            "waiting",
            f"{len(scanned)} halaman dibaca dan {len(pending)} belum selesai.",
            ms,
        )
    if scanned:
        ms = sum(float(p.processing_ms or 0) for p in scanned)
        return _step(
            "ocr_gpu",
            4,
            "pembacaan",
            device,
            "OCR lokal",
            "Gambar yang memerlukan pengenalan teks",
            "done",
            f"{len(scanned)} halaman dibaca dengan OCR lokal.",
            ms,
        )
    if pending and doc_status in ("queued", "processing"):
        return _step(
            "ocr_gpu",
            4,
            "pembacaan",
            device,
            "OCR lokal",
            "Gambar yang memerlukan pengenalan teks",
            "waiting",
            f"{len(pending)} halaman belum selesai diperiksa.",
        )
    return _step(
        "ocr_gpu",
        4,
        "pembacaan",
        device,
        "OCR lokal",
        "Gambar yang memerlukan pengenalan teks",
        "skipped",
        "Tidak ada pembacaan OCR yang tercatat.",
    )


def _checkpoint_step(pages: list[Any], total_pages: int, doc_status: str) -> dict[str, Any]:
    saved = sum(1 for p in pages if p.status in ("completed", "done") or bool(p.encrypted_ocr_key))
    expected = max(total_pages, len(pages), 1)
    if saved >= expected:
        return _step(
            "checkpoint",
            5,
            "pembacaan",
            "cpu",
            "Simpan hasil halaman",
            "Encrypted text & boxes per page",
            "done",
            f"{saved} of {expected} pages saved encrypted; interrupted jobs resume without re-reading.",
        )
    if doc_status in ("queued", "processing"):
        return _step(
            "checkpoint",
            5,
            "pembacaan",
            "cpu",
            "Simpan hasil halaman",
            "Encrypted text & boxes per page",
            "waiting",
            f"{saved} of {expected} pages written to encrypted checkpoints.",
        )
    if doc_status in ("failed", "cancelled") or any(p.status == "failed" for p in pages):
        return _step(
            "checkpoint",
            5,
            "pembacaan",
            "cpu",
            "Simpan hasil halaman",
            "Encrypted text & boxes per page",
            "attention",
            f"Stopped at {saved} of {expected} pages; completed checkpoints remain safely stored.",
        )
    return _step(
        "checkpoint",
        5,
        "pembacaan",
        "cpu",
        "Simpan hasil halaman",
        "Encrypted text & boxes per page",
        "done",
        f"{_plural(saved, 'page')} checkpointed encrypted.",
    )


def _recognise_step(doc: Any, pages: list[Any]) -> dict[str, Any]:
    if doc.doc_type == "pending" or doc.status in ("queued", "processing"):
        return _step(
            "kenali_jenis",
            6,
            "pemahaman",
            "cpu",
            "Kenali jenis",
            "KTP, KK, NPWP, 14 certificates",
            "waiting",
            "Waiting for all pages to finish reading.",
        )
    types = Counter(p.page_doc_type for p in pages if p.page_doc_type)
    detail = f"Type: {DOC_TYPE_LABELS.get(doc.doc_type, doc.doc_type)}. Access level: {ACCESS_LABELS.get(doc.sensitivity, doc.sensitivity)}."
    if len(types) > 1:
        mix = ", ".join(f"{n} {PAGE_TYPE_LABELS.get(t, t)}" for t, n in types.most_common())
        detail += f" Mixed bundle: {mix}."
    return _step(
        "kenali_jenis",
        6,
        "pemahaman",
        "cpu",
        "Kenali jenis",
        "KTP, KK, NPWP, 14 certificates",
        "attention" if doc.doc_type == "unrecognized" else "done",
        detail,
    )


def _extract_values_step(fields: list[Any], kk_rows: int, doc_status: str) -> dict[str, Any]:
    if doc_status in ("queued", "processing"):
        return _step(
            "ekstrak_nilai",
            7,
            "pemahaman",
            "cpu",
            "Ekstraksi nilai",
            "Schemas, KK grid, officer lessons",
            "waiting",
            "Waiting for document classification.",
        )
    filled = [f for f in fields if f.field_value]
    taught = sum(1 for f in fields if getattr(f, "ocr_engine", None) == "petugas")
    if any(f.ocr_engine == "conflict" and f.status == "perlu_verifikasi" for f in fields):
        return _step("ekstrak_nilai", 7, "pemahaman", "cpu", "Ekstraksi nilai", "Schemas, KK grid, officer lessons",
                     "attention", "Different readings need a source check.")
    if not filled and not kk_rows:
        return _step(
            "ekstrak_nilai",
            7,
            "pemahaman",
            "cpu",
            "Ekstraksi nilai",
            "Schemas, KK grid, officer lessons",
            "skipped",
            "No matching fields. Review the text and mark any missing values on the source.",
        )
    parts = []
    if filled:
        parts.append(f"{_plural(len(filled), 'value')} extracted")
    if kk_rows:
        parts.append(f"{_plural(kk_rows, 'KK member row')}")
    if taught:
        parts.append(f"{_plural(taught, 'officer-taught region')}")
    return _step(
        "ekstrak_nilai",
        7,
        "pemahaman",
        "cpu",
        "Ekstraksi nilai",
        "Schemas, KK grid, officer lessons",
        "done",
        ", ".join(parts) + ".",
    )


def _validate_step(fields: list[Any], kk_rows: int, kk_review: int, doc_status: str) -> dict[str, Any]:
    if doc_status in ("queued", "processing"):
        return _step(
            "validasi",
            8,
            "pemahaman",
            "cpu",
            "Validasi aturan",
            "Format, NIK vs birth date, double read",
            "waiting",
            "Waiting for extracted values.",
        )
    auto_ok = sum(1 for f in fields if f.status == "ditemukan") + max(0, kk_rows - kk_review)
    flagged = sum(1 for f in fields if f.status == "perlu_verifikasi") + kk_review
    missing = sum(1 for f in fields if f.status == "tidak_ditemukan")
    if auto_ok == 0 and flagged == 0 and missing == 0:
        return _step(
            "validasi",
            8,
            "pemahaman",
            "cpu",
            "Validasi aturan",
            "Format, NIK vs birth date, double read",
            "done",
            "No structured fields required rule validation; extracted text is ready.",
        )
    if flagged or missing:
        issues = []
        if flagged:
            issues.append(f"{_plural(flagged, 'value')} flagged for review")
        if missing:
            issues.append(f"{_plural(missing, 'required field')} missing")
        return _step(
            "validasi",
            8,
            "pemahaman",
            "cpu",
            "Validasi aturan",
            "Format, NIK vs birth date, double read",
            "attention",
            f"{_plural(auto_ok, 'value')} passed rules; " + ", ".join(issues) + ".",
        )
    return _step(
        "validasi",
        8,
        "pemahaman",
        "cpu",
        "Validasi aturan",
        "Format, NIK vs birth date, double read",
        "done",
        f"All {_plural(auto_ok, 'value')} passed format, date order, and NIK cross-checks.",
    )


def _set_status_step(fields: list[Any], kk_review: int, status: str) -> dict[str, Any]:
    flagged = sum(1 for f in fields if f.status == "perlu_verifikasi") + kk_review
    if status in ("queued", "processing"):
        return _step(
            "tetapkan_status",
            9,
            "pemahaman",
            "cpu",
            "Tetapkan status",
            "Ready or Officer Review",
            "waiting",
            "Waiting for rule validation to finish.",
        )
    if status == "needs_review" or flagged > 0:
        detail = (
            f"Routed to the Officer Review desk because {_plural(flagged, 'value')} need verification."
            if flagged
            else "Routed to the Officer Review desk because required document items need verification."
        )
        return _step(
            "tetapkan_status",
            9,
            "pemahaman",
            "cpu",
            "Tetapkan status",
            "Ready or Officer Review",
            "attention",
            detail,
        )
    if status == "failed":
        return _step(
            "tetapkan_status",
            9,
            "pemahaman",
            "cpu",
            "Tetapkan status",
            "Ready or Officer Review",
            "attention",
            "Marked as failed; inspect the error message or upload the file again.",
        )
    return _step(
        "tetapkan_status",
        9,
        "pemahaman",
        "cpu",
        "Tetapkan status",
        "Ready or Officer Review",
        "done",
        "Marked Ready for use; no values are held for review.",
    )


def _publish_step(doc: Any) -> dict[str, Any]:
    if doc.status == "ready":
        return _step(
            "terbitkan",
            10,
            "pemahaman",
            "cpu",
            "Publikasi versi",
            "Atomic transaction + box evidence",
            "done",
            "Ready to export as JSON, CSV or XLSX with source locations.",
        )
    if doc.status == "needs_review":
        return _step(
            "terbitkan",
            10,
            "pemahaman",
            "cpu",
            "Publikasi versi",
            "Atomic transaction + box evidence",
            "attention",
            "Versi tersedia untuk pemeriksaan. Ekspor dari jejak menunggu status siap.",
        )
    if doc.status == "failed":
        return _step(
            "terbitkan",
            10,
            "pemahaman",
            "cpu",
            "Publikasi versi",
            "Atomic transaction + box evidence",
            "attention",
            "Processing failed before publishing. The original file remains safely encrypted.",
        )
    return _step(
        "terbitkan",
        10,
        "pemahaman",
        "cpu",
        "Publikasi versi",
        "Atomic transaction + box evidence",
        "waiting",
        "Waiting for all stages to complete before publishing in one atomic transaction.",
    )


def _total_ms(version: Any) -> int | None:
    """Upload to ready, including time spent waiting for a turn. None while still in progress."""
    if version is None or version.published_at is None or version.created_at is None:
        return None
    return round((version.published_at - version.created_at).total_seconds() * 1000)


def document_flow(db: DatabaseManager, principal: Principal, document_id: str) -> dict[str, Any] | None:
    """10-step journey and Read -> Learn -> Release loop trace for one document the principal may see."""
    with db.principal_session(principal) as s:
        doc = s.execute(
            text("SELECT id, filename, mime_type, doc_type, sensitivity, status, active_version_id FROM documents WHERE id = :d"),
            {"d": document_id},
        ).one_or_none()
        if doc is None:
            return None
        version = s.execute(
            text(
                """
                SELECT id, file_size_bytes, page_count, published_at, created_at FROM document_versions
                WHERE document_id = :d ORDER BY (id = :active) DESC, version_num DESC LIMIT 1
                """
            ),
            {"d": document_id, "active": "" if doc.status in ("queued", "processing") else doc.active_version_id or ""},
        ).one_or_none()
        vid = version.id if version is not None else ""
        pages = s.execute(
            text(
                """
                SELECT page_num, extraction_method, page_doc_type, processing_ms, status, encrypted_ocr_key
                FROM document_pages
                WHERE version_id = :v
                ORDER BY page_num
                """
            ),
            {"v": vid},
        ).all()
        fields = s.execute(
            text("SELECT field_value, status, ocr_engine, reviewed_by FROM extracted_fields WHERE version_id = :v AND is_active"),
            {"v": vid},
        ).all()
        kk = s.execute(
            text(
                """
                SELECT count(*) AS n, COALESCE(sum((status = 'perlu_verifikasi')::int), 0) AS review,
                       count(*) FILTER (WHERE status = 'ditemukan' AND reviewed_by IS NULL) AS automatic
                FROM kk_members
                WHERE version_id = :v AND is_active
                """
            ),
            {"v": vid},
        ).one()
        job = s.execute(
            text(
                """
                SELECT status, attempts, worker_id
                FROM ingest_jobs
                WHERE document_id = :d AND version_id = :v
                ORDER BY created_at DESC
                LIMIT 1
                """
            ),
            {"d": document_id, "v": vid},
        ).one_or_none()
        rev_counts = s.execute(
            text(
                """
                SELECT
                  COALESCE(sum((NOT is_audit_sample)::int), 0) AS officer_reviews,
                  COALESCE(sum((is_audit_sample)::int), 0) AS spot_checks
                FROM review_history
                WHERE document_id = :d AND version_id = :vid AND target_type IN ('field','kk_member')
                """
            ),
            {"d": document_id, "vid": vid},
        ).one()
        labels_row = s.execute(
            text("SELECT count(*) AS n FROM training_labels WHERE document_id = :d AND version_id = :vid"),
            {"d": document_id, "vid": vid},
        ).one()
        shadow_row = s.execute(
            text(
                """
                SELECT sc.agreement_rate, sc.live_flagged_count, sc.shadow_flagged_count,
                       sc.live_status, sc.shadow_status, mv.version_tag AS shadow_version_tag
                FROM shadow_comparisons sc
                JOIN model_versions mv ON mv.id = sc.shadow_version_id
                WHERE sc.document_id = :d AND sc.created_at >= :published
                ORDER BY sc.created_at DESC
                LIMIT 1
                """
            ),
            {"d": document_id, "published": version.published_at if version else None},
        ).one_or_none()
        live_model = s.execute(
            text(
                """
                SELECT version_tag, ocr_engine, precision, review_threshold
                FROM model_versions
                WHERE status = 'live'
                ORDER BY deployed_at DESC NULLS LAST, created_at DESC
                LIMIT 1
                """
            )
        ).one_or_none()

    total_pages = int(version.page_count) if version is not None and version.page_count else len(pages)
    kk_rows = int(kk.n)
    kk_review = int(kk.review)
    ocr_label, ocr_dev = _active_ocr_summary(job.worker_id if job else None)
    steps = [
        _upload_step(doc, version, pages),
        _encrypt_queue_step(doc, job),
        _digital_text_step(pages, doc.status),
        _ocr_gpu_step(pages, doc.status, ocr_dev),
        _checkpoint_step(pages, total_pages, doc.status),
        _recognise_step(doc, pages),
        _extract_values_step(fields, kk_rows, doc.status),
        _validate_step(fields, kk_rows, kk_review, doc.status),
        _set_status_step(fields, kk_review, doc.status),
        _publish_step(doc),
    ]

    flagged_open = sum(1 for f in fields if f.status == "perlu_verifikasi") + kk_review
    if doc.status == "cancelled":
        for step in steps[1:]:
            if step["id"] in ("enkripsi_antrean", "tetapkan_status", "terbitkan") or step["state"] == "waiting":
                step.update(state="attention", detail="Pekerjaan dibatalkan sebelum publikasi.")
    auto_accepted = sum(1 for f in fields if f.status == "ditemukan" and not f.reviewed_by) + int(kk.automatic)

    loop_trace: dict[str, Any] = {
        "registry_status": "live" if live_model is not None else "unregistered",
        "live_model_version": str(live_model.version_tag) if live_model is not None else None,
        "live_review_threshold": float(live_model.review_threshold) if live_model is not None else None,
        "ocr_summary": ocr_label,
        "ocr_device": ocr_dev,
        "auto_accepted_values": auto_accepted,
        "flagged_values_open": flagged_open,
        "officer_reviews_count": int(rev_counts.officer_reviews or 0),
        "spot_checks_count": int(rev_counts.spot_checks or 0),
        "labels_recorded": int(labels_row.n or 0),
        "label_split": deterministic_label_split(doc.id),
        "shadow_comparison": (
            {
                "shadow_version_tag": str(shadow_row.shadow_version_tag),
                "agreement_rate": round(float(shadow_row.agreement_rate), 4),
                "live_flagged_count": int(shadow_row.live_flagged_count),
                "shadow_flagged_count": int(shadow_row.shadow_flagged_count),
                "live_status": str(shadow_row.live_status),
                "shadow_status": str(shadow_row.shadow_status),
            }
            if shadow_row is not None
            else None
        ),
    }

    return {
        "document_id": doc.id,
        "version_id": vid,
        "filename": doc.filename,
        "doc_type": doc.doc_type,
        "status": doc.status,
        "ready_for_export": doc.status == "ready",
        "total_ms": _total_ms(version),
        "steps": steps,
        "loop_trace": loop_trace,
    }
