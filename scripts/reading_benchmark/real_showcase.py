"""Real scans shown in full next to what the application read from them. Opt-in only.

This writes page pictures and the values that were read (names, identity numbers, addresses) to
disk. It is used only when the owner of the data has asked for it, and only into a folder that is
not under version control (storage/). Nothing here is printed, and benchmark result files under
benchmarks/results never receive these values.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import cv2
import fitz
import numpy as np
from sqlalchemy import text

from app.ingest import IngestService
from app.ingest_worker import IngestWorker
from scripts.benchmark import benchmark_db
from scripts.reading_benchmark.folder import READABLE
from scripts.reading_benchmark.stored import application_reading

PAGE_DPI = 110
JPEG_QUALITY = 80
TENANT = "data-asli"
ROW_FIELDS = ("nik", "nama_lengkap", "tanggal_lahir")


def _save_pages(path: Path, target_dir: Path, stem: str) -> list[str]:
    """Every page of the file as a JPEG, as scanned."""
    names = []
    if path.suffix.lower() == ".pdf":
        with fitz.open(path) as pdf:
            for number, page in enumerate(pdf, 1):
                name = f"{stem}-hal{number}.jpg"
                page.get_pixmap(dpi=PAGE_DPI, alpha=False).pil_save(str(target_dir / name), format="JPEG", quality=JPEG_QUALITY)
                names.append(name)
    else:
        image = cv2.imdecode(np.frombuffer(path.read_bytes(), dtype=np.uint8), cv2.IMREAD_COLOR)
        name = f"{stem}-hal1.jpg"
        cv2.imwrite(str(target_dir / name), image, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
        names.append(name)
    return names


def _page_texts(session: Any, store: Any, document_id: str) -> list[str]:
    """The text each page yielded, from the encrypted per-page cache the worker keeps."""
    keys = session.execute(text("SELECT encrypted_ocr_key FROM document_pages WHERE document_id = :i ORDER BY page_num"), {"i": document_id}).scalars().all()
    return [json.loads(store.read_bytes(key).decode("utf-8"))["full_text"] if key else "" for key in keys]


def _stored(session: Any, store: Any, document_id: str) -> dict[str, Any]:
    head = session.execute(text("SELECT doc_type, status FROM documents WHERE id = :i"), {"i": document_id}).one()
    pages = session.execute(text("SELECT page_num, page_doc_type, extraction_method FROM document_pages WHERE document_id = :i ORDER BY page_num"), {"i": document_id}).all()
    reading = application_reading(session, document_id)
    return {
        "doc_type": head.doc_type,
        "status": head.status,
        "page_texts": _page_texts(session, store, document_id),
        "page_types": [{"page": p.page_num, "type": p.page_doc_type, "scanned": p.extraction_method != "digital_text"} for p in pages],
        "fields": [{"name": name, "value": value, "status": status} for name, (value, status) in reading.fields.items()],
        "rows": [{"row": row["row_index"], "status": row["status"], **{key: row.get(key) for key in ROW_FIELDS}} for row in reading.rows],
    }


def build_real_showcase(folder: Path, target_dir: Path) -> Path:
    """Read every file of `folder` through the application; save pages and values under `target_dir`."""
    target_dir.mkdir(parents=True, exist_ok=True)
    files = sorted((p for p in folder.iterdir() if p.suffix.lower() in READABLE), key=lambda p: p.name.casefold())
    entries = []
    with benchmark_db() as (db, store):
        service = IngestService(db, store)
        worker = IngestWorker(db, store, worker_id="data-asli")
        for index, path in enumerate(files, 1):
            started = time.perf_counter()
            queued = service.enqueue_upload(f"berkas-{index}{path.suffix.lower()}", path.read_bytes(), TENANT, "loader")
            while worker.process_next_job():
                pass
            seconds = time.perf_counter() - started
            with db.owner_session() as session:
                stored = _stored(session, store, queued.document_id)
            entries.append({"index": index, "file_name": path.name, "seconds": round(seconds, 2), "pages": _save_pages(path, target_dir, f"berkas-{index}"), **stored})
    result = target_dir / "data-asli.json"
    result.write_text(json.dumps({"folder": folder.name, "files": entries}, ensure_ascii=False, indent=2), encoding="utf-8")
    return result
