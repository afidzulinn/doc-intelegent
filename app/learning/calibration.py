"""CPU-only model comparison. Nothing from this module is loaded by the live policy."""

from __future__ import annotations

from collections.abc import Callable

import numpy as np

from app.learning.feedback import FEATURE_VERSION, VerifiedField

Predictor = Callable[[np.ndarray], np.ndarray]


def reliability(predicted: np.ndarray, correct: np.ndarray, bins: int = 10) -> dict:
    if len(correct) != len(predicted) or bins < 1 or not np.isin(correct, [0, 1]).all():
        raise ValueError("Invalid labels or bins")
    if not np.all((predicted >= 0) & (predicted <= 1)):
        raise ValueError("Invalid probabilities")
    if not len(predicted):
        return {"brier": None, "ece": None, "buckets": []}
    index = np.minimum((predicted * bins).astype(int), bins - 1)
    buckets, ece = [], 0.0
    for i in range(bins):
        mask = index == i
        if not mask.any():
            continue
        p, actual, n = float(predicted[mask].mean()), float(correct[mask].mean()), int(mask.sum())
        buckets.append({"bin": i, "count": n, "predicted": p, "actual": actual, "error_rate": 1 - actual})
        ece += n * abs(p - actual)
    return {"brier": float(np.mean((predicted - correct) ** 2)), "ece": ece / len(correct), "buckets": buckets}


def _logistic(x: np.ndarray, y: np.ndarray) -> Predictor:
    def design(a):
        return np.column_stack((np.ones(len(a)), a))

    def sigmoid(a):
        return 1 / (1 + np.exp(-np.clip(a, -35, 35)))

    matrix = design(x)
    weights = np.zeros(2)
    penalty = np.diag([1e-6, 0.01])
    for _ in range(50):
        p = sigmoid(matrix @ weights)
        h = matrix.T @ (matrix * (p * (1 - p))[:, None]) + penalty
        step = np.linalg.solve(h, matrix.T @ (p - y) + penalty @ weights)
        weights -= step
        if np.linalg.norm(step) < 1e-8:
            break
    return lambda values: sigmoid(design(values) @ weights)


def _isotonic(x: np.ndarray, y: np.ndarray) -> Predictor:
    # Pool adjacent violators after grouping ties. Step function at observed scores.
    scores, inverse = np.unique(x, return_inverse=True)
    blocks = []
    for high, hits, n in zip(scores, np.bincount(inverse, weights=y), np.bincount(inverse)):
        while blocks and blocks[-1][1] / blocks[-1][2] > hits / n:
            _, previous, size = blocks.pop()
            hits += previous
            n += size
        blocks.append((high, hits, n))
    ends = np.array([b[0] for b in blocks])
    rates = np.array([hits / size for _, hits, size in blocks])
    return lambda values: rates[np.minimum(np.searchsorted(ends, values), len(rates) - 1)]


def evaluate_calibration(rows: list[VerifiedField], *, min_groups: int = 30) -> dict:
    if len({(r.tenant, r.engine) for r in rows}) > 1 or any(not 0 <= r.score <= 1 for r in rows):
        raise ValueError("Evaluate one tenant and OCR engine with valid scores at a time")
    # Reviewed failures are selected by policy. Use independently audited rows for evaluation.
    split = {key: [r for r in rows if r.split == key and (key == "train" or r.audit)]
             for key in ("train", "validation", "test")}
    groups = {key: len({r.source_group for r in values}) for key, values in split.items()}
    report = {"feature_version": FEATURE_VERSION, "groups": groups, "status": "insufficient_data",
              "validation": None, "held_out": None, "selected": None}
    if min(groups.values()) < min_groups or len({r.correct for r in split["train"]}) != 2:
        return report

    def arrays(key):
        return (np.array([r.score for r in split[key]]), np.array([r.correct for r in split[key]], dtype=float))

    train = arrays("train")
    models = {"logistic": _logistic(*train), "isotonic": _isotonic(*train)}
    x, y = arrays("validation")
    validation = {name: reliability(fn(x), y) for name, fn in models.items()}
    selected = min(validation, key=lambda name: validation[name]["brier"])
    x, y = arrays("test")
    return {**report, "status": "offline_only", "validation": validation, "selected": selected,
            "held_out": reliability(models[selected](x), y)}
