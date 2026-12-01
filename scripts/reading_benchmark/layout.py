"""Cutting a page into regions with PP-DocLayoutV3 before the vision reader sees it.

A vision reader given a whole dense page (a family card table) tends to loop. Its makers pair it
with a layout model: tables are read one at a time with the table prompt, text blocks with the
OCR prompt. A page without a table is left whole, because that is where the whole-page read
already works and where the layout model misses small print (a KTP card gets three boxes).
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

import numpy as np

from app.config import REPO_ROOT

LAYOUT_MODEL_DIR = REPO_ROOT / "models" / "layout" / "PP-DocLayoutV3_safetensors"
LAYOUT_MODEL_NAME = "PP-DocLayoutV3"
TABLE_LABEL = "table"
NOT_TEXT = {"image", "chart", "seal", "header_image", "footer_image"}
REGION_PADDING = 6
PROMPTS = {TABLE_LABEL: "Table Recognition:"}
DEFAULT_PROMPT = "OCR:"


@dataclass(frozen=True)
class Region:
    label: str
    prompt: str
    image: np.ndarray


def load_layout_model() -> Any:
    os.environ["PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK"] = "True"
    from paddleocr import LayoutDetection

    if not (LAYOUT_MODEL_DIR / "model.safetensors").is_file():
        raise FileNotFoundError(f"Model tata letak belum ada di {LAYOUT_MODEL_DIR}")
    return LayoutDetection(model_name=LAYOUT_MODEL_NAME, model_dir=str(LAYOUT_MODEL_DIR), device="cpu")


def _boxes(model: Any, image: np.ndarray) -> list[dict[str, Any]]:
    result = next(iter(model.predict(image)))
    data = result.json.get("res", result.json)
    return [box for box in data.get("boxes", []) if box.get("label") not in NOT_TEXT]


def _crop(image: np.ndarray, coordinate: list[float]) -> np.ndarray:
    height, width = image.shape[:2]
    x1, y1, x2, y2 = (int(round(v)) for v in coordinate[:4])
    return image[max(y1 - REGION_PADDING, 0) : min(y2 + REGION_PADDING, height), max(x1 - REGION_PADDING, 0) : min(x2 + REGION_PADDING, width)]


def page_regions(model: Any, image: np.ndarray) -> list[Region]:
    """The pieces to read, top to bottom. One piece (the whole page) when the page has no table."""
    boxes = _boxes(model, image)
    if not any(box["label"] == TABLE_LABEL for box in boxes):
        return [Region("page", DEFAULT_PROMPT, image)]
    ordered = sorted(boxes, key=lambda box: (box["coordinate"][1], box["coordinate"][0]))
    return [Region(box["label"], PROMPTS.get(box["label"], DEFAULT_PROMPT), _crop(image, box["coordinate"])) for box in ordered]
