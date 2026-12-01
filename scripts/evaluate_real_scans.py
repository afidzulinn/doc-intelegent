"""Run a folder of real scanned PDFs or images through the ingest pipeline and report what happened.

Usage:
    .\\.venv\\Scripts\\python.exe -m scripts.evaluate_real_scans [--dir dataset/raw_google] [--output benchmarks/results/real-scans.json]

Real scans have no answer key, so this does not measure accuracy. It records whether each file
finished, how long each page took, which page types were found, how many fields and KK rows were
read, whether NIK values have a valid format, and whether doubtful files went to review.

The files run in a throwaway encrypted database. The output holds counts, statuses and timings
only: no NIK, name, OCR text, or original file name is printed or written.
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path
from typing import Any

from sqlalchemy import text

from app.config import REPO_ROOT
from app.extractors import is_valid_indonesian_nik_format
from app.ingest import IngestService
from app.ingest_worker import IngestWorker
from app.security import enable_offline_network_guard
from scripts.benchmark import benchmark_db

SUFFIX_MIME = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}


def evaluate(folder: Path) -> dict[str, Any]:
    files = sorted(p for p in folder.iterdir() if p.suffix.lower() in SUFFIX_MIME)
    results: list[dict[str, Any]] = []
    with enable_offline_network_guard(), benchmark_db() as (db, store):
        service = IngestService(db, store)
        worker = IngestWorker(db, store, worker_id="real-scans")
        for index, path in enumerate(files, 1):
            started = time.perf_counter()
            # The real file name can itself carry a person's name, so a neutral one is used
            queued = service.enqueue_upload(f"berkas-{index}{path.suffix.lower()}", path.read_bytes(), "real-scans", "loader")
            while worker.process_next_job():
                pass
            wall = round(time.perf_counter() - started, 1)
            with db.owner_session() as s:
                head = s.execute(text("SELECT doc_type, sensitivity, status FROM documents WHERE id = :i"), {"i": queued.document_id}).one()
                pages = s.execute(
                    text("SELECT page_num, page_doc_type, extraction_method, processing_ms FROM document_pages WHERE document_id = :i ORDER BY page_num"),
                    {"i": queued.document_id},
                ).all()
                fields = s.execute(
                    text("SELECT field_name, field_value, status FROM extracted_fields WHERE document_id = :i AND is_active"),
                    {"i": queued.document_id},
                ).all()
                members = s.execute(
                    text("SELECT nik, nama_lengkap, row_valid, status FROM kk_members WHERE document_id = :i AND is_active"),
                    {"i": queued.document_id},
                ).all()
            nik = next((f for f in fields if f.field_name == "nik"), None)
            results.append({
                "file": index,
                "size_kb": round(path.stat().st_size / 1024),
                "seconds": wall,
                "doc_type": head.doc_type,
                "sensitivity": head.sensitivity,
                "status": head.status,
                "pages": [
                    {"page": p.page_num, "type": p.page_doc_type, "ocr": p.extraction_method == "paddleocr_ppocrv5", "seconds": round((p.processing_ms or 0) / 1000, 1)}
                    for p in pages
                ],
                "fields_filled": sum(bool(f.field_value) for f in fields),
                "fields_auto_accepted": sum(bool(f.field_value) and f.status == "ditemukan" for f in fields),
                "fields_for_review": sum(f.status == "perlu_verifikasi" for f in fields),
                "ktp_nik_read": bool(nik and nik.field_value),
                "ktp_nik_format_valid": bool(nik and nik.field_value and is_valid_indonesian_nik_format(nik.field_value)),
                "kk_rows": len(members),
                "kk_rows_nik_format_valid": sum(is_valid_indonesian_nik_format(m.nik or "") for m in members),
                "kk_rows_consistent": sum(bool(m.row_valid) for m in members),
                "kk_rows_for_review": sum(m.status == "perlu_verifikasi" for m in members),
            })

    page_seconds = [p["seconds"] for r in results for p in r["pages"] if p["ocr"]]
    summary = {
        "files": len(results),
        "pages": sum(len(r["pages"]) for r in results),
        "files_finished": sum(r["status"] in ("ready", "needs_review") for r in results),
        "files_failed": sum(r["status"] == "failed" for r in results),
        "files_ready_without_review": sum(r["status"] == "ready" for r in results),
        "files_needs_review": sum(r["status"] == "needs_review" for r in results),
        "ktp_nik_format_valid": sum(r["ktp_nik_format_valid"] for r in results),
        "ktp_pages": sum(p["type"] == "ktp" for r in results for p in r["pages"]),
        "kk_pages": sum(p["type"] == "kk" for r in results for p in r["pages"]),
        "kk_rows": sum(r["kk_rows"] for r in results),
        "kk_rows_nik_format_valid": sum(r["kk_rows_nik_format_valid"] for r in results),
        "seconds_per_file_min": min((r["seconds"] for r in results), default=None),
        "seconds_per_file_max": max((r["seconds"] for r in results), default=None),
        "ocr_seconds_per_page_min": min(page_seconds, default=None),
        "ocr_seconds_per_page_max": max(page_seconds, default=None),
    }
    return {"suite": "real-scans", "has_answer_key": False, "summary": summary, "files": results}


def main() -> None:
    parser = argparse.ArgumentParser(description="Jalankan pindaian asli lewat pipeline ingest lokal (tanpa kunci jawaban).")
    parser.add_argument("--dir", default="dataset/raw_google")
    parser.add_argument("--output", default="benchmarks/results/real-scans.json")
    args = parser.parse_args()
    result = evaluate(REPO_ROOT / args.dir)
    out = REPO_ROOT / args.output
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result["summary"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
