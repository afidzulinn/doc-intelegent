"""Read the numbered member tables of a Kartu Keluarga: every column, both tables, joined by "No".

A KK prints a numbering row under each table header: (1) .. (9) in the first table and (10) .. (17)
in the second. Column n is MEMBER_COLUMNS[n - 1]. Each data row starts with its row number, which is
the same in both tables, so a member's columns 10 to 17 are found by that number. A word goes to the
column whose span overlaps it most. Text never crosses a grid line, so the border between two column
labels is the middle of the widest stretch no data word covers that ends before the right label. Labels
sit in the middle of their column and text starts at its left, so the halfway point between labels would
push short text in a wide column into an empty narrow neighbour.

Values only fill columns the earlier readers left empty. A row they did not find at all is added for
review. Nothing is guessed: "-" and blank cells stay empty.
"""
from __future__ import annotations

import re

from app.canonical.tables import group_words_into_rows
from app.extractors import (
    AMBIGUOUS_CHAR_MAP, KKMemberCandidate, _normalize_date_iso, _union_bbox, is_valid_indonesian_nik_format,
    nik_matches_birthdate,
)
from app.ocr import OCRWord, PageInspectionResult
from app.structured.v1 import MEMBER_COLUMNS

_COLUMN_NUMBER = re.compile(r"^(?:\((\d{1,2})\)?|(\d{1,2})\))$")
_ROW_NUMBER = re.compile(r"^(\d{1,2})[.)]?(?:\s+(.+))?$")
_DATES = ("tanggal_lahir", "tanggal_perkawinan")
NOTE = "Kolom bernomor dibaca per baris No dari tabel anggota"


def _center(word: OCRWord) -> float:
    return (word.bbox[0] + word.bbox[2]) / 2


def _numbering(row: list[OCRWord]) -> dict[int, float]:
    found = {}
    for word in row:
        match = _COLUMN_NUMBER.match(word.text.strip())
        if match:
            found[int(match[1] or match[2])] = _center(word)
    return found if len(found) >= 3 and len(found) * 2 >= len(row) else {}


def column_spans(centers: list[float]) -> list[tuple[float, float]]:
    """Each column reaches halfway to its neighbours; the outer columns are open-ended."""
    bounds = [float("-inf")] + [(a + b) / 2 for a, b in zip(centers, centers[1:])] + [float("inf")]
    return list(zip(bounds, bounds[1:]))


def column_bounds(centers: list[float], words: list[OCRWord]) -> list[tuple[float, float]]:
    """Spans whose borders sit in the widest empty stretch between neighbouring labels."""
    covered = sorted((w.bbox[0], w.bbox[2]) for w in words)
    borders = []
    for left, right in zip(centers, centers[1:]):
        gaps, x = [], left
        for lo, hi in covered:
            if hi <= x:
                continue
            if lo >= right:
                break
            if lo > x:
                gaps.append((x, lo))
            x = max(x, hi)
        if x < right:
            gaps.append((x, right))
        # Text starts at a column's left edge, so a stretch reaching the next label lies inside that column,
        # after its short text. A border sits there only when that column is empty.
        inner = [g for g in gaps if g[1] < right] or gaps
        lo, hi = max(inner, key=lambda g: g[1] - g[0]) if inner else (left, right)
        borders.append((lo + hi) / 2)
    edges = [float("-inf"), *borders, float("inf")]
    return list(zip(edges, edges[1:]))


def best_column(box: list[float], spans: list[tuple[float, float]]) -> int:
    overlaps = [min(box[2], hi) - max(box[0], lo) for lo, hi in spans]
    return max(range(len(spans)), key=overlaps.__getitem__)


def _row_number(row: list[OCRWord], first_center: float) -> tuple[int, list[OCRWord]] | None:
    """The row number is the leftmost word, left of the first column label. OCR may join it to the name."""
    lead = min(row, key=lambda w: w.bbox[0])
    match = _ROW_NUMBER.match(lead.text.strip())
    if not match or lead.bbox[2] >= first_center:
        return None
    rest = [w for w in row if w is not lead]
    if match[2]:
        rest.append(OCRWord(match[2], lead.bbox, lead.confidence))
    return int(match[1]), rest


def _value(name: str, words: list[OCRWord]) -> str | None:
    text = " ".join(w.text for w in sorted(words, key=lambda w: w.bbox[0])).strip()
    if not any(ch.isalnum() for ch in text):  # "-" of an empty row, which OCR may read as "•", "=" or "."
        return None
    if name == "nik":
        digits = text.translate(AMBIGUOUS_CHAR_MAP).replace(" ", "")
        return digits if len(digits) == 16 and digits.isdigit() and is_valid_indonesian_nik_format(digits) else None
    if name in _DATES:
        return _normalize_date_iso(text) or text
    if name == "jenis_kelamin":
        up = text.upper()
        return "PEREMPUAN" if "PEREMPUAN" in up else "LAKI-LAKI" if "LAKI" in up else text
    return text


def _read_tables(page: PageInspectionResult) -> tuple[dict[int, dict], list[list[float]]]:
    """Row number -> {column: value, "_words": [...], "_box": first row box} for every numbered table."""
    rows = [band.words for band in group_words_into_rows(page.words)]
    table: dict[int, dict] = {}
    boxes: list[list[float]] = []
    for index, row in enumerate(rows):
        numbers = _numbering(row)
        if not numbers:
            continue
        order = sorted(numbers, key=numbers.get)
        boxes.append(_union_bbox(row))
        body: list[tuple[int, list[OCRWord], list[OCRWord]]] = []
        current = None
        for position in range(index + 1, len(rows)):
            candidate = rows[position]
            parsed = _row_number(candidate, numbers[order[0]])
            if parsed is None:
                following = rows[position + 1] if position + 1 < len(rows) else None
                if current is None or not following or _row_number(following, numbers[order[0]]) is None:
                    break
                words = candidate  # a wrapped cell between two numbered rows belongs to the row above
            else:
                current, words = parsed
            body.append((current, words, candidate))
        spans = column_bounds([numbers[n] for n in order], [w for _, words, _ in body for w in words])
        table_id = "A" if min(order) <= 9 else "B"
        for current, words, candidate in body:
            entry = table.setdefault(current, {"_words": [], "_box": _union_bbox(candidate)})
            entry["_words"].extend(words)
            source = entry.setdefault("_sources", {}).setdefault(table_id, {"table": table_id, "page": page.page_num, "rows": [],
                                                                     "cells": {}})
            source["rows"].extend(candidate)
            for word in words:
                number = order[best_column(word.bbox, spans)]
                if 1 <= number <= len(MEMBER_COLUMNS):
                    entry.setdefault("_" + MEMBER_COLUMNS[number - 1], []).append(word)
                    source["cells"].setdefault(MEMBER_COLUMNS[number - 1], []).append(word)
            for name in MEMBER_COLUMNS:
                if "_" + name in entry:
                    value = _value(name, entry["_" + name])
                    if value is not None:
                        entry[name] = value
            boxes.append(_union_bbox(candidate))
    return table, boxes


def _provenance(row: dict) -> list[dict]:
    """Which printed table row each part of a member came from, for review and evaluation."""
    return [{"table": s["table"], "page": s["page"], "box": _union_bbox(s["rows"]),
             "cells": {name: _union_bbox(words) for name, words in s["cells"].items()}}
            for s in row.get("_sources", {}).values()]


def read_kk_table(page: PageInspectionResult, members: list[KKMemberCandidate], *,
                  review_threshold: float) -> tuple[list[KKMemberCandidate], list[list[float]]]:
    """Fill empty member columns from the numbered tables. Returns the members and the rows read."""
    table, boxes = _read_tables(page)
    if not table:
        return members, []
    members = list(members)
    on_page = sorted((m for m in members if m.page_num == page.page_num), key=lambda m: m.bbox[1] if m.bbox else 0)
    by_nik = {m.nik: m for m in on_page if m.nik}
    rows = [(number, row) for number, row in sorted(table.items()) if any(c in row for c in MEMBER_COLUMNS)]
    same_order = len(rows) == len(on_page)
    for position, (number, row) in enumerate(rows):
        words = row["_words"]
        confidence = round(sum(w.confidence for w in words) / len(words), 4) if words else 0.0
        target = by_nik.get(row.get("nik")) or (on_page[position] if same_order and not row.get("nik") else None)
        if target is None:
            if not (row.get("nik") or row.get("nama_lengkap")):
                continue
            values = {name: row.get(name) for name in MEMBER_COLUMNS}
            members.append(KKMemberCandidate(
                row_index=number, **values,
                row_valid=bool(values["nik"] and nik_matches_birthdate(values["nik"], values["tanggal_lahir"])),
                status="perlu_verifikasi", confidence=confidence, page_num=page.page_num, bbox=row["_box"],
                validation_notes=NOTE, source_rows=_provenance(row),
            ))
            continue
        target.source_rows.extend(_provenance(row))
        changed = False
        for name in MEMBER_COLUMNS:
            if row.get(name) and not getattr(target, name):
                setattr(target, name, row[name])
                changed = True
        if changed:
            target.validation_notes = "; ".join(filter(None, (target.validation_notes, NOTE)))
            if confidence < review_threshold:
                target.status = "perlu_verifikasi"
    return members, boxes
