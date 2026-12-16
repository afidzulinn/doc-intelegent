"""Only aggregate counts and timings leave the paired experiment."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from rapidfuzz.distance import Levenshtein


def ratio(num: int, denom: int) -> float | None:
    return round(num / denom, 6) if denom else None


def transcription(reference: str | None, predicted: str) -> dict:
    if not reference or not reference.strip():
        return {"cer": None, "wer": None, "exact": None}
    words = reference.split()
    return {"cer": ratio(Levenshtein.distance(reference, predicted), len(reference)),
            "wer": ratio(Levenshtein.distance(words, predicted.split()), len(words)),
            "exact": reference == predicted}


@dataclass
class Measurement:
    group: int
    language: str
    detected: str | None
    pages: int
    fields: int
    right: int
    found: int
    accepted: bool
    actions: int
    recovered: int
    verified_gain: int
    regression: int
    repeats: int
    elapsed_ms: float
    additional_ms: float


def aggregate(rows: list[Measurement]) -> dict:
    fields = sum(r.fields for r in rows)
    right = sum(r.right for r in rows)
    found = sum(r.found for r in rows)
    exact = sum(r.right == r.fields for r in rows)
    auto = sum(r.accepted for r in rows)
    wrong = sum(r.accepted and r.right < r.fields for r in rows)
    attempted = sum(r.actions > 0 for r in rows)
    elapsed = [r.elapsed_ms for r in rows]
    identified = [r for r in rows if r.detected is not None and r.language != "unlabelled"]
    n = len(rows)
    return {
        "documents": n, "pages": sum(r.pages for r in rows), "groups": len({r.group for r in rows}),
        "fields": fields, "correct_fields": right, "normalized_exact": ratio(right, fields),
        "slot_precision": ratio(right, found), "slot_recall": ratio(right, fields),
        "slot_f1": ratio(2 * right, found + fields), "completeness": ratio(found, fields),
        "document_exact": ratio(exact, n), "accepted": auto, "coverage": ratio(auto, n),
        "false_acceptance": ratio(wrong, auto), "incorrect_accepted": wrong, "review": n - auto,
        "detected_correct": sum(r.detected == r.language for r in identified) if identified else None,
        "language_accuracy": ratio(sum(r.detected == r.language for r in identified), len(identified)),
        "actions": sum(r.actions for r in rows), "attempted": attempted,
        "repeated_actions": sum(r.repeats for r in rows), "candidates": sum(r.recovered for r in rows),
        "verified_candidate_gain": sum(r.verified_gain for r in rows),
        "regression": sum(r.regression for r in rows),
        "p50_ms": round(float(np.percentile(elapsed, 50)), 2), "p95_ms": round(float(np.percentile(elapsed, 95)), 2),
        "p99_ms": round(float(np.percentile(elapsed, 99)), 2),
        "mean_added_ms": round(sum(r.additional_ms for r in rows) / n, 2),
        "total_ms": round(sum(elapsed), 2),
    }
