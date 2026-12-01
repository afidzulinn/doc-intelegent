"""Comparing what was read with the answer key. Pure functions, no models and no database.

Two questions are scored apart:
- did the reader get the characters right (the value appears in the text it produced), and
- did the application end up with the right value in the right field, and did it accept that value
  on its own or hold it for a person to check.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any

from scripts.reading_benchmark.samples import LabelledDocument, TruthValue

READ = "terbaca"
NOT_READ = "tidak_terbaca"
CORRECT_ACCEPTED = "benar_otomatis"
CORRECT_HELD = "benar_dicek"
WRONG_ACCEPTED = "salah_lolos"
HELD = "tertahan"
ACCEPTED_STATUS = "ditemukan"
LONG_DIGIT_RUN = re.compile(r"\d{10,}")


@dataclass(frozen=True)
class ValueResult:
    field: str
    expected: str
    got: str | None
    outcome: str

    def as_dict(self) -> dict[str, Any]:
        return {"field": self.field, "expected": self.expected, "got": self.got, "outcome": self.outcome}


@dataclass
class ApplicationReading:
    """What the application stored for one document."""

    status: str
    fields: dict[str, tuple[str | None, str]] = field(default_factory=dict)  # name -> (value, status)
    rows: list[dict[str, Any]] = field(default_factory=list)  # family-card rows


def squeezed(value: str | None) -> str:
    return " ".join((value or "").casefold().split())


def characters(value: str | None) -> str:
    """Letters and digits only: spacing and punctuation are not what a character reader is judged on."""
    return "".join(ch for ch in (value or "").casefold() if ch.isalnum())


def mask_identity_numbers(value: str | None) -> str | None:
    """Benchmark files never carry a full identity number, even a made-up one."""
    if value is None:
        return None
    return LONG_DIGIT_RUN.sub(lambda m: m.group()[:6] + "*" * (len(m.group()) - 10) + m.group()[-4:], value)


def _field_label(value: TruthValue) -> str:
    return f"baris {value.row}: {value.field}" if value.row is not None else value.field


def _closeness(target: str, line: str) -> float:
    """How closely some stretch of `line` as long as `target` matches it; a long line is not penalised for its length."""
    if len(line) <= len(target):
        return SequenceMatcher(None, target, line, autojunk=False).ratio()
    return max(SequenceMatcher(None, target, line[i : i + len(target)], autojunk=False).ratio() for i in range(len(line) - len(target) + 1))


def _nearest_line(text: str, wanted: str) -> str | None:
    """The line of the reader's output that looks most like the value it missed."""
    target = characters(wanted)
    best, best_score = None, 0.0
    for line in text.splitlines():
        score = _closeness(target, characters(line))
        if score > best_score:
            best, best_score = line.strip(), score
    return best[:80] if best and best_score >= 0.5 else None


def score_text(document: LabelledDocument, text: str) -> list[ValueResult]:
    """Per printed value: do its characters appear in the text the reader produced?"""
    haystack = characters(text)
    results = []
    for value in document.values:
        if value.printed is None:
            continue
        found = characters(value.printed) in haystack
        got = value.printed if found else _nearest_line(text, value.printed)
        results.append(ValueResult(_field_label(value), mask_identity_numbers(value.printed), mask_identity_numbers(got), READ if found else NOT_READ))
    return results


def _outcome(correct: bool, accepted: bool) -> str:
    if correct:
        return CORRECT_ACCEPTED if accepted else CORRECT_HELD
    return WRONG_ACCEPTED if accepted else HELD


def _score_fields(document: LabelledDocument, reading: ApplicationReading) -> list[ValueResult]:
    results = []
    for value in document.values:
        got, status = reading.fields.get(value.field, (None, "tidak_ditemukan"))
        outcome = _outcome(squeezed(got) == squeezed(value.expected), status == ACCEPTED_STATUS)
        results.append(ValueResult(value.field, mask_identity_numbers(value.expected), mask_identity_numbers(got), outcome))
    return results


def _match_rows(document: LabelledDocument, rows: list[dict[str, Any]]) -> dict[int, dict[str, Any]]:
    """Pair each expected family member with a stored row: by NIK first, then by position for the rest."""
    wanted = {value.row: value.expected for value in document.values if value.field == "nik"}
    by_nik = {squeezed(row.get("nik")): row for row in rows if row.get("nik")}
    matched = {row_no: by_nik[squeezed(nik)] for row_no, nik in wanted.items() if squeezed(nik) in by_nik}
    used = {id(row) for row in matched.values()}
    spare = {row.get("row_index"): row for row in rows if id(row) not in used}
    matched.update({row_no: spare[row_no] for row_no in wanted if row_no not in matched and row_no in spare})
    return matched


def _score_rows(document: LabelledDocument, reading: ApplicationReading) -> list[ValueResult]:
    matched = _match_rows(document, reading.rows)
    results = []
    for value in document.values:
        row = matched.get(value.row)
        got = row.get(value.field) if row else None
        # A member that is missing altogether passes unnoticed only when nobody is asked to look at the document
        accepted = row.get("status") == ACCEPTED_STATUS if row else reading.status == "ready"
        outcome = _outcome(squeezed(got) == squeezed(value.expected), accepted)
        results.append(ValueResult(_field_label(value), mask_identity_numbers(value.expected), mask_identity_numbers(got), outcome))
    return results


def score_application(document: LabelledDocument, reading: ApplicationReading) -> list[ValueResult]:
    """Per value: right or wrong, and accepted by the application or held for a person."""
    return _score_rows(document, reading) if document.kind == "kk" else _score_fields(document, reading)
