"""Turning per-document rows into the table by sample size. Pure functions."""

from __future__ import annotations

import statistics
from collections import Counter
from typing import Any

SAMPLE_SIZES = (3, 5, 7, 10, 15, 20, 30, 40, 50, 60, 80, 100, 150, 200, 300, 500, 1000)
EVERY_SIZE_UP_TO = 12
EXAMPLES_PER_KIND = 2
RIGHT = ("terbaca", "benar_otomatis")


def sizes_for(count: int) -> tuple[int, ...]:
    """Every size for a handful of documents, the usual steps for more; the full count is always the last."""
    if count <= EVERY_SIZE_UP_TO:
        return tuple(range(1, count + 1))
    return tuple(size for size in SAMPLE_SIZES if size < count) + (count,)


def _totals(rows: list[dict[str, Any]]) -> dict[str, Any]:
    outcomes: Counter[str] = Counter()
    counts: Counter[str] = Counter()
    for row in rows:
        outcomes.update(row["outcomes"])
        counts.update(row.get("counts", {}))
    seconds = sum(row["seconds"] for row in rows)
    totals: dict[str, Any] = {
        "ms_per_document": round(1000 * seconds / len(rows)),
        "ms_median_per_document": round(1000 * statistics.median(row["seconds"] for row in rows)),
        "values": sum(outcomes.values()),
        **dict(outcomes),
    }
    if counts:
        totals["counts"] = dict(counts)
    if counts.get("halaman"):
        totals["ms_per_page"] = round(1000 * seconds / counts["halaman"])
    return totals


def by_sample_size(rows: list[dict[str, Any]], sizes: tuple[int, ...] | None = None) -> list[dict[str, Any]]:
    """For the first n documents: how long they took together and how their values turned out.

    The documents are read one after another, so the time for n is the time the first n took.
    """
    table = []
    for size in sizes or sizes_for(len(rows)):
        if size > len(rows):
            break
        first = rows[:size]
        table.append({
            "documents": size,
            "kinds": dict(Counter(row["kind"] for row in first)),
            "seconds_total": round(sum(row["seconds"] for row in first), 1),
            **_totals(first),
        })
    return table


def by_kind(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    table: dict[str, dict[str, Any]] = {}
    for kind in sorted({row["kind"] for row in rows}):
        of_kind = [row for row in rows if row["kind"] == kind]
        table[kind] = {"documents": len(of_kind), "ms_slowest": round(1000 * max(row["seconds"] for row in of_kind)), **_totals(of_kind)}
    return table


def examples(rows: list[dict[str, Any]], per_kind: int = EXAMPLES_PER_KIND) -> list[dict[str, Any]]:
    """A few documents with their values side by side: per kind, one without a miss and the first with one.

    Rows of private documents carry no values and are never shown.
    """
    shown: list[dict[str, Any]] = []
    showable = [row for row in rows if row.get("values")]
    for kind in sorted({row["kind"] for row in showable}):
        of_kind = [row for row in showable if row["kind"] == kind]
        clean = [row for row in of_kind if _all_right(row)][:1]
        missed = [row for row in of_kind if not _all_right(row)][: per_kind - len(clean)]
        shown += [{key: row[key] for key in ("name", "kind", "seconds", "values")} for row in clean + missed]
    return shown


def _all_right(row: dict[str, Any]) -> bool:
    return all(value["outcome"] in RIGHT for value in row["values"])
