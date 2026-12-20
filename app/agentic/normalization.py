"""Locale-safe canonical candidates. Instances contain protected data and never enter the graph."""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.agentic.language import ALIAS_VERSION, Language, identify_label
from app.canonical.models import CanonicalPage
from app.document_reading import extract_generic_pairs
from app.extractors import is_valid_indonesian_nik_format

_MONTHS = {
    name: num
    for names in (
        "januari februari maret april mei juni juli agustus september oktober november desember",
        "january february march april may june july august september october november december",
    )
    for num, name in enumerate(names.split(), 1)
}


def parse_date(raw: str, locale: Language = "unknown") -> str | None:
    text = " ".join(raw.lower().replace(",", " ").split())
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
            return date.fromisoformat(text).isoformat()
        match = re.fullmatch(r"(\d{1,2})([/.-])(\d{1,2})\2(\d{4})", text)
        if match:
            day, month, year = map(int, match.group(1, 3, 4))
            if day != month and max(day, month) <= 12 and locale != "id":
                return None  # English does not uniquely identify US or UK order.
            if month > 12 and locale != "id":
                day, month = month, day
        else:
            a, b, y = text.split()
            if a in _MONTHS:
                a, b = b, a
            day, month, year = int(a), _MONTHS[b], int(y)
            if len(y) != 4 or not y.isdecimal() or not a.isdecimal():
                return None
        return date(year, month, day).isoformat()
    except (KeyError, ValueError, OverflowError):
        return None


def parse_amount(raw: str) -> tuple[Decimal, str | None] | None:
    text = raw.strip().upper()
    negative = text.startswith("(") and text.endswith(")")
    if negative:
        text = text[1:-1].strip()
    match = re.fullmatch(r"(-?)\s*(RP\.?|IDR|USD|EUR|SGD|GBP)?\s*(-?)\s*([0-9][0-9.,]{0,79})", text)
    if not match:
        return None
    left, currency, right, digits = match.groups()
    if sum(map(bool, (negative, left, right))) > 1:
        return None
    if currency in ("RP", "RP."):
        currency = "IDR"
    # Validate grouping before removing separators. One separator + three digits is ambiguous.
    if re.fullmatch(r"[0-9]+", digits):
        number = digits
    elif re.fullmatch(r"[0-9]+[.,][0-9]{1,2}", digits):
        number = digits.replace(",", ".")
    elif re.fullmatch(r"[0-9]{1,3}(?:\.[0-9]{3})+(?:,[0-9]{1,2})?", digits) and digits.count(".") + digits.count(",") > 1:
        number = digits.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"[0-9]{1,3}(?:,[0-9]{3})+(?:\.[0-9]{1,2})?", digits) and digits.count(",") + digits.count(".") > 1:
        number = digits.replace(",", "")
    else:
        return None
    return Decimal(("-" if negative or left or right else "") + number), currency


class ProtectedCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    schema_version: str = ALIAS_VERSION
    field_name: str
    label: str
    raw: str = Field(repr=False)
    normalized: str | None = Field(repr=False)
    currency: str | None = None
    language: Language
    page: int
    bbox: list[float] | None
    original_bbox: list[float] | None = None
    source: Literal["label", "region", "alternative", "visual", "structured"] = "label"
    status: Literal["extracted", "ambiguous", "requires_review", "conflicting"]
    score: float | None = Field(None, ge=0, le=1, allow_inf_nan=False)
    attempt: int | None = Field(None, ge=1)


def canonical_fields(page: CanonicalPage) -> list[ProtectedCandidate]:
    fields = []
    boxes = [(" ".join(line.text.split()), line.bbox.as_list()) for line in page.lines]
    for pair in extract_generic_pairs(page.full_text, page_num=page.page_num):
        match = identify_label(pair["label"])
        if not match:
            continue
        name, lang, fuzzy = match
        value = pair["value"]
        if pair["label"].casefold() == "jumlah" and re.fullmatch(
            r"[0-9.,]+\s*(?:ton|kg|mt|liter|unit|pcs|m2|m3)", value, re.IGNORECASE
        ):
            # A physical quantity must keep its unit, even if the label could also denote money.
            name = "quantity"
        normalized, currency = value, None
        if name in ("date_of_birth", "expiry_date", "issue_date"):
            normalized = parse_date(value)
        elif name == "amount":
            result = parse_amount(value)
            normalized = str(result[0]) if result else None
            currency = result[1] if result else None
        elif name == "nik" and not is_valid_indonesian_nik_format(value):
            normalized = None
        matching = [box for line, box in boxes if line.endswith(value) and line.startswith(pair["label"])]
        bbox = matching[0] if len(matching) == 1 else None
        fields.append(ProtectedCandidate(
            field_name=name, label=pair["label"], raw=value, normalized=normalized,
            currency=currency, language=lang, page=page.page_num, bbox=bbox,
            status="ambiguous" if normalized is None else "requires_review" if fuzzy or not bbox else "extracted",
        ))
    for item in fields:
        if any(other.field_name == item.field_name and (other.normalized, other.currency) !=
               (item.normalized, item.currency) for other in fields):
            item.status = "conflicting"
    return fields
