"""Metric records, confidence intervals and the engineering targets.

Every score carries its numerator, denominator and sample size. A zero denominator gives None, shown
as N/A, never 0 or 1. Intervals: Wilson for independent document-level proportions, a percentile
bootstrap over documents for field, member and link counts, which are correlated inside a document.
"""

from __future__ import annotations

import math
import random
from collections.abc import Sequence
from dataclasses import asdict, dataclass

PASS, FAIL, INSUFFICIENT, NOT_EVALUATED = "PASS", "FAIL", "INSUFFICIENT_DATA", "NOT_EVALUATED"
BOOTSTRAP_REPS = 1000
BOOTSTRAP_SEED = 20261221
Z95 = 1.959963984540054


@dataclass
class Metric:
    name: str
    level: str
    definition: str
    numerator: float | None
    denominator: float | None
    score: float | None  # None = N/A
    sample_size: int  # documents (or source documents) the score rests on
    unit: str = "document"
    ci_low: float | None = None
    ci_high: float | None = None
    ci_method: str | None = None
    breakdown: str = "all"
    note: str = ""

    def as_dict(self) -> dict:
        return asdict(self)


def ratio(numerator: float, denominator: float) -> float | None:
    return None if not denominator else numerator / denominator


def wilson(successes: float, n: float, z: float = Z95) -> tuple[float | None, float | None]:
    if not n:
        return None, None
    p = successes / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return max(0.0, centre - half), min(1.0, centre + half)


def bootstrap(units: Sequence[tuple[float, float]], reps: int = BOOTSTRAP_REPS, seed: int = BOOTSTRAP_SEED,
              alpha: float = 0.05) -> tuple[float | None, float | None]:
    """Percentile interval of sum(num) / sum(den), resampling whole documents (clusters)."""
    units = [u for u in units if u[1] or u[0]]
    if len(units) < 2:
        return None, None
    rng = random.Random(seed)
    scores = []
    for _ in range(reps):
        sample = [units[rng.randrange(len(units))] for _ in units]
        den = sum(d for _, d in sample)
        if den:
            scores.append(sum(n for n, _ in sample) / den)
    if not scores:
        return None, None
    scores.sort()
    return scores[int(alpha / 2 * (len(scores) - 1))], scores[int((1 - alpha / 2) * (len(scores) - 1))]


def proportion(name: str, level: str, definition: str, numerator: float, denominator: float, sample_size: int, *,
               clusters: Sequence[tuple[float, float]] | None = None, unit: str = "document",
               breakdown: str = "all", note: str = "") -> Metric:
    """A rate with its interval. Pass per-document (num, den) pairs as clusters for correlated units."""
    score = ratio(numerator, denominator)
    low = high = method = None
    if score is not None:
        if clusters is not None:
            # A percentile bootstrap collapses to [p, p] when every document scores the same (all right or all
            # wrong). The interval is widened to Wilson at n = documents, the bound under full within-document
            # correlation, so a small sample never reads as certain.
            docs = sum(1 for u in clusters if u[1])
            bounds = [(lo, hi) for lo, hi in (bootstrap(clusters), wilson(score * docs, docs)) if lo is not None and hi is not None]
            if bounds:
                low, high = min(b[0] for b in bounds), max(b[1] for b in bounds)
            method = None if low is None else f"bootstrap over documents ({BOOTSTRAP_REPS} reps) widened to Wilson at n = documents"
        elif unit == "document" and float(denominator).is_integer():
            (low, high), method = wilson(numerator, denominator), "Wilson 95%"
    return Metric(name, level, definition, numerator, denominator, score, sample_size, unit, low, high, method, breakdown, note)


def value(name: str, level: str, definition: str, score: float | None, sample_size: int, *, unit: str = "document",
          breakdown: str = "all", note: str = "") -> Metric:
    """A non-ratio figure such as an error mean, a TEDS mean or a latency."""
    return Metric(name, level, definition, None, None, score, sample_size, unit, breakdown=breakdown, note=note)


def not_evaluated(name: str, level: str, definition: str, reason: str) -> Metric:
    return Metric(name, level, definition, None, None, None, 0, note=f"{NOT_EVALUATED}: {reason}")


# Configurable engineering objectives: targets, not results. metric name -> (operator, target).
TARGETS: dict[str, tuple[str, float]] = {
    "field_exact_match": (">=", 0.98),
    "nik_exact_match": (">=", 0.995),
    "nomor_kk_exact_match": (">=", 0.995),
    "member_count_accuracy": (">=", 0.99),
    "row_detection_f1": (">=", 0.99),
    "linking_f1": (">=", 0.999),
    "member_exact_match": (">=", 0.95),
    "document_exact_match": (">=", 0.90),
    "critical_false_acceptance_rate": ("<=", 0.001),
    "human_review_rate": ("<=", 0.10),
}


def judge(metric: Metric | None, operator: str, target: float) -> str:
    """PASS or FAIL only when the whole 95% interval is on one side of the target."""
    if metric is None or metric.score is None:
        return NOT_EVALUATED
    if metric.ci_low is None or metric.ci_high is None:
        return INSUFFICIENT
    if operator == ">=":
        return PASS if metric.ci_low >= target else FAIL if metric.ci_high < target else INSUFFICIENT
    return PASS if metric.ci_high <= target else FAIL if metric.ci_low > target else INSUFFICIENT


def judge_targets(metrics: dict[str, Metric], targets: dict[str, tuple[str, float]] | None = None) -> list[dict]:
    rows = []
    for name, (operator, target) in (targets or TARGETS).items():
        metric = metrics.get(name)
        rows.append({"metric": name, "operator": operator, "target": target,
                     "score": None if metric is None else metric.score,
                     "ci_low": None if metric is None else metric.ci_low,
                     "ci_high": None if metric is None else metric.ci_high,
                     "sample_size": 0 if metric is None else metric.sample_size,
                     "status": judge(metric, operator, target)})
    return rows
