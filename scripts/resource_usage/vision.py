"""Talking to the vision reader (PaddleOCR-VL-1.5 behind llama-server): one picture in, its text out."""

from __future__ import annotations

import base64
from typing import Any

import cv2
import numpy as np

from app.config import REPO_ROOT
from scripts.resource_usage.llama import RunningModel

VISION_MODEL = REPO_ROOT / "models" / "vlm" / "PaddleOCR-VL-1.5.gguf"
VISION_PROJECTOR = REPO_ROOT / "models" / "vlm" / "PaddleOCR-VL-1.5-mmproj.gguf"
_VL_16 = REPO_ROOT / "models" / "vlm" / "PaddleOCR-VL-1.6"
# Benchmark key -> (name shown in results, model file, projector file)
VISION_READERS = {
    "paddleocr_vl": ("PaddleOCR-VL-1.5", VISION_MODEL, VISION_PROJECTOR),
    "paddleocr_vl_1_6": ("PaddleOCR-VL-1.6", _VL_16 / "PaddleOCR-VL-1.6-GGUF.gguf", _VL_16 / "PaddleOCR-VL-1.6-GGUF-mmproj.gguf"),
}
VISION_ARGS = ("--temp", "0")
VISION_MAX_SIDE = 1600
VISION_CONTEXT_TOKENS = 8192
VISION_PAGE_MAX_TOKENS = 3000
REPEATED_LINES_SHARE = 0.3  # a page whose output is this much repeated lines is counted as a runaway


def image_part(image: np.ndarray) -> dict[str, Any]:
    scale = min(1.0, VISION_MAX_SIDE / max(image.shape[:2]))
    if scale < 1.0:
        image = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    ok, png = cv2.imencode(".png", image)
    if not ok:
        raise ValueError("Gambar gagal dikodekan")
    return {"type": "image_url", "image_url": {"url": "data:image/png;base64," + base64.b64encode(png.tobytes()).decode()}}


def read_image(server: RunningModel, image: np.ndarray, max_tokens: int, prompt: str = "OCR:") -> dict[str, Any]:
    return server.read([image_part(image), {"type": "text", "text": prompt}], max_tokens=max_tokens)


def repeated_share(text: str) -> float:
    """Share of non-empty output lines that repeat an earlier line. High values mean the model looped."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return 1 - len(set(lines)) / len(lines) if lines else 0.0
