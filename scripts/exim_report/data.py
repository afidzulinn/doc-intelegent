"""Inputs of the report: measured result files, the test machine, and values measured by hand."""

from __future__ import annotations

import json
from typing import Any

from app.config import REPO_ROOT


RESULTS = REPO_ROOT / "benchmarks" / "results"


REPORT_DATE = "26 November 2026"


HOST = {
    "Perangkat": "HP Victus 15 (laptop)",
    "Prosesor": "Intel Core i5-12500H, 12 inti, 16 thread",
    "Memori (RAM)": "15,7 GB",
    "Kartu grafis (GPU)": "NVIDIA GeForce RTX 3050 Laptop, 4 GB VRAM, driver 621.24",
    "Penyimpanan": "SSD NVMe Samsung 990 PRO 2 TB",
    "Sistem operasi": "Windows 11 Pro",
}


def load(name: str) -> dict[str, Any] | None:
    path = RESULTS / name
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
