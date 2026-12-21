"""Boxes in normalised page coordinates and one-to-one matching by overlap."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

import numpy as np

Box = Sequence[float]  # [x1, y1, x2, y2]


def area(box: Box) -> float:
    return max(0.0, box[2] - box[0]) * max(0.0, box[3] - box[1])


def iou(a: Box, b: Box) -> float:
    inter = area([max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])])
    union = area(a) + area(b) - inter
    return inter / union if union > 0 else 0.0


def centre_inside(inner: Box, outer: Box) -> bool:
    x, y = (inner[0] + inner[2]) / 2, (inner[1] + inner[3]) / 2
    return outer[0] <= x <= outer[2] and outer[1] <= y <= outer[3]


def row_overlap(a: Box, b: Box) -> float:
    """Vertical IoU: a table row is a band, its horizontal extent depends on how many cells were read."""
    inter = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    union = max(a[3], b[3]) - min(a[1], b[1])
    return inter / union if union > 0 else 0.0


def greedy_match(truth: Sequence, predicted: Sequence, score: Callable[[Any, Any], float],
                 threshold: float) -> list[tuple[int, int, float]]:
    """One-to-one pairs (truth index, predicted index, score), best score first, score >= threshold."""
    pairs = sorted(((score(t, p), i, j) for i, t in enumerate(truth) for j, p in enumerate(predicted)), reverse=True)
    used_t, used_p, out = set(), set(), []
    for s, i, j in pairs:
        if s < threshold or i in used_t or j in used_p:
            continue
        used_t.add(i)
        used_p.add(j)
        out.append((i, j, s))
    return out


def normalise(box: Box, size: tuple[float, float]) -> list[float]:
    w, h = size
    return [round(box[0] / w, 6), round(box[1] / h, 6), round(box[2] / w, 6), round(box[3] / h, 6)]


def project(box: Box, matrix: np.ndarray | Sequence[Sequence[float]]) -> list[float]:
    """Axis-aligned box of the four projected corners."""
    m = np.asarray(matrix, dtype=np.float64).reshape(3, 3)
    corners = np.array([[box[0], box[1], 1], [box[2], box[1], 1], [box[2], box[3], 1], [box[0], box[3], 1]], dtype=np.float64)
    pts = (m @ corners.T).T
    pts = pts[:, :2] / np.where(np.abs(pts[:, 2:3]) < 1e-12, 1e-12, pts[:, 2:3])
    return [float(pts[:, 0].min()), float(pts[:, 1].min()), float(pts[:, 0].max()), float(pts[:, 1].max())]


def union(boxes: Sequence[Box]) -> list[float] | None:
    boxes = [b for b in boxes if b]
    if not boxes:
        return None
    return [min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)]
