"""Measure processor, memory, graphics-memory use and speed of the reading models.

Usage:
    .\.venv\Scripts\python.exe -m scripts.measure_resources [--dir dataset/raw_google] [--devices gpu cpu] [--only ocr vision]

What runs:
- OCR on every page of the folder, the same way ingest reads it (on the device OCR_DEVICE names);
- the vision reader PaddleOCR-VL in models/vlm on the scanned pages, as a whole-page reader
  and as a second reader of the cut-outs where the OCR saw a 16-digit number.

The vision reader gets a private llama-server. For clean graphics-card numbers no other model
should be loaded on the card. The folder may hold personal documents: the result file contains
counts and timings only.
"""

from __future__ import annotations

import argparse
import json
import platform
from pathlib import Path
from typing import Any

import psutil

from app.config import REPO_ROOT
from app.security import enable_offline_network_guard
from scripts.resource_usage.sampler import gpu_snapshot
from scripts.resource_usage.vision import VISION_MODEL, VISION_PROJECTOR
from scripts.resource_usage.workloads import ScannedPage, measure_ocr, measure_vision_reader

STEPS = ("ocr", "vision")


def _machine() -> dict[str, Any]:
    gpu = gpu_snapshot()
    return {
        "processor": platform.processor(),
        "cores": psutil.cpu_count(logical=False),
        "threads": psutil.cpu_count(),
        "ram_gb": round(psutil.virtual_memory().total / 2**30, 1),
        "gpu_memory_in_use_before_mb": round(gpu[0]) if gpu else None,
    }


def _attempt(label: str, runs: list[dict[str, Any]], work: Any) -> None:
    """Run one measurement; a model that cannot load is recorded as such instead of ending the run."""
    try:
        row = work()
    except Exception as exc:  # noqa: BLE001 - one model failing must not lose the other measurements
        row = {"failed": f"{type(exc).__name__}: {exc}"[:200]}
    runs.append({"step": label, **row})
    print(json.dumps(runs[-1], ensure_ascii=False), flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="Ukur pemakaian CPU, RAM, memori kartu grafis, dan kecepatan tiap model lokal.")
    parser.add_argument("--dir", default="dataset/raw_google", help="Folder berisi pindaian untuk OCR dan pembaca penglihatan.")
    parser.add_argument("--devices", nargs="+", choices=("gpu", "cpu"), default=["gpu", "cpu"])
    parser.add_argument("--only", nargs="+", choices=STEPS, default=list(STEPS))
    parser.add_argument("--port", type=int, default=8093, help="Port loopback untuk llama-server sementara.")
    parser.add_argument("--skip-cpu-whole-pages", action="store_true", help="Di CPU, pembaca penglihatan hanya membaca potongan, tidak seluruh halaman.")
    parser.add_argument("--output", default="benchmarks/results/resource-usage.json")
    args = parser.parse_args()

    machine = _machine()  # before anything is loaded, so the card's starting memory is recorded
    runs: list[dict[str, Any]] = []
    pages: list[ScannedPage] = []
    with enable_offline_network_guard():
        if any(step in args.only for step in STEPS):
            # The vision reader needs the pages the OCR straightened, so OCR always runs first
            def run_ocr() -> dict[str, Any]:
                row, scanned = measure_ocr(REPO_ROOT / args.dir)
                pages.extend(scanned)
                return row

            _attempt("ocr", runs, run_ocr)
        for device in args.devices:
            on_gpu = device == "gpu"
            if "vision" in args.only and VISION_MODEL.is_file():
                whole = on_gpu or not args.skip_cpu_whole_pages
                _attempt("vision", runs, lambda: measure_vision_reader(VISION_MODEL, VISION_PROJECTOR, pages, on_gpu=on_gpu, port=args.port, whole_pages=whole))

    out = Path(args.output) if Path(args.output).is_absolute() else REPO_ROOT / args.output
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"suite": "resource-usage", "machine": machine, "folder": args.dir, "runs": runs}, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
