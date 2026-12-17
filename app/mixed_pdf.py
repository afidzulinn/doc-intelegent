"""Detect text-like marks in embedded PDF images outside the usable text layer.

All masks and coordinates are transient. The small raster is a routing hint,
never evidence for a field or a confidence estimate.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import cv2
import fitz
import numpy as np

from app.page_quality import map_bbox_with_homography

if TYPE_CHECKING:
    from app.ocr import OCRWord, PreprocessResult

PROXY_SIDE = 1280


def _fill(mask: np.ndarray, rect: fitz.Rect, value: int, padding: int = 0) -> None:
    if rect.is_empty or rect.is_infinite:
        return
    x0, y0, x1, y1 = rect.irect
    cv2.rectangle(mask, (x0-padding, y0-padding), (x1+padding, y1+padding), value, -1)


def _looks_like_text(gray: np.ndarray, uncovered: np.ndarray) -> bool:
    # Local background handles uneven illumination. Exclude rules, borders and isolated dots.
    ink = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
                                cv2.THRESH_BINARY_INV, 31, 12)
    ink = cv2.bitwise_and(ink, uncovered)
    _, _, stats, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    x, y, width, height, area = stats[1:].T
    for base, w, h in ((y, width, height), (x, height, width)):
        candidates = ((h >= 4) & (h <= 86) & (w >= 1) &
                      (w <= 5*h) & (area >= 6) & (area < 0.95*w*h))
        # Support text at a quarter-turn. Offset bins to limit boundary effects.
        baselines = (base + h)[candidates]
        if any(np.bincount((baselines + shift) // 10, minlength=1).max() >= 5 for shift in (0, 5)):
            return True
    return False


@dataclass
class Overlay:
    text: str
    words: list[tuple[str, fitz.Rect]]
    uncovered: np.ndarray
    scale: float

    def merge(self, recognized: list[OCRWord], prep: PreprocessResult, dpi: int) -> tuple[list[OCRWord], list[OCRWord]]:
        """Use one coordinate system for evidence and prefer the native layer at overlaps."""
        from app.ocr import OCRWord

        height, width = prep.image.shape[:2]
        render_scale = dpi / 72
        native = []
        for token, box in self.words:
            bbox = map_bbox_with_homography(list(box * render_scale), prep.transform_matrix, (width, height))
            if bbox[2] > bbox[0] and bbox[3] > bbox[1]:
                native.append(OCRWord(token, bbox))
        inverse = np.linalg.inv(np.asarray(prep.transform_matrix, dtype=np.float64))
        extra = []
        for word in recognized:
            x0, y0, x1, y1 = word.bbox
            x, y, z = inverse @ [(x0 + x1) / 2, (y0 + y1) / 2, 1.0]
            if abs(z) < 1e-9:
                continue
            i, j = int(y / z * self.scale / render_scale), int(x / z * self.scale / render_scale)
            if 0 <= i < self.uncovered.shape[0] and 0 <= j < self.uncovered.shape[1] and self.uncovered[i, j]:
                extra.append(word)
        return sorted(native + extra, key=lambda w: (round(w.bbox[1] / 12), w.bbox[0])), extra


def inspect_images(page: fitz.Page, words: list[tuple]) -> Overlay | None:
    """Skip rasterizing text-only PDFs. Use rotated page coordinates for both masks."""
    images = page.get_image_info()
    if not images:
        return None
    scale = min(2.0, PROXY_SIDE / max(page.rect.width, page.rect.height))
    rotation = page.rotation_matrix
    pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), colorspace=fitz.csGRAY, alpha=False)
    gray = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width)
    mask = np.zeros_like(gray)
    for image in images:
        rect = (fitz.Rect(image["bbox"]) * rotation) & page.rect
        _fill(mask, rect * scale, 255)
    native = [(str(w[4]), fitz.Rect(w[:4]) * rotation) for w in words if str(w[4]).strip()]
    for _, rect in native:
        _fill(mask, rect * scale, 0, padding=2)
    if not _looks_like_text(gray, mask):
        return None
    return Overlay(page.get_text("text").strip(), native, mask, scale)
