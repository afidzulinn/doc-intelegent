"""The three ways a document is read in this benchmark. Each returns one row per document.

- `read_with_ocr`: the OCR engine chosen in the settings turns every page into text (processor).
- `read_with_vision_model`: PaddleOCR-VL-1.5 turns every page, as scanned, into text (graphics card).
- `read_with_application`: the full ingest path, from upload to stored and checked values.

Model loading is done on a document outside the pool before the clock starts. For a private
document (a real scan) a row carries counts only; the values stay inside this process.
"""

from __future__ import annotations

import os
import time
from collections import Counter
from collections.abc import Callable
from typing import Any

import cv2
import fitz
import numpy as np

from app.ingest import IngestService
from app.ingest_worker import IngestWorker
from app.ocr import OCR_RENDER_DPI, gpu_fallback_pages, inspect_pdf_page_or_ocr, loaded_ocr_backend, loaded_ocr_device, prepare_ocr_for_page
from app.ocr_engines import active_engine
from scripts.benchmark import benchmark_db
from scripts.reading_benchmark.agreement import word_marks, words
from scripts.reading_benchmark.layout import Region, load_layout_model, page_regions
from scripts.reading_benchmark.samples import LabelledDocument, warmup_document
from scripts.reading_benchmark.scoring import ValueResult, score_application, score_text
from scripts.reading_benchmark.stored import application_reading, stored_counts
from scripts.resource_usage.llama import running_model
from scripts.resource_usage.vision import (
    REPEATED_LINES_SHARE, VISION_ARGS, VISION_CONTEXT_TOKENS, VISION_PAGE_MAX_TOKENS, VISION_READERS, read_image, repeated_share,
)

MIME_BY_SUFFIX = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}
TENANT = "uji-baca"
SECRET_VARIABLE = "READING_BENCHMARK_SECRET"  # set by the caller when readers are to be compared with each other
Progress = Callable[[int, dict[str, Any]], None]


def _row(document: LabelledDocument, seconds: float, results: list[ValueResult], counts: dict[str, int], text: str | None = None, **extra: Any) -> dict[str, Any]:
    row = {
        "name": document.name,
        "kind": document.kind,
        "seconds": round(seconds, 3),
        "outcomes": dict(Counter(result.outcome for result in results)),
        "counts": counts,
        **extra,
    }
    if not document.private:
        row["values"] = [result.as_dict() for result in results]
    secret = os.environ.get(SECRET_VARIABLE)
    if text is not None and secret:
        row["marks"] = word_marks(text, bytes.fromhex(secret))
    return row


def _collect(documents: list[LabelledDocument], read_one: Callable[[LabelledDocument], dict[str, Any]], progress: Progress | None) -> list[dict[str, Any]]:
    rows = []
    for index, document in enumerate(documents, 1):
        rows.append(read_one(document))
        if progress:
            progress(index, rows[-1])
    return rows


def _page_count(document: LabelledDocument) -> int:
    if document.suffix != ".pdf":
        return 1
    with fitz.open(stream=document.payload, filetype="pdf") as pdf:
        return pdf.page_count


def _ocr_device() -> str:
    return (loaded_ocr_device() or "cpu").upper()


def read_with_ocr(documents: list[LabelledDocument], progress: Progress | None = None) -> dict[str, Any]:
    spare = warmup_document()
    started = time.perf_counter()
    prepare_ocr_for_page(spare.payload, 0, MIME_BY_SUFFIX[spare.suffix])
    inspect_pdf_page_or_ocr(spare.payload, 0, MIME_BY_SUFFIX[spare.suffix], True)
    warmup = time.perf_counter() - started

    def read_one(document: LabelledDocument) -> dict[str, Any]:
        began = time.perf_counter()
        pages = [inspect_pdf_page_or_ocr(document.payload, index, MIME_BY_SUFFIX[document.suffix], True) for index in range(_page_count(document))]
        seconds = time.perf_counter() - began
        text = "\n".join(page.full_text for page in pages)
        counts = {"halaman": len(pages), "halaman_dipindai": sum(page.extraction_method != "digital_text" for page in pages), "kata": len(words(text))}
        return _row(document, seconds, score_text(document, text), counts, text)

    rows = _collect(documents, read_one, progress)
    return {
        "model": active_engine().label, "device": _ocr_device(), "backend": loaded_ocr_backend(), "warmup_seconds": round(warmup, 1),
        "reads_moved_to_cpu": gpu_fallback_pages(), "documents": rows,
    }


def _page_images(document: LabelledDocument) -> list[np.ndarray]:
    """Every page as it was scanned: no straightening and no turning, the vision model gets no help."""
    if document.suffix == ".pdf":
        with fitz.open(stream=document.payload, filetype="pdf") as pdf:
            bitmaps = [page.get_pixmap(dpi=OCR_RENDER_DPI, alpha=False) for page in pdf]
        return [cv2.cvtColor(np.frombuffer(b.samples, dtype=np.uint8).reshape(b.height, b.width, 3), cv2.COLOR_RGB2BGR) for b in bitmaps]
    image = cv2.imdecode(np.frombuffer(document.payload, dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError("Berkas bukan gambar yang bisa dibuka")
    return [image]


def read_with_vision_model(
    documents: list[LabelledDocument], *, reader: str, port: int, with_layout: bool = False, progress: Progress | None = None
) -> dict[str, Any]:
    """Whole pages to the vision reader, or (with_layout) pages with a table cut into regions first."""
    label, model, projector = VISION_READERS[reader]
    layout = load_layout_model() if with_layout else None

    def regions_of(image: np.ndarray) -> list[Region]:
        return page_regions(layout, image) if layout is not None else [Region("page", "OCR:", image)]

    with running_model(model, projector=projector, on_gpu=True, port=port, context_tokens=VISION_CONTEXT_TOKENS, extra_args=VISION_ARGS) as server:
        started = time.perf_counter()
        read_image(server, _page_images(warmup_document())[0], 64)
        warmup = server.load_seconds + time.perf_counter() - started

        def read_one(document: LabelledDocument) -> dict[str, Any]:
            began = time.perf_counter()
            pieces = [region for image in _page_images(document) for region in regions_of(image)]
            replies = [read_image(server, region.image, VISION_PAGE_MAX_TOKENS, region.prompt) for region in pieces]
            seconds = time.perf_counter() - began
            text = "\n".join(reply["text"] for reply in replies)
            counts = {
                "halaman": _page_count(document),
                "halaman_dipindai": _page_count(document),
                "potongan_dibaca": len(replies),
                "kata": len(words(text)),
                "halaman_terpotong": sum((reply["output_tokens"] or 0) >= VISION_PAGE_MAX_TOKENS for reply in replies),
                "halaman_berulang": sum(repeated_share(reply["text"]) >= REPEATED_LINES_SHARE for reply in replies),
            }
            return _row(document, seconds, score_text(document, text), counts, text, cut_off=counts["halaman_terpotong"] > 0, looped=counts["halaman_berulang"] > 0)

        rows = _collect(documents, read_one, progress)
        return {
            "model": label + (" + PP-DocLayoutV3" if with_layout else ""),
            "device": "GPU" + (" (tata letak di CPU)" if with_layout else ""),
            "backend": "llama.cpp",
            "warmup_seconds": round(warmup, 1),
            "vram_mb_after_load": server.vram_mb_after_load,
            "documents_cut_off": sum(row["cut_off"] for row in rows),
            "documents_looped": sum(row["looped"] for row in rows),
            "documents": rows,
        }


def read_with_application(documents: list[LabelledDocument], progress: Progress | None = None) -> dict[str, Any]:
    with benchmark_db() as (db, store):
        service = IngestService(db, store)
        worker = IngestWorker(db, store, worker_id="uji-baca")

        def ingest(document: LabelledDocument, name: str) -> tuple[str, float]:
            began = time.perf_counter()
            queued = service.enqueue_upload(name + document.suffix, document.payload, TENANT, "loader")
            while worker.process_next_job():
                pass
            return queued.document_id, time.perf_counter() - began

        _, warmup = ingest(warmup_document(), "pemanasan")
        counter = iter(range(1, len(documents) + 1))

        def read_one(document: LabelledDocument) -> dict[str, Any]:
            document_id, seconds = ingest(document, f"dokumen-{next(counter)}")
            with db.owner_session() as session:
                reading = application_reading(session, document_id)
                stored = stored_counts(session, document_id, reading)
            row = _row(document, seconds, score_application(document, reading), stored["counts"], page_seconds=stored["page_seconds"], status=reading.status)
            if document.private:
                row["kind"] = stored["doc_type"]  # nothing is known about a real scan beforehand: group it by what it was taken for
            return row

        rows = _collect(documents, read_one, progress)
        return {
            "model": active_engine().label + " + aturan pengambil nilai",
            "device": _ocr_device(),
            "backend": loaded_ocr_backend(),
            "warmup_seconds": round(warmup, 1),
            "documents_ready": sum(row["status"] == "ready" for row in rows),
            "documents_for_review": sum(row["status"] == "needs_review" for row in rows),
            "documents_failed": sum(row["status"] == "failed" for row in rows),
            "reads_moved_to_cpu": gpu_fallback_pages(),
            "documents": rows,
        }
