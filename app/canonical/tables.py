"""Combinatorial row/column table structure recovery from OCR word bounding boxes.

Formulates grid discovery as a 1D interval clustering and vertical whitespace projection
problem:
1. Band tokens into horizontal rows using vertical overlap / median line-height tolerance.
2. Locate contiguous runs of rows whose horizontal spans share persistent column gutters
   (low-occupancy vertical valleys wider than ordinary inter-word spacing).
3. Partition each table row across the discovered column intervals, preserving exact cell
   bounding boxes, confidence scores, and multi-column span detection when a token bridges
   across an internal gutter.
4. Apply a strict structural validity gate (>= 3 rows, >= 3 columns, high cell-column
   alignment) so normal multi-word prose paragraphs are never misclassified as tables.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

import numpy as np

from app.canonical.models import BBox, CanonicalTable, CanonicalTableCell
from app.ocr import OCRWord

MIN_TABLE_ROWS = 3
MIN_TABLE_COLS = 3
MIN_ALIGNMENT_RATIO = 0.55


@dataclass
class _RowBand:
    y1: float
    y2: float
    words: list[OCRWord]

    @property
    def y_center(self) -> float:
        return 0.5 * (self.y1 + self.y2)

    @property
    def height(self) -> float:
        return max(self.y2 - self.y1, 1.0)


def group_words_into_rows(words: Sequence[OCRWord]) -> list[_RowBand]:
    """Cluster OCRWord boxes into horizontal reading rows by vertical overlap."""
    if not words:
        return []
    heights = [max(w.bbox[3] - w.bbox[1], 1.0) for w in words]
    median_h = float(np.median(heights))
    y_tol = max(4.0, 0.55 * median_h)

    ordered = sorted(words, key=lambda w: (0.5 * (w.bbox[1] + w.bbox[3]), w.bbox[0]))
    bands: list[_RowBand] = []
    for word in ordered:
        wy1, wy2 = float(word.bbox[1]), float(word.bbox[3])
        wcy = 0.5 * (wy1 + wy2)
        if not bands:
            bands.append(_RowBand(wy1, wy2, [word]))
            continue
        last = bands[-1]
        v_overlap = min(last.y2, wy2) - max(last.y1, wy1)
        min_h = max(min(last.height, wy2 - wy1), 1.0)
        if abs(wcy - last.y_center) <= y_tol or (v_overlap / min_h) >= 0.45:
            last.words.append(word)
            last.y1 = min(last.y1, wy1)
            last.y2 = max(last.y2, wy2)
        else:
            bands.append(_RowBand(wy1, wy2, [word]))

    for band in bands:
        band.words.sort(key=lambda w: w.bbox[0])
    return bands


def _estimate_char_width(words: Sequence[OCRWord]) -> float:
    widths = [
        (w.bbox[2] - w.bbox[0]) / max(len(w.text), 1)
        for w in words
        if len(w.text.strip()) >= 2 and (w.bbox[2] - w.bbox[0]) > 2.0
    ]
    return float(np.median(widths)) if widths else 8.0


def _row_column_groups(row: _RowBand, gap_threshold: float) -> list[list[OCRWord]]:
    """Split a row's sorted words into cell clusters separated by gaps wider than gap_threshold."""
    if not row.words:
        return []
    groups: list[list[OCRWord]] = [[row.words[0]]]
    for word in row.words[1:]:
        prev = groups[-1][-1]
        if (word.bbox[0] - prev.bbox[2]) >= gap_threshold:
            groups.append([word])
        else:
            groups[-1].append(word)
    return groups


def _find_column_gutters(
    rows: list[_RowBand],
    x_min: float,
    x_max: float,
    min_gutter_px: float,
) -> list[float]:
    """Find persistent vertical whitespace gutters via 1D occupancy projection."""
    span = int(np.ceil(x_max - x_min))
    if span < 20 or len(rows) < MIN_TABLE_ROWS:
        return []

    occupancy = np.zeros(span, dtype=np.int32)
    for row in rows:
        row_mask = np.zeros(span, dtype=bool)
        for w in row.words:
            a = max(0, int(np.floor(w.bbox[0] - x_min)))
            b = min(span, int(np.ceil(w.bbox[2] - x_min)))
            if b > a:
                row_mask[a:b] = True
        occupancy += row_mask.astype(np.int32)

    # A gutter column is crossed by at most 20% of rows (allows spanning titles or noise)
    max_cross = max(0, int(np.floor(0.20 * len(rows))))
    valley = occupancy <= max_cross

    gutters: list[float] = []
    idx = 0
    while idx < span:
        if not valley[idx]:
            idx += 1
            continue
        start = idx
        while idx < span and valley[idx]:
            idx += 1
        # Ignore leading/trailing page margins
        if start == 0 or idx == span:
            continue
        if (idx - start) >= min_gutter_px:
            gutters.append(x_min + 0.5 * (start + idx))
    return gutters


def _build_table_from_rows(
    rows: list[_RowBand],
    gutters: list[float],
    page_num: int,
    table_index: int,
) -> CanonicalTable | None:
    if len(rows) < MIN_TABLE_ROWS or (len(gutters) + 1) < MIN_TABLE_COLS:
        return None

    x_min = min(w.bbox[0] for r in rows for w in r.words)
    x_max = max(w.bbox[2] for r in rows for w in r.words)
    y_min = min(r.y1 for r in rows)
    y_max = max(r.y2 for r in rows)

    col_edges = [x_min - 1.0, *gutters, x_max + 1.0]
    n_cols = len(col_edges) - 1

    cells: list[CanonicalTableCell] = []
    non_empty_rows = 0
    multi_col_rows = 0

    for r_idx, row in enumerate(rows):
        buckets: dict[int, list[OCRWord]] = {}
        for word in row.words:
            cx = 0.5 * (word.bbox[0] + word.bbox[2])
            col_idx = int(np.searchsorted(col_edges, cx, side="right")) - 1
            col_idx = max(0, min(n_cols - 1, col_idx))
            buckets.setdefault(col_idx, []).append(word)

        if not buckets:
            continue
        non_empty_rows += 1
        if len(buckets) >= 2:
            multi_col_rows += 1

        for c_idx in sorted(buckets):
            c_words = sorted(buckets[c_idx], key=lambda w: w.bbox[0])
            cx1 = min(w.bbox[0] for w in c_words)
            cy1 = min(w.bbox[1] for w in c_words)
            cx2 = max(w.bbox[2] for w in c_words)
            cy2 = max(w.bbox[3] for w in c_words)
            # Detect horizontal col_span when cell text crosses into subsequent empty columns
            col_span = 1
            while (c_idx + col_span) < n_cols and (c_idx + col_span) not in buckets and cx2 > col_edges[c_idx + col_span]:
                col_span += 1
            avg_conf = sum(w.confidence for w in c_words) / len(c_words)
            cells.append(
                CanonicalTableCell(
                    row=r_idx,
                    col=c_idx,
                    col_span=col_span,
                    text=" ".join(w.text for w in c_words),
                    bbox=BBox.from_list([cx1, cy1, cx2, cy2]),
                    confidence=round(min(max(avg_conf, 0.0), 1.0), 4),
                    is_header=(r_idx == 0),
                )
            )

    if non_empty_rows < MIN_TABLE_ROWS or (multi_col_rows / max(non_empty_rows, 1)) < MIN_ALIGNMENT_RATIO:
        return None

    headers = [""] * n_cols
    for cell in cells:
        if cell.row == 0 and cell.col < n_cols:
            headers[cell.col] = cell.text

    return CanonicalTable(
        table_id=f"p{page_num}_t{table_index}",
        page_num=page_num,
        bbox=BBox.from_list([x_min, y_min, x_max, y_max]),
        n_rows=len(rows),
        n_cols=n_cols,
        cells=cells,
        headers=headers,
    )


def extract_tables_from_words(
    words: Sequence[OCRWord],
    *,
    page_num: int = 1,
) -> list[CanonicalTable]:
    """Recover structured tables from OCR word boxes on one page."""
    rows = group_words_into_rows(words)
    if len(rows) < MIN_TABLE_ROWS:
        return []

    char_w = _estimate_char_width(words)
    gap_threshold = max(14.0, 2.2 * char_w)
    min_gutter_px = max(8.0, 1.4 * char_w)
    median_h = float(np.median([r.height for r in rows]))
    max_row_gap = max(24.0, 3.0 * median_h)

    # Identify contiguous vertical regions of multi-column candidate rows
    candidate_runs: list[list[_RowBand]] = []
    current: list[_RowBand] = []
    for row in rows:
        groups = _row_column_groups(row, gap_threshold)
        is_tabular_row = len(groups) >= MIN_TABLE_COLS
        if is_tabular_row:
            if current and (row.y1 - current[-1].y2) > max_row_gap:
                candidate_runs.append(current)
                current = [row]
            else:
                current.append(row)
        else:
            if len(current) >= MIN_TABLE_ROWS:
                candidate_runs.append(current)
            current = []
    if len(current) >= MIN_TABLE_ROWS:
        candidate_runs.append(current)

    tables: list[CanonicalTable] = []
    for run in candidate_runs:
        x_min = min(w.bbox[0] for r in run for w in r.words)
        x_max = max(w.bbox[2] for r in run for w in r.words)
        gutters = _find_column_gutters(run, x_min, x_max, min_gutter_px)
        table = _build_table_from_rows(run, gutters, page_num=page_num, table_index=len(tables) + 1)
        if table is not None:
            tables.append(table)
    return tables
