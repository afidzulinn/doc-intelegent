"""Typed, non-generative second reads. The original value remains under human control."""
from __future__ import annotations

import re

from app.agentic.normalization import parse_amount, parse_date
from app.extractors import ExtractedFieldCandidate, normalize_npwp_number

# Routing heuristic only, matching the default review threshold of the baseline.
RETRY_THRESHOLD = 0.82

FIELDS_BY_TYPE = {
    "dokumen_umum": ("total", "jatuh_tempo", "tenor", "tanggal_dokumen", "nomor_dokumen"),
    "ktp": ("tanggal_lahir",),
    "npwp": ("nomor_npwp", "tanggal_terdaftar"),
    "sertifikat": ("nomor_sertifikat", "tanggal_terbit"),
}


def validated(field: str, raw: str | None) -> str | None:
    """Check the entire crop. No substitutions, partial numbers or model-score comparisons."""
    value = " ".join((raw or "").split())
    if not value or len(value) > 100:
        return None
    if field == "nomor_npwp":
        if not re.fullmatch(r"[0-9. -]+", value) or len(re.sub(r"\D", "", value)) not in (15, 16):
            return None
        normalized, valid = normalize_npwp_number(value)
        return normalized if valid else None
    if re.search(r"\d{15}", value):
        return None
    if field == "total":
        return value if parse_amount(value) else None
    if field == "tenor":
        return value if re.fullmatch(r"[1-9]\d{0,3} (?:hari|bulan|tahun|days?|months?|years?)", value, re.I) else None
    if field in ("nomor_dokumen", "nomor_sertifikat"):
        if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9./_-]{2,63}", value) and re.search(r"\d", value):
            return value
    if field in ("tanggal_lahir", "tanggal_terbit", "tanggal_terdaftar", "tanggal_dokumen", "jatuh_tempo"):
        return parse_date(value)
    return None


def validate_crop(name: str, raw: str) -> str | None:
    result = validated(name, raw)
    if result is not None or name not in FIELDS_BY_TYPE["dokumen_umum"]:
        return result
    from app.structured.general import labelled_value
    return validated(name, labelled_value(name, raw))


def needs_retry(item: ExtractedFieldCandidate) -> bool:
    # Verification alone is not a reason to pay for OCR on every well-formed field.
    return item.status == "perlu_verifikasi" and bool(item.bbox) and (
        item.confidence is None or item.confidence < RETRY_THRESHOLD or validated(item.field_name, item.field_value) is None
    )
