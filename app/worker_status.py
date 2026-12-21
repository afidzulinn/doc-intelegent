"""Report the selected OCR worker to the separate API, without document data."""
from __future__ import annotations

import os
from pathlib import Path
import time
from typing import Literal

from pydantic import BaseModel, Field, ValidationError

from app.config import settings

MAX_AGE_SECONDS = 240
QwenProbe = Literal["ready", "unavailable", "wrong_model", "vision_unavailable"]


class WorkerStatus(BaseModel):
    engine: str
    backend: str
    device: Literal["cpu", "gpu"]
    precision: Literal["fp32", "fp16"]
    device_mode: Literal["auto", "cpu", "gpu"]
    fallback_reason: Literal["gpu_unavailable", "gpu_start_failed"] | None
    gpu_fallback_pages: int = Field(ge=0)
    # A missing probe also covers reports from workers predating this check.
    qwen_probe: QwenProbe | None = None

    def publish(self, path: Path) -> None:
        temp = path.with_suffix(".tmp")
        temp.write_text(self.model_dump_json(), encoding="utf-8")
        temp.replace(path)


def worker_status() -> WorkerStatus | None:
    """Only Docker's API reads this file. Ignore old instances and incomplete reports."""
    filename = os.getenv("DOCINTEL_WORKER_STATUS")
    if not filename:
        return None
    try:
        path = Path(filename)
        # Windows can round float timestamps apart even for the same instant.
        modified_ns = path.stat().st_mtime_ns
        if not 0 <= time.time_ns() - modified_ns <= MAX_AGE_SECONDS * 1_000_000_000:
            return None
        status = WorkerStatus.model_validate_json(path.read_bytes())
        if status.engine == settings.ocr_engine and status.backend == settings.ocr_backend:
            return status
    except (OSError, ValidationError):
        pass
    return None
