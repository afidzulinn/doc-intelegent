"""Read a page until nothing is left: measure coverage, read what the readers missed, then ask the model.

Coverage is counted per text line. A line is covered when one of its words lies inside the evidence box
of a field, a family-member row or a row another reader consumed. Lines with no letter or digit are
not counted.

On lines that are still uncovered:
1. "Label: value" pairs become lain.{label}. For dokumen_umum and unrecognized pages, a header row with
   three or more cells over two or more rows becomes tabel.{t}.{row}.{column}, named by the header.
2. If coverage stays under the target and a model reader is given, the model sees only those lines.
   A proposal is kept only when its value is found again in one of those lines; it is always
   perlu_verifikasi. Everything else is dropped and counted.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Callable

from app.canonical.tables import _estimate_char_width, group_words_into_rows
from app.extractors import ExtractedFieldCandidate, _union_bbox
from app.ocr import OCRWord, PageInspectionResult
from app.readers.invoice import _KV, _cells, _field, _slug, _text
from app.readers.kk_table import best_column, column_spans
from app.security import get_safe_logger
from app.structured.v1 import COLUMNS
from app.structured.v2 import VERSION as STRUCTURED_2

if TYPE_CHECKING:
    from app.ingest_pipeline import ExtractedVersion

logger = get_safe_logger("docintel.reading")
GENERAL = ("dokumen_umum", "unrecognized")
# Names this module invents from the page. They never count as schema evidence for automatic acceptance.
OPEN_PREFIXES = ("lain.", "tabel.")
MAX_FIELDS = 120  # per page; a page with more labelled values goes to a person
MAX_REPORTED_LINES = 40
PROTECTED = {"nik", "nomor_kk", "no_kk", "nomor_npwp", "npwp", "no_paspor", "no_kitap"}
IDENTIFIER = re.compile(r"\d{15,16}")
OpenReader = Callable[[PageInspectionResult, list[list[OCRWord]], str], list[tuple[str, str]]]


@dataclass
class Coverage:
    lines: int
    covered: int
    uncovered: list[list[OCRWord]]

    @property
    def ratio(self) -> float:
        return round(self.covered / self.lines, 3) if self.lines else 1.0


def _within(box: list[float], boxes: list[list[float]]) -> bool:
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    return any(b and b[0] - 1 <= cx <= b[2] + 1 and b[1] - 1 <= cy <= b[3] + 1 for b in boxes)


def page_coverage(page: PageInspectionResult, boxes: list[list[float]]) -> Coverage:
    rows = [band.words for band in group_words_into_rows(page.words)]
    rows = [row for row in rows if any(ch.isalnum() for w in row for ch in w.text)]
    uncovered = [row for row in rows if not any(_within(w.bbox, boxes) for w in row)]
    return Coverage(len(rows), len(rows) - len(uncovered), uncovered)


def evidence_boxes(document: ExtractedVersion, page_num: int) -> list[list[float]]:
    boxes = [item.bbox for item, _ in document.fields.values() if item.page_num == page_num and item.bbox]
    boxes += [row.bbox for row, _ in document.members if row.page_num == page_num and row.bbox]
    return boxes + list(document.consumed.get(page_num, []))


def _pairs(row: list[OCRWord], gap: float) -> list[tuple[str, str, list[OCRWord]]]:
    """(label, value, value words) for "Label: value" in one cell or "Label:" followed by a cell."""
    cells, found, i = _cells(row, gap), [], 0
    while i < len(cells):
        text = _text(cells[i]).strip()
        match = _KV.match(text)
        if match and re.search(r"[A-Za-z]", match["label"]):
            colon = next(k for k, w in enumerate(cells[i]) if ":" in w.text)
            tail = cells[i][colon].text.split(":", 1)[1]
            found.append((match["label"].strip(), match["value"].strip(),
                          ([cells[i][colon]] if tail.strip() else []) + cells[i][colon + 1:]))
            i += 1
        elif (text.endswith(":") and re.search(r"[A-Za-z]", text) and i + 1 < len(cells)
              and not _text(cells[i + 1]).strip().endswith(":")):
            found.append((text[:-1].strip(), _text(cells[i + 1]).strip(), cells[i + 1]))
            i += 2
        else:
            i += 1
    return found


def _tables(rows: list[list[OCRWord]], gap: float):
    """(header row, header cells, body rows): a digit-free header of 3+ cells over 2+ rows of 2+ cells."""
    i = 0
    while i < len(rows):
        head, text = _cells(rows[i], gap), _text(rows[i])
        if len(head) >= 3 and ":" not in text and not any(ch.isdigit() for ch in text):
            j = i + 1
            while j < len(rows) and len(_cells(rows[j], gap)) >= 2 and ":" not in _text(rows[j]):
                j += 1
            if j - i - 1 >= 2:
                yield rows[i], head, rows[i + 1:j]
                i = j
                continue
        i += 1


def _free(taken: dict, name: str) -> str:
    candidate, n = name, 1
    while candidate in taken:
        n += 1
        candidate = f"{name}_{n}"
    return candidate


def _rule_fields(rows: list[list[OCRWord]], every: list[list[OCRWord]], boxes: list[list[float]], kind: str,
                 gap: float, page_num: int, threshold: float,
                 first_table: int) -> tuple[list[ExtractedFieldCandidate], list[list[float]], int]:
    """Tables from unread lines; pairs from every line, since a two-column line counts as read once one
    column is. A pair whose value words sit in a reader's box was read already."""
    fields, read, tables = [], [], first_table
    if kind in GENERAL:
        used: set[int] = set()
        for header, head, body in _tables(rows, gap):
            tables += 1
            spans = column_spans([(min(w.bbox[0] for w in c) + max(w.bbox[2] for w in c)) / 2 for c in head])
            columns: dict[str, int] = {}
            for cell in head:
                columns[_free(columns, _slug(_text(cell)))] = len(columns)
            names = list(columns)
            read.append(_union_bbox(header))
            used.update(id(w) for w in header)
            for number, row in enumerate(body, 1):
                cells: dict[int, list[OCRWord]] = {}
                for word in row:
                    cells.setdefault(best_column(word.bbox, spans), []).append(word)
                for column, words in sorted(cells.items()):
                    words.sort(key=lambda w: w.bbox[0])
                    fields.append(_field(f"tabel.{tables}.{number}.{names[column]}", _text(words), words,
                                         page_num, threshold=threshold, sensitive=True))
                used.update(id(w) for w in row)
        every = [row for row in every if not any(id(w) in used for w in row)]
    for row in every:
        for label, value, words in _pairs(row, gap):
            if value and words and not any(_within(w.bbox, boxes) for w in words):
                fields.append(_field("lain." + _slug(label), value, words, page_num, threshold=threshold, sensitive=True))
    return fields, read, tables


def read_dynamic(document: ExtractedVersion, pages: list[PageInspectionResult], *, review_threshold: float,
                 target: float, open_reader: OpenReader | None = None, max_model_pages: int = 0,
                 cancelled: Callable[[], bool] = lambda: False) -> dict[str, dict]:
    """Add lain.* and tabel.* fields to the document and return the coverage of each page."""
    from app.structured.evidence import locate  # evidence imports the agent, which imports the pipeline

    report: dict[str, dict] = {}
    tables = calls = 0
    for page in pages:
        kind = document.page_types.get(page.page_num, document.classification.doc_type)
        if cancelled() or kind == "dilewati" or not page.words:
            continue
        boxes = evidence_boxes(document, page.page_num)
        before = page_coverage(page, boxes)
        gap = 2.0 * _estimate_char_width(page.words)
        every = [band.words for band in group_words_into_rows(page.words)]
        found, read, tables = _rule_fields(before.uncovered, every, boxes, kind, gap, page.page_num,
                                           review_threshold, tables)
        boxes += read
        # General columns such as total keep the general reader's own checks; their pairs stay lain.*.
        fixed = set() if kind in GENERAL else set(COLUMNS.get(kind, ())) - PROTECTED
        for item in found[:MAX_FIELDS]:
            boxes.append(item.bbox)
            name = item.field_name.removeprefix("lain.")
            if name in fixed:
                if name in document.fields and document.fields[name][0].field_value == item.field_value:
                    continue  # the fixed reader already has this value
                if name not in document.fields:
                    # A printed label of the type's own column fills that column; its validator never ran.
                    item.field_name, item.status = name, "perlu_verifikasi"
            item.field_name = _free(document.fields, item.field_name)
            item.schema_version = STRUCTURED_2
            document.fields[item.field_name] = (item, None)
        after = page_coverage(page, boxes)
        entry = {"before": before.ratio, "rules": min(len(found), MAX_FIELDS), "model": 0, "rejected": 0}
        if open_reader and after.uncovered and after.ratio < target and calls < max_model_pages:
            calls += 1
            try:
                proposals = open_reader(page, after.uncovered, kind)
            except Exception as exc:  # the model is optional; the page keeps what the rules read
                logger.warning("Open reading failed on page %s: %s", page.page_num, type(exc).__name__)
                proposals, entry["model_error"] = [], True
            unread = [_union_bbox(row) for row in after.uncovered]
            kept: list[list[float]] = []
            for label, value in proposals[:MAX_FIELDS]:
                # Identifiers come from the readers only, never from a model label.
                evidence = None if _slug(label) in PROTECTED or IDENTIFIER.search(value) else locate(page, value)
                if evidence is None or not _within(evidence.box, unread) or evidence.box in kept:
                    entry["rejected"] += 1
                    continue
                name = _free(document.fields, "lain." + _slug(label))
                document.fields[name] = (ExtractedFieldCandidate(
                    field_name=name, field_value=evidence.value, status="perlu_verifikasi",
                    confidence=evidence.score, page_num=page.page_num, bbox=evidence.box, is_sensitive=True,
                    schema_version=STRUCTURED_2, ocr_engine="qwen_open",
                ), None)
                kept.append(evidence.box)
            entry["model"] = len(kept)
            after = page_coverage(page, boxes + kept)
        if entry["model"]:
            document.status = "needs_review"
        entry.update(lines=after.lines, covered=after.covered, ratio=after.ratio,
                     uncovered=[_union_bbox(row) for row in after.uncovered][:MAX_REPORTED_LINES])
        report[str(page.page_num)] = entry
    return report
