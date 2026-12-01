"""What the application stored for a document, read back from its database after ingest."""

from __future__ import annotations

from typing import Any

from sqlalchemy import text

from app.extractors import is_valid_indonesian_nik_format
from scripts.reading_benchmark.scoring import ACCEPTED_STATUS, ApplicationReading

HELD_STATUS = "perlu_verifikasi"


def application_reading(session: Any, document_id: str) -> ApplicationReading:
    head = session.execute(text("SELECT status FROM documents WHERE id = :i"), {"i": document_id}).one()
    fields = session.execute(
        text("SELECT field_name, field_value, status FROM extracted_fields WHERE document_id = :i AND is_active"), {"i": document_id}
    ).all()
    rows = session.execute(
        text("SELECT row_index, nik, nama_lengkap, tanggal_lahir, status FROM kk_members WHERE document_id = :i AND is_active ORDER BY row_index"),
        {"i": document_id},
    ).mappings().all()
    return ApplicationReading(head.status, {f.field_name: (f.field_value, f.status) for f in fields}, [dict(row) for row in rows])


def stored_counts(session: Any, document_id: str, reading: ApplicationReading) -> dict[str, Any]:
    """Counts only: what kind of document it was taken for, and how much was filled, accepted or held."""
    doc_type = session.execute(text("SELECT doc_type FROM documents WHERE id = :i"), {"i": document_id}).scalar_one()
    pages = session.execute(text("SELECT extraction_method, processing_ms FROM document_pages WHERE document_id = :i"), {"i": document_id}).all()
    filled = [(value, status) for value, status in reading.fields.values() if value]
    numbers = [value for name, (value, _) in reading.fields.items() if name == "nik" and value] + [row["nik"] for row in reading.rows if row.get("nik")]
    return {
        "doc_type": doc_type or "tidak_dikenali",
        "page_seconds": round(sum(page.processing_ms or 0 for page in pages) / 1000, 3),
        "counts": {
            "halaman": len(pages),
            "halaman_dipindai": sum(page.extraction_method != "digital_text" for page in pages),
            "nilai_terisi": len(filled),
            "nilai_diterima_otomatis": sum(status == ACCEPTED_STATUS for _, status in filled),
            "nilai_perlu_dicek": sum(status == HELD_STATUS for _, status in reading.fields.values()),
            "baris_kk": len(reading.rows),
            "baris_kk_perlu_dicek": sum(row.get("status") == HELD_STATUS for row in reading.rows),
            "nik_ditemukan": len(numbers),
            "nik_format_sah": sum(is_valid_indonesian_nik_format(number) for number in numbers),
        },
    }
