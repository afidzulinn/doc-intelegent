"""Read what is inside a box on a page.

Pure functions over one page: no database, no files. The same `read_region` runs when a person
draws a box (teaching) and when a later document is ingested (applying), so both see the page the
same way. Boxes are fractions of the page (0 to 1), which makes them independent of scan
resolution.

A box is read from the words the page already has. Only when the box holds no words, and the page
is a scan, is that part of the image read again at double size.
"""

from __future__ import annotations

import difflib
from collections.abc import Callable
from dataclasses import dataclass

import cv2
import numpy as np

from app.ocr import OCRWord, PageInspectionResult, run_paddle_ocr_on_image

BOX_MARGIN = 0.004  # fraction of the page added around a box, so a tight drawing still catches the word
MIN_BOX_SIDE = 0.004
CROP_PADDING = 16  # pixels of border added around an image part before it is read again
ANCHOR_MAX_WORDS = 4
ANCHOR_MAX_DISTANCE = 0.35  # fraction of page width a label may sit left of its value
ANCHOR_MATCH_RATIO = 0.8
MAX_VALUE_SPAN_WORDS = 14

Box = list[float]


@dataclass
class PageView:
    """One page as the reader saw it: its words, its size, and the image when it was scanned."""

    page_num: int
    words: list[OCRWord]
    size: tuple[float, float]
    image: np.ndarray | None = None


@dataclass
class RegionRead:
    text: str
    confidence: float
    bbox: Box | None  # absolute, in the page's own units
    source: str  # "teks" (words already on the page) | "baca_ulang" (the image part was read again)


def view_of(page: PageInspectionResult) -> PageView | None:
    """A view of an ingested page, or None when its size was never recorded."""
    if page.page_size is None:
        return None
    return PageView(page.page_num, page.words, page.page_size, page.rendered_image)


def clamp_box(bbox_rel: Box) -> Box:
    x1, y1, x2, y2 = (min(max(float(v), 0.0), 1.0) for v in bbox_rel)
    return [min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)]


def is_usable_box(bbox_rel: Box) -> bool:
    x1, y1, x2, y2 = clamp_box(bbox_rel)
    return (x2 - x1) >= MIN_BOX_SIDE and (y2 - y1) >= MIN_BOX_SIDE


def absolute_box(view: PageView, bbox_rel: Box, margin: float = BOX_MARGIN) -> Box:
    width, height = view.size
    x1, y1, x2, y2 = clamp_box(bbox_rel)
    return [max(x1 - margin, 0.0) * width, max(y1 - margin, 0.0) * height, min(x2 + margin, 1.0) * width, min(y2 + margin, 1.0) * height]


def relative_box(view: PageView, bbox_abs: Box) -> Box:
    width, height = view.size
    return clamp_box([bbox_abs[0] / width, bbox_abs[1] / height, bbox_abs[2] / width, bbox_abs[3] / height])


def _center(word: OCRWord) -> tuple[float, float]:
    return ((word.bbox[0] + word.bbox[2]) / 2.0, (word.bbox[1] + word.bbox[3]) / 2.0)


def _union(words: list[OCRWord]) -> Box:
    return [min(w.bbox[0] for w in words), min(w.bbox[1] for w in words), max(w.bbox[2] for w in words), max(w.bbox[3] for w in words)]


def reading_lines(words: list[OCRWord]) -> list[list[OCRWord]]:
    """Words grouped into lines top to bottom, each line left to right."""
    if not words:
        return []
    heights = sorted(w.bbox[3] - w.bbox[1] for w in words)
    line_height = max(heights[len(heights) // 2], 1.0)
    lines: list[list[OCRWord]] = []
    for word in sorted(words, key=lambda w: _center(w)[1]):
        if lines and abs(_center(word)[1] - _center(lines[-1][-1])[1]) <= line_height * 0.6:
            lines[-1].append(word)
        else:
            lines.append([word])
    return [sorted(line, key=lambda w: w.bbox[0]) for line in lines]


def _words_inside(view: PageView, box: Box) -> list[OCRWord]:
    return [w for w in view.words if box[0] <= _center(w)[0] <= box[2] and box[1] <= _center(w)[1] <= box[3]]


def _read_image_part(image: np.ndarray, box: Box) -> tuple[str, float]:
    x1, y1, x2, y2 = (int(round(v)) for v in box)
    crop = image[max(y1, 0) : y2, max(x1, 0) : x2]
    if crop.shape[0] < 8 or crop.shape[1] < 8:
        return "", 0.0
    # Text touching the edge of a picture loses its first or last thin letter, so give it room
    padded = cv2.copyMakeBorder(crop, CROP_PADDING, CROP_PADDING, CROP_PADDING, CROP_PADDING, cv2.BORDER_CONSTANT, value=(255, 255, 255))
    words, _ = run_paddle_ocr_on_image(cv2.resize(padded, None, fx=2.0, fy=2.0, interpolation=cv2.INTER_CUBIC), enable_preprocess=False)
    if not words:
        return "", 0.0
    text = " ".join(w.text for line in reading_lines(words) for w in line)
    return text, round(sum(w.confidence for w in words) / len(words), 4)


def read_region(view: PageView, bbox_rel: Box) -> RegionRead:
    box = absolute_box(view, bbox_rel)
    inside = _words_inside(view, box)
    if inside:
        text = " ".join(w.text for line in reading_lines(inside) for w in line)
        return RegionRead(text, round(sum(w.confidence for w in inside) / len(inside), 4), _union(inside), "teks")
    if view.image is not None:
        text, confidence = _read_image_part(view.image, box)
        if text:
            return RegionRead(text, confidence, box, "baca_ulang")
    return RegionRead("", 0.0, None, "teks")


def anchor_for(view: PageView, bbox_rel: Box) -> str:
    """The label next to a box: the nearest words left of it on the same line, else those just above."""
    width, _ = view.size
    x1, y1, x2, y2 = absolute_box(view, bbox_rel, margin=0.0)
    box_height = max(y2 - y1, 1.0)
    left = [w for w in view.words if y1 - box_height * 0.3 <= _center(w)[1] <= y2 + box_height * 0.3 and w.bbox[2] <= x1 + 2 and x1 - w.bbox[2] <= ANCHOR_MAX_DISTANCE * width]
    if left:
        chosen = sorted(left, key=lambda w: w.bbox[0])[-ANCHOR_MAX_WORDS:]
    else:
        above = [w for w in view.words if y1 - box_height * 1.8 <= _center(w)[1] < y1 and w.bbox[2] >= x1 and w.bbox[0] <= x2]
        chosen = sorted(above, key=lambda w: w.bbox[0])[:ANCHOR_MAX_WORDS]
    return " ".join(w.text for w in chosen).strip(" :")


def _fold(text: str) -> str:
    return "".join(ch for ch in text.casefold() if ch.isalnum())


def anchor_matches(view: PageView, bbox_rel: Box, anchor: str) -> bool:
    """True when this page has the same label next to the box as the page the box was taught on."""
    wanted = _fold(anchor)
    if not wanted:
        return False
    return difflib.SequenceMatcher(None, wanted, _fold(anchor_for(view, bbox_rel))).ratio() >= ANCHOR_MATCH_RATIO


def find_value_box(view: PageView, is_value: Callable[[str], bool]) -> Box | None:
    """Locate a known value on the page: the shortest run of neighbouring words that `is_value` accepts.

    Returns None when the value is absent or sits on more than one line, because then there is no
    telling which place the person meant.
    """
    found: list[list[OCRWord]] = []
    for line in reading_lines(view.words):
        best: list[OCRWord] | None = None
        for start in range(len(line)):
            for end in range(start + 1, min(start + MAX_VALUE_SPAN_WORDS, len(line)) + 1):
                span = line[start:end]
                if is_value(" ".join(w.text for w in span)):
                    if best is None or len(span) < len(best):
                        best = span
                    break
        if best is not None:
            found.append(best)
    return relative_box(view, _union(found[0])) if len(found) == 1 else None
