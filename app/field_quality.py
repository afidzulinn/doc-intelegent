"""Measure extraction quality on a client's own documents from what reviewers changed.

Real documents have no answer key. The closest thing is the reviewer: every field a person checks
is a labelled example. This module turns review_history into the numbers a client asks for:

* of the values the system accepted on its own, how many did a reviewer have to change
  (the dangerous case, a wrong value that would otherwise have gone through);
* the Bayesian 95% lower credible bound under Beta(1 + correct, 1 + wrong), so a small sample
  such as 2/2 (lower bound 36.8%) cannot be mistaken for proven production reliability;
* separate counts for randomized audit checks (is_audit_sample=True) versus opportunistic fixes;
* version-pinned slices by (document_type, schema_version, ocr_engine) so rule updates do not mix
  with historical accuracy.

Only the first review of each active field counts: it is the one that judges the system's output.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
import math
from typing import Any

from sqlalchemy import text

from app.db import DatabaseManager
from app.security import Principal

AUTO_ACCEPTED = "ditemukan"
FLAGGED = "perlu_verifikasi"
MISSING = "tidak_ditemukan"


def _normalise(value: str | None) -> str:
    return " ".join((value or "").casefold().split())


def values_differ(old: str | None, new: str | None) -> bool:
    """True when a reviewer changed the value, ignoring case and spacing."""
    return _normalise(old) != _normalise(new)


def _beta_cdf_integers(x: float, a: int, b: int) -> float:
    """Exact regularized incomplete beta I_x(a, b) for positive integers a, b via Beta-Binomial duality."""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    n = a + b - 1
    log_x = math.log(x)
    log_1mx = math.log1p(-x)
    lg_n1 = math.lgamma(n + 1)
    log_terms = [
        lg_n1 - math.lgamma(k + 1) - math.lgamma(n - k + 1) + k * log_x + (n - k) * log_1mx
        for k in range(a, n + 1)
    ]
    max_lt = max(log_terms)
    return min(1.0, math.exp(max_lt) * sum(math.exp(lt - max_lt) for lt in log_terms))


def beta_lower_bound_95(successes: int, failures: int, alpha: float = 0.05) -> float | None:
    """Exact 100*(1-alpha)% one-sided lower credible bound under Beta(1 + successes, 1 + failures)."""
    if successes + failures <= 0:
        return None
    a = 1 + max(0, int(successes))
    b = 1 + max(0, int(failures))
    lo, hi = 0.0, 1.0
    for _ in range(52):
        mid = 0.5 * (lo + hi)
        if _beta_cdf_integers(mid, a, b) < alpha:
            lo = mid
        else:
            hi = mid
    return round(0.5 * (lo + hi), 4)


@dataclass(frozen=True)
class ReviewOutcome:
    document_type: str
    field_name: str
    old_status: str | None
    value_changed: bool
    schema_version: str | None = None
    ocr_engine: str | None = None
    is_audit_sample: bool = False


@dataclass
class _Tally:
    reviewed: int = 0
    auto_reviewed: int = 0
    auto_corrected: int = 0
    audit_auto_reviewed: int = 0
    audit_auto_corrected: int = 0
    flagged_reviewed: int = 0
    flagged_corrected: int = 0
    missing_filled: int = 0

    def add(self, outcome: ReviewOutcome) -> None:
        self.reviewed += 1
        if outcome.old_status == AUTO_ACCEPTED:
            self.auto_reviewed += 1
            self.auto_corrected += int(outcome.value_changed)
            if outcome.is_audit_sample:
                self.audit_auto_reviewed += 1
                self.audit_auto_corrected += int(outcome.value_changed)
        elif outcome.old_status == FLAGGED:
            self.flagged_reviewed += 1
            self.flagged_corrected += int(outcome.value_changed)
        elif outcome.old_status == MISSING:
            self.missing_filled += int(outcome.value_changed)

    def as_dict(self, auto_total: int) -> dict[str, Any]:
        auto_correct = self.auto_reviewed - self.auto_corrected
        audit_correct = self.audit_auto_reviewed - self.audit_auto_corrected
        denom_total = max(auto_total, self.auto_reviewed) if auto_total else 0
        return {
            "fields_reviewed": self.reviewed,
            "auto_accepted_total": denom_total,
            "auto_accepted_reviewed": self.auto_reviewed,
            "auto_accepted_corrected": self.auto_corrected,
            "auto_accepted_accuracy": _ratio(auto_correct, self.auto_reviewed),
            "auto_accepted_accuracy_lower_95": beta_lower_bound_95(auto_correct, self.auto_corrected),
            "audit_sample_reviewed": self.audit_auto_reviewed,
            "audit_sample_accuracy": _ratio(audit_correct, self.audit_auto_reviewed),
            "audit_sample_accuracy_lower_95": beta_lower_bound_95(audit_correct, self.audit_auto_corrected),
            "flagged_reviewed": self.flagged_reviewed,
            "flagged_corrected": self.flagged_corrected,
            "flagged_really_wrong_rate": _ratio(self.flagged_corrected, self.flagged_reviewed),
            "missing_filled_by_reviewer": self.missing_filled,
            "review_coverage_of_auto_accepted": _ratio(self.auto_reviewed, denom_total),
        }


def _ratio(part: int, whole: int) -> float | None:
    return round(part / whole, 4) if whole else None


def summarize(
    outcomes: list[ReviewOutcome],
    auto_totals: dict[str, int],
    version_auto_totals: dict[tuple[str, str, str], int] | None = None,
) -> dict[str, Any]:
    """Aggregate review outcomes per document type, per field, and per artifact version slice."""
    overall = _Tally()
    by_type: dict[str, _Tally] = defaultdict(_Tally)
    by_field: dict[tuple[str, str], _Tally] = defaultdict(_Tally)
    by_version: dict[tuple[str, str, str], _Tally] = defaultdict(_Tally)
    ver_totals = version_auto_totals or {}

    for outcome in outcomes:
        overall.add(outcome)
        by_type[outcome.document_type].add(outcome)
        by_field[(outcome.document_type, outcome.field_name)].add(outcome)
        v_key = (
            outcome.document_type,
            outcome.schema_version or "unversioned",
            outcome.ocr_engine or "unknown",
        )
        by_version[v_key].add(outcome)

    return {
        "overall": overall.as_dict(sum(auto_totals.values())),
        "by_document_type": [
            {"document_type": key, **tally.as_dict(auto_totals.get(key, 0))}
            for key, tally in sorted(by_type.items(), key=lambda item: -item[1].reviewed)
        ],
        "by_field": [
            {"document_type": doc_type, "field_name": name, **tally.as_dict(0)}
            for (doc_type, name), tally in sorted(
                by_field.items(), key=lambda item: (-item[1].auto_corrected, -item[1].reviewed)
            )
        ],
        "by_version": [
            {
                "document_type": doc_type,
                "schema_version": sver,
                "ocr_engine": oeng,
                **tally.as_dict(ver_totals.get((doc_type, sver, oeng), 0)),
            }
            for (doc_type, sver, oeng), tally in sorted(by_version.items(), key=lambda item: -item[1].reviewed)
        ],
    }


_DOCUMENT_TYPE_SQL = """
    CASE WHEN d.doc_type = 'sertifikat' THEN 'sertifikat:' || COALESCE(
        (SELECT t.field_value FROM extracted_fields t
         WHERE t.document_id = d.id AND t.is_active AND t.field_name = 'tipe_sertifikat' LIMIT 1),
        'umum')
    ELSE d.doc_type END
"""


def load_outcomes(
    db: DatabaseManager,
    principal: Principal,
    *,
    schema_version: str | None = None,
    audit_only: bool = False,
) -> tuple[list[ReviewOutcome], dict[str, int], dict[tuple[str, str, str], int]]:
    """First review of every active field the principal may see, plus auto-accepted totals."""
    params: dict[str, Any] = {}
    ver_clause_r = ""
    ver_clause_ef = ""
    if schema_version:
        params["sver"] = schema_version
        ver_clause_r = "AND COALESCE(r.schema_version, ef.schema_version, 'unversioned') = :sver"
        ver_clause_ef = "AND COALESCE(ef.schema_version, 'unversioned') = :sver"
    audit_clause = "AND r.is_audit_sample = true" if audit_only else ""

    with db.principal_session(principal) as s:
        rows = s.execute(
            text(
                f"""
                SELECT DISTINCT ON (r.target_id)
                  COALESCE(r.document_type_snapshot, {_DOCUMENT_TYPE_SQL}) AS document_type,
                  r.field_name,
                  r.old_status,
                  r.value_changed,
                  COALESCE(r.schema_version, ef.schema_version) AS schema_version,
                  COALESCE(r.ocr_engine, ef.ocr_engine) AS ocr_engine,
                  r.is_audit_sample
                FROM review_history r
                JOIN extracted_fields ef ON ef.id = r.target_id
                JOIN documents d ON d.id = r.document_id
                WHERE r.target_type = 'field'
                  AND r.old_status IS NOT NULL
                  AND ef.is_active = true
                  {ver_clause_r}
                  {audit_clause}
                ORDER BY r.target_id, r.created_at ASC
                """
            ),
            params,
        ).all()
        totals = s.execute(
            text(
                f"""
                SELECT
                  COALESCE(
                    (SELECT r2.document_type_snapshot FROM review_history r2
                     WHERE r2.target_id = ef.id AND r2.document_type_snapshot IS NOT NULL
                     ORDER BY r2.created_at ASC LIMIT 1),
                    {_DOCUMENT_TYPE_SQL}
                  ) AS document_type,
                  COALESCE(ef.schema_version, 'unversioned') AS schema_version,
                  COALESCE(ef.ocr_engine, 'unknown') AS ocr_engine,
                  count(*) AS n
                FROM extracted_fields ef
                JOIN documents d ON d.id = ef.document_id
                WHERE ef.is_active AND ef.field_value IS NOT NULL AND ef.field_name <> 'tipe_sertifikat'
                  AND (ef.status = 'ditemukan' AND ef.reviewed_by IS NULL
                       OR ef.id IN (SELECT target_id FROM review_history WHERE old_status = 'ditemukan'))
                  {ver_clause_ef}
                GROUP BY 1, 2, 3
                """
            ),
            params,
        ).all()

    outcomes = [
        ReviewOutcome(
            document_type=r.document_type,
            field_name=r.field_name,
            old_status=r.old_status,
            value_changed=bool(r.value_changed),
            schema_version=r.schema_version,
            ocr_engine=r.ocr_engine,
            is_audit_sample=bool(r.is_audit_sample),
        )
        for r in rows
    ]
    type_totals: dict[str, int] = defaultdict(int)
    version_totals: dict[tuple[str, str, str], int] = {}
    for r in totals:
        cnt = int(r.n)
        type_totals[r.document_type] += cnt
        version_totals[(r.document_type, r.schema_version, r.ocr_engine)] = cnt
    return outcomes, dict(type_totals), version_totals


def field_quality_report(
    db: DatabaseManager,
    principal: Principal,
    *,
    schema_version: str | None = None,
    audit_only: bool = False,
) -> dict[str, Any]:
    outcomes, auto_totals, version_totals = load_outcomes(
        db, principal, schema_version=schema_version, audit_only=audit_only
    )
    return summarize(outcomes, auto_totals, version_totals)
