"""The path one document took through the pipeline, as steps a person can follow.

Every step is built from what the database recorded for that document: how each page was read
and how long it took, what type was recognised, how many values were extracted and how many of
them wait for a person. Nothing is re-run and nothing is estimated; a duration that was not
recorded is simply left out. Only reading has its own duration; `total_ms` covers everything from
upload to the result being stored.
"""

from __future__ import annotations

from collections import Counter
from typing import Any

from sqlalchemy import text

from app.db import DatabaseManager
from app.security import Principal

OCR_METHOD = "paddleocr_ppocrv5"
PAGE_TYPE_LABELS = {"ktp": "KTP", "kk": "Kartu Keluarga", "npwp": "NPWP", "sertifikat": "sertifikat", "dokumen_umum": "tulisan biasa", "unrecognized": "belum dikenali"}
DOC_TYPE_LABELS = {"ktp": "KTP", "kk": "Kartu Keluarga", "npwp": "NPWP", "sertifikat": "Sertifikat", "dokumen_umum": "Dokumen umum", "unrecognized": "Belum dikenali"}
ACCESS_LABELS = {"general": "umum", "confidential": "rahasia", "sensitive_pii": "data pribadi"}
FILE_KIND_LABELS = {"application/pdf": "PDF", "image/png": "gambar PNG", "image/jpeg": "gambar JPEG"}


def _step(step_id: str, title: str, state: str, detail: str, ms: float | None = None) -> dict[str, Any]:
    """state: done | skipped | attention | waiting."""
    return {"id": step_id, "title": title, "state": state, "detail": detail, "duration_ms": None if ms is None else round(ms)}


def _plural(count: int, noun: str) -> str:
    return f"{count} {noun}"


def _read_steps(pages: list[Any]) -> list[dict[str, Any]]:
    digital = [p for p in pages if p.extraction_method and p.extraction_method != OCR_METHOD]
    scanned = [p for p in pages if p.extraction_method == OCR_METHOD]
    pending = [p for p in pages if not p.extraction_method]
    text_step = (
        _step("baca_teks", "Ambil teks asli", "done", f"{_plural(len(digital), 'halaman')} sudah berupa teks, langsung diambil.", sum(p.processing_ms or 0 for p in digital))
        if digital
        else _step("baca_teks", "Ambil teks asli", "skipped", "Tidak ada halaman berteks.")
    )
    if scanned:
        ocr_step = _step("baca_gambar", "Baca dari gambar (OCR)", "done", f"{_plural(len(scanned), 'halaman')} berupa gambar: diluruskan, lalu tulisannya dibaca.", sum(p.processing_ms or 0 for p in scanned))
    elif pending:
        ocr_step = _step("baca_gambar", "Baca dari gambar (OCR)", "waiting", f"{_plural(len(pending), 'halaman')} masih diproses.")
    else:
        ocr_step = _step("baca_gambar", "Baca dari gambar (OCR)", "skipped", "Tidak ada halaman berupa gambar.")
    return [text_step, ocr_step]


def _recognise_step(doc: Any, pages: list[Any]) -> dict[str, Any]:
    if doc.doc_type == "pending":
        return _step("kenali", "Kenali jenis dokumen", "waiting", "Menunggu halaman selesai dibaca.")
    types = Counter(p.page_doc_type for p in pages if p.page_doc_type)
    detail = f"Jenis: {DOC_TYPE_LABELS.get(doc.doc_type, doc.doc_type)}. Tingkat akses: {ACCESS_LABELS.get(doc.sensitivity, doc.sensitivity)}."
    if len(types) > 1:
        mix = ", ".join(f"{n} {PAGE_TYPE_LABELS.get(t, t)}" for t, n in types.most_common())
        detail += f" Berkas gabungan: {mix}."
    return _step("kenali", "Kenali jenis dokumen", "attention" if doc.doc_type == "unrecognized" else "done", detail)


def _values_step(fields: list[Any], kk_rows: int, kk_review: int) -> dict[str, Any]:
    filled = [f for f in fields if f.field_value]
    review = sum(f.status == "perlu_verifikasi" for f in fields) + kk_review
    if not filled and not kk_rows and not review:
        return _step("ambil_nilai", "Ambil nilai penting", "skipped", "Belum ada nilai yang dikenali untuk jenis dokumen ini.")
    parts = []
    if filled:
        parts.append(f"{_plural(len(filled), 'nilai')} terbaca")
    if kk_rows:
        parts.append(f"{_plural(kk_rows, 'baris anggota keluarga')}")
    detail = ", ".join(parts) + "." if parts else "Belum ada nilai yang terbaca."
    if review:
        detail += f" {review} di antaranya perlu dicek petugas."
    return _step("ambil_nilai", "Ambil nilai penting", "attention" if review else "done", detail)


def _check_step(fields: list[Any], kk_review: int, status: str) -> dict[str, Any]:
    review = sum(f.status == "perlu_verifikasi" for f in fields) + kk_review
    if status in ("queued", "processing"):
        return _step("periksa", "Periksa oleh petugas", "waiting", "Menunggu pembacaan selesai.")
    if review:
        return _step("periksa", "Periksa oleh petugas", "attention", f"{_plural(review, 'nilai')} menunggu dicek dan dibetulkan petugas sebelum bisa diekspor.")
    return _step("periksa", "Periksa oleh petugas", "done", "Semua nilai lolos pemeriksaan format dan kecocokan, tidak ada yang perlu dicek.")


def _total_ms(version: Any) -> int | None:
    """Upload to ready, including time spent waiting for a turn. None while still in progress."""
    if version is None or version.published_at is None or version.created_at is None:
        return None
    return round((version.published_at - version.created_at).total_seconds() * 1000)


def _store_step(doc: Any) -> dict[str, Any]:
    if doc.status == "ready":
        return _step("simpan", "Simpan terenkripsi", "done", "Berkas dan hasil bacanya tersimpan terenkripsi. Siap diekspor oleh akun yang berizin.")
    if doc.status == "needs_review":
        return _step("simpan", "Simpan terenkripsi", "attention", "Tersimpan terenkripsi, tetapi ditahan sampai petugas mengecek nilai yang meragukan.")
    if doc.status == "failed":
        return _step("simpan", "Simpan terenkripsi", "attention", "Pemrosesan gagal. Berkas asli tetap tersimpan terenkripsi.")
    return _step("simpan", "Simpan terenkripsi", "waiting", "Sedang diproses.")


def document_flow(db: DatabaseManager, principal: Principal, document_id: str) -> dict[str, Any] | None:
    """Steps for one document the principal may see, or None when it does not exist for them."""
    with db.principal_session(principal) as s:
        doc = s.execute(
            text("SELECT id, filename, mime_type, doc_type, sensitivity, status, active_version_id FROM documents WHERE id = :d"), {"d": document_id}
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
            {"d": document_id, "active": doc.active_version_id or ""},
        ).one_or_none()
        vid = version.id if version is not None else ""
        pages = s.execute(
            text("SELECT page_num, extraction_method, page_doc_type, processing_ms FROM document_pages WHERE version_id = :v ORDER BY page_num"), {"v": vid}
        ).all()
        fields = s.execute(text("SELECT field_value, status FROM extracted_fields WHERE document_id = :d AND is_active"), {"d": document_id}).all()
        kk = s.execute(
            text("SELECT count(*) AS n, COALESCE(sum((status = 'perlu_verifikasi')::int), 0) AS review FROM kk_members WHERE document_id = :d AND is_active"),
            {"d": document_id},
        ).one()

    size_kb = round((version.file_size_bytes if version is not None else 0) / 1024)
    received = _step(
        "terima",
        "Terima berkas",
        "done",
        f"{FILE_KIND_LABELS.get(doc.mime_type, doc.mime_type)}, {size_kb} KB, {_plural(version.page_count if version is not None else len(pages), 'halaman')}. Dienkripsi sebelum disimpan.",
    )
    steps = [received, *_read_steps(pages), _recognise_step(doc, pages), _values_step(fields, int(kk.n), int(kk.review)), _check_step(fields, int(kk.review), doc.status), _store_step(doc)]
    return {
        "document_id": doc.id,
        "filename": doc.filename,
        "status": doc.status,
        "ready_for_export": doc.status == "ready",
        "total_ms": _total_ms(version),
        "steps": steps,
    }
