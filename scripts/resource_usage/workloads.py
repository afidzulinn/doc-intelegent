"""One measurement per model. Each returns a plain dict of counts and timings.

Scanned pages from the folder under test are personal documents. They are held in memory for the
duration of the run; only numbers about them (how many, how long, how many identity numbers two
readers agree on) leave these functions.
"""

from __future__ import annotations

import os
import re
import statistics
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import fitz
import numpy as np
import psutil

from app.extractors import is_valid_indonesian_nik_format
from app.ocr import inspect_pdf_page_or_ocr, loaded_ocr_backend, prepare_ocr_for_page
from app.ocr_engines import active_engine
from scripts.resource_usage.llama import running_model
from scripts.resource_usage.sampler import Sampler
from scripts.resource_usage.vision import REPEATED_LINES_SHARE, VISION_ARGS, VISION_CONTEXT_TOKENS, VISION_PAGE_MAX_TOKENS, read_image, repeated_share

SIXTEEN_DIGITS = re.compile(r"(?<!\d)\d{16}(?!\d)")
CROP_PADDING = 8
MIME_BY_SUFFIX = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}


@dataclass
class ScannedPage:
    """A page as the OCR left it: the straightened picture and where it saw 16-digit numbers."""

    image: np.ndarray
    id_numbers: list[tuple[str, list[float]]] = field(default_factory=list)


def _own_ram_mb() -> float:
    return psutil.Process().memory_info().rss / 2**20


def _ram_added(summary: dict[str, Any], before_mb: float) -> dict[str, Any]:
    """For models loaded inside this process: memory on top of what the process already held."""
    peak = summary.pop("ram_mb_peak", None)
    summary = {key: value for key, value in summary.items() if not key.startswith("gpu_")}
    return {**summary, "ram_mb_added": round(peak - before_mb) if peak is not None else None}


def _spread(values: list[float], digits: int = 1) -> dict[str, float] | None:
    if not values:
        return None
    return {"min": round(min(values), digits), "median": round(statistics.median(values), digits), "max": round(max(values), digits)}


def measure_ocr(folder: Path) -> tuple[dict[str, Any], list[ScannedPage]]:
    """Read every page in `folder` the way ingest does. Returns the numbers and the scanned pages."""
    files = sorted(p for p in folder.iterdir() if p.suffix.lower() in MIME_BY_SUFFIX)
    jobs: list[tuple[bytes, int, str]] = []
    for path in files:
        raw, mime = path.read_bytes(), MIME_BY_SUFFIX[path.suffix.lower()]
        count = fitz.open(stream=raw, filetype="pdf").page_count if mime == "application/pdf" else 1
        jobs += [(raw, index, mime) for index in range(count)]

    ram_before = _own_ram_mb()
    started = time.perf_counter()
    if jobs:
        prepare_ocr_for_page(*jobs[0])
    load_seconds = round(time.perf_counter() - started, 1)

    seconds: list[float] = []
    scanned: list[ScannedPage] = []
    with Sampler(os.getpid(), include_children=False) as sampler:
        for raw, index, mime in jobs:
            page_started = time.perf_counter()
            page = inspect_pdf_page_or_ocr(raw, index, mime, True)
            if page.rendered_image is None:
                continue  # a text-layer page never reaches the OCR
            seconds.append(time.perf_counter() - page_started)
            numbers = [(word.text, word.bbox) for word in page.words if SIXTEEN_DIGITS.fullmatch(word.text.strip())]
            scanned.append(ScannedPage(page.rendered_image, numbers))
    result = {
        "model": active_engine().label,
        "device": "cpu",
        "backend": loaded_ocr_backend(),
        "load_seconds": load_seconds,
        "files": len(files),
        "pages_total": len(jobs),
        "pages_scanned": len(scanned),
        "seconds_per_page": _spread(seconds),
        "pages_per_minute": round(60 * len(seconds) / sum(seconds), 1) if seconds else None,
        "id_numbers_found": sum(len(p.id_numbers) for p in scanned),
        "id_numbers_valid_format": sum(is_valid_indonesian_nik_format(number) for p in scanned for number, _ in p.id_numbers),
        **_ram_added(sampler.summary(), ram_before),
    }
    return result, scanned


def _crop(image: np.ndarray, bbox: list[float]) -> np.ndarray:
    height, width = image.shape[:2]
    x1, y1, x2, y2 = (int(round(v)) for v in bbox)
    return image[max(y1 - CROP_PADDING, 0) : min(y2 + CROP_PADDING, height), max(x1 - CROP_PADDING, 0) : min(x2 + CROP_PADDING, width)]


def _digits(text: str) -> str:
    return "".join(ch for ch in text if ch.isdigit())


def measure_vision_reader(model: Path, projector: Path, pages: list[ScannedPage], *, on_gpu: bool, port: int, whole_pages: bool = True) -> dict[str, Any]:
    """The vision reader on the same scanned pages the OCR read.

    Two uses are timed: copying out a whole page, and re-reading only the cut-outs where the OCR
    saw a 16-digit number (the second-reader role). Agreement is counted on those numbers.
    """
    with running_model(model, projector=projector, on_gpu=on_gpu, port=port, context_tokens=VISION_CONTEXT_TOKENS, extra_args=VISION_ARGS) as server:
        result: dict[str, Any] = {
            "model": model.name.removesuffix(".gguf"),
            "device": "gpu" if on_gpu else "cpu",
            "load_seconds": server.load_seconds,
            "vram_mb_after_load": server.vram_mb_after_load if on_gpu else 0,
        }
        if pages:
            read_image(server, _crop(pages[0].image, [0, 0, 200, 60]), 16)  # warm-up, not counted

        crops = [(page.image, number, bbox) for page in pages for number, bbox in page.id_numbers]
        with Sampler(server.pid, gpu_baseline_mb=server.gpu_baseline_mb) as sampler:
            crop_replies = [(read_image(server, _crop(image, bbox), 48), number) for image, number, bbox in crops]
        result["cutouts"] = {
            "count": len(crops),
            "same_number_as_ocr": sum(_digits(reply["text"]) == number for reply, number in crop_replies),
            "valid_format_by_ocr": sum(is_valid_indonesian_nik_format(number) for _, number in crop_replies),
            "valid_format_by_vision": sum(is_valid_indonesian_nik_format(_digits(reply["text"])) for reply, _ in crop_replies),
            "seconds_each": _spread([reply["seconds"] for reply, _ in crop_replies], 2),
            **sampler.summary(),
        }

        if whole_pages:
            with Sampler(server.pid, gpu_baseline_mb=server.gpu_baseline_mb) as sampler:
                page_replies = [read_image(server, page.image, VISION_PAGE_MAX_TOKENS) for page in pages]
            found = [set(SIXTEEN_DIGITS.findall(reply["text"])) for reply in page_replies]
            by_ocr = [{number for number, _ in page.id_numbers} for page in pages]
            result["whole_pages"] = {
                "count": len(pages),
                "seconds_per_page": _spread([reply["seconds"] for reply in page_replies]),
                "image_tokens": _spread([reply["prompt_tokens"] for reply in page_replies if reply["prompt_tokens"]], 0),
                "output_tokens": _spread([reply["output_tokens"] for reply in page_replies if reply["output_tokens"]], 0),
                "output_tokens_per_second": _spread([reply["output_tokens_per_second"] for reply in page_replies if reply["output_tokens_per_second"]]),
                "pages_cut_off_at_token_limit": sum((reply["output_tokens"] or 0) >= VISION_PAGE_MAX_TOKENS for reply in page_replies),
                "pages_with_runaway_repetition": sum(repeated_share(reply["text"]) >= REPEATED_LINES_SHARE for reply in page_replies),
                "id_numbers_valid_format_by_vision": sum(is_valid_indonesian_nik_format(n) for numbers in found for n in numbers),
                "id_numbers_by_ocr": sum(len(s) for s in by_ocr),
                "id_numbers_by_vision": sum(len(s) for s in found),
                "id_numbers_both_agree": sum(len(a & b) for a, b in zip(by_ocr, found)),
                **sampler.summary(),
            }
        return result
