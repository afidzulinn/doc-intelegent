"""Read the schema-specific fields of a certificate from OCR words.

app/extractors.py reads the four fields every certificate has. Once app/certificate_schemas.py has
named the certificate type, this module reads the remaining fields of that type, checks their
format, enforces the required ones, and compares dates that must be in order.

Nothing here approves a value on its own: a value is `ditemukan` only when it was read from a
labelled line with enough OCR confidence and its format is valid. Anything inferred, malformed, or
required but missing goes to `perlu_verifikasi` so a person confirms it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.certificate_schemas import BASE_FIELDS, CertificateSchema, FieldSpec
from app.extractors import ExtractedFieldCandidate, _normalize_date_iso, _union_bbox, fix_acronym_l, has_glued_words, label_pattern
import numpy as np

from app.ocr import OCRWord, reocr_field_crop

_CURRENCY_RE = re.compile(r"(?<![A-Z])(USD|US\$|IDR|RP\.?|EUR|SGD|JPY|CNY|AUD|MYR|GBP)(?![A-Z])")
_CURRENCY_ALIASES = {"RP": "IDR", "RP.": "IDR", "US$": "USD"}
_AREA_RE = re.compile(r"(\d[\d.,]*)\s*(M2|M²|METER PERSEGI|HEKTAR|HA)(?![A-Z])")
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_ID_RE = re.compile(r"(?=.*\d)[A-Za-z0-9][A-Za-z0-9./_:\- ]{2,39}")
MAX_CONTINUATION_LINES = 2
MAX_VALUE_CHARS = 240
FALLBACK_CONFIDENCE = 0.85


@dataclass
class _Hit:
    start: int
    end: int
    name: str | None  # None marks a label we only use to cut the previous value


@dataclass
class _LineInfo:
    words: list[OCRWord]
    text: str
    upper: str
    hits: list[_Hit]


def _alias_pattern(alias: str) -> re.Pattern[str]:
    return label_pattern(alias)


def _parse_number(raw: str) -> float | None:
    s = raw.strip(".,")
    try:
        if "," in s and "." in s:
            decimal = "," if s.rfind(",") > s.rfind(".") else "."
            thousands = "." if decimal == "," else ","
            s = s.replace(thousands, "").replace(decimal, ".")
        elif "," in s:
            parts = s.split(",")
            s = s.replace(",", "") if len(parts) > 1 and len(parts[-1]) == 3 else s.replace(",", ".")
        elif "." in s:
            parts = s.split(".")
            if len(parts) > 2 or len(parts[-1]) == 3:
                s = s.replace(".", "")
        return float(s)
    except ValueError:
        return None


def normalize_amount(raw: str) -> tuple[str | None, bool]:
    """Return ("USD 2350.00", True). An amount without a currency is returned with valid=False."""
    up = raw.upper()
    number = re.search(r"\d[\d.,]*", up)
    if not number:
        return None, False
    value = _parse_number(number.group(0))
    if value is None:
        return None, False
    currency = _CURRENCY_RE.search(up)
    code = _CURRENCY_ALIASES.get(currency.group(1), currency.group(1)) if currency else None
    return (f"{code} {value:.2f}" if code else f"{value:.2f}"), code is not None


def normalize_field_value(spec: FieldSpec, raw: str) -> tuple[str, bool]:
    """Return the cleaned value and whether its format is valid for the field kind."""
    cleaned = " ".join(raw.split()).strip(" :")
    if spec.kind == "date":
        iso = _normalize_date_iso(cleaned)
        return (iso or cleaned), iso is not None
    if spec.kind == "id":
        cleaned = re.sub(r"\s*([/\-.:])\s*", r"\1", cleaned)
        return cleaned, bool(_ID_RE.fullmatch(cleaned))
    if spec.kind == "amount":
        value, valid = normalize_amount(cleaned)
        return (value or cleaned), valid
    if spec.kind == "area":
        match = _AREA_RE.search(cleaned.upper())
        if not match:
            return cleaned, False
        unit = "ha" if match.group(2) in ("HA", "HEKTAR") else "m2"
        return f"{match.group(1)} {unit}", True
    # OCR reads the street abbreviation "Jl." as "JI.", "J1.", or drops the thin "l" as "J." in addresses
    cleaned = re.sub(r"(?<![A-Za-z0-9])J[I1|!]\.(?=\s)", "Jl.", cleaned)
    if "alamat" in spec.name or "lokasi" in spec.name:
        cleaned = re.sub(r"(?<![A-Za-z0-9.])J\.(?=\s+[A-Z])", "Jl.", cleaned)
    cleaned = fix_acronym_l(cleaned)
    return cleaned, len(cleaned) >= 2 and any(ch.isalnum() for ch in cleaned) and not has_glued_words(cleaned)


def _compact(value: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", value.upper())


def _confirm_by_second_read(
    spec: FieldSpec, candidate: ExtractedFieldCandidate, page_image: np.ndarray | None
) -> None:
    """Read a critical value a second time from an enlarged crop; disagreement sends it to review.

    A format check cannot notice a dropped digit: "No. 12" read as "No. 1" is still a valid number.
    Two independent reads that agree are much less likely to share the same slip.
    """
    if page_image is None or candidate.bbox is None or candidate.status != "ditemukan" or not candidate.field_value:
        return
    second_raw, _ = reocr_field_crop(page_image, candidate.bbox)
    if not second_raw:
        return
    second, _ = normalize_field_value(spec, second_raw)
    first_key, second_key = _compact(candidate.field_value), _compact(second)
    if first_key != second_key and first_key not in second_key:
        candidate.status = "perlu_verifikasi"
        candidate.evidence_snippet = f"{candidate.evidence_snippet or ''} | Dua kali baca memberi hasil berbeda".strip(" |")


def _analyse_lines(lines: list[list[OCRWord]], specs: tuple[FieldSpec, ...], stop_aliases: tuple[str, ...]) -> list[_LineInfo]:
    patterns: list[tuple[re.Pattern[str], str | None]] = []
    for spec in specs:
        patterns.extend((_alias_pattern(alias), spec.name) for alias in spec.aliases)
    patterns.extend((_alias_pattern(alias.upper()), None) for alias in stop_aliases)

    infos: list[_LineInfo] = []
    for words in lines:
        text = " ".join(w.text for w in words)
        upper = text.upper()
        if len(upper) != len(text):
            upper = text  # special characters changed length; positions would no longer line up
        raw_hits = [
            _Hit(m.start(), m.end(), name)
            for pattern, name in patterns
            for m in pattern.finditer(upper)
        ]
        raw_hits.sort(key=lambda h: (h.start, -(h.end - h.start), h.name is None))
        hits: list[_Hit] = []
        for hit in raw_hits:
            if any(prev.start <= hit.start and hit.end <= prev.end for prev in hits):
                continue  # inside a longer label ("LUAS" inside "LUAS TANAH")
            if not _is_label_position(upper, hit):
                continue  # the same word inside a value, e.g. "PT Surveyor Mutu" after "Surveyor :"
            hits.append(hit)
        infos.append(_LineInfo(words, text, upper, hits))
    return infos


def _is_label_position(upper: str, hit: _Hit) -> bool:
    """A label starts the line or is followed by a colon. Anything else is ordinary text."""
    before = upper[: hit.start]
    if not any(ch.isalnum() for ch in before):
        return True
    return upper[hit.end :].lstrip().startswith(":")


def _word_spans(words: list[OCRWord]) -> list[tuple[int, int]]:
    spans, cursor = [], 0
    for w in words:
        spans.append((cursor, cursor + len(w.text)))
        cursor += len(w.text) + 1
    return spans


def _read_labelled_values(
    infos: list[_LineInfo], specs: tuple[FieldSpec, ...]
) -> dict[str, tuple[str, list[OCRWord], str]]:
    by_name = {spec.name: spec for spec in specs}
    found: dict[str, tuple[str, list[OCRWord], str]] = {}
    for index, info in enumerate(infos):
        spans = _word_spans(info.words)
        for k, hit in enumerate(info.hits):
            if hit.name is None or hit.name in found:
                continue
            end = info.hits[k + 1].start if k + 1 < len(info.hits) else len(info.text)
            raw = info.text[hit.end:end].lstrip(" \t:=-–—").rstrip(" :")
            words = [w for w, (s, e) in zip(info.words, spans) if s < end and e > hit.end]
            following = index + 1
            if not raw and following < len(infos) and not any(h.name != hit.name for h in infos[following].hits):
                # Label on one line, value on the next
                raw, words = infos[following].text, infos[following].words
                following += 1
            if raw and by_name[hit.name].multiline:
                extra = 0
                while (
                    extra < MAX_CONTINUATION_LINES
                    and following < len(infos)
                    and not any(h.name != hit.name for h in infos[following].hits)
                    and ":" not in infos[following].text
                    and len(raw) + len(infos[following].text) < MAX_VALUE_CHARS
                ):
                    raw = f"{raw} {infos[following].text}"
                    words = words + infos[following].words
                    following += 1
                    extra += 1
            if raw:
                found[hit.name] = (raw, words, info.text)
    return found


def _candidate(
    spec: FieldSpec, raw: str, words: list[OCRWord], snippet: str, page_num: int, threshold: float
) -> ExtractedFieldCandidate:
    value, valid = normalize_field_value(spec, raw)
    confidence = round(sum(w.confidence for w in words) / len(words), 4) if words else 0.0
    status = "ditemukan" if (valid and confidence >= threshold) else "perlu_verifikasi"
    return ExtractedFieldCandidate(
        field_name=spec.name,
        field_value=value,
        status=status,
        confidence=confidence,
        page_num=page_num,
        bbox=_union_bbox(words),
        evidence_snippet=snippet,
        is_sensitive=spec.sensitive,
    )


def _fallback_value(spec: FieldSpec, full_text: str) -> tuple[str, bool] | None:
    """Value printed in a heading without a label. Trusted only when the page shows exactly one."""
    if not spec.fallback:
        return None
    flat = " ".join(full_text.upper().split())
    distinct = list(dict.fromkeys(re.sub(r"\s*:\s*", ":", " ".join(m.group(0).split())) for m in re.finditer(spec.fallback, flat)))
    if not distinct:
        return None
    value = distinct[0].title() if spec.kind == "text" else distinct[0]
    return value, len(distinct) == 1


def extra_base_patterns(schema: CertificateSchema) -> dict[str, tuple[str, ...]]:
    """Label wordings this type adds for the four base fields, keyed by base field name."""
    return {spec.name: spec.aliases for spec in schema.fields if spec.name in BASE_FIELDS}


def apply_certificate_schema(
    schema: CertificateSchema,
    score: float,
    found: dict[str, ExtractedFieldCandidate],
    lines: list[list[OCRWord]],
    full_text: str,
    page_num: int,
    stop_aliases: tuple[str, ...],
    review_threshold: float = 0.80,
    page_image: np.ndarray | None = None,
) -> None:
    """Add the type-specific fields to `found`, enforce required ones, and cross-check dates."""
    specs = tuple(spec for spec in schema.fields if spec.name not in BASE_FIELDS)
    all_aliases = tuple(alias for spec in schema.fields for alias in spec.aliases)
    infos = _analyse_lines(lines, specs, stop_aliases + all_aliases)
    values = _read_labelled_values(infos, specs)

    strong = score >= 3.0
    found["tipe_sertifikat"] = ExtractedFieldCandidate(
        field_name="tipe_sertifikat",
        field_value=schema.key,
        status="ditemukan" if strong else "perlu_verifikasi",
        confidence=round(min(score / 6.0, 1.0), 4),
        page_num=page_num,
        evidence_snippet=f"{schema.title}; skor deteksi {score:g}",
    )

    existing = found.get("jenis_sertifikat")
    if existing is None or (existing.status != "ditemukan" and existing.bbox is None):
        found["jenis_sertifikat"] = ExtractedFieldCandidate(
            field_name="jenis_sertifikat",
            field_value=schema.title,
            status="ditemukan" if strong else "perlu_verifikasi",
            confidence=0.6,
            page_num=page_num,
            evidence_snippet="Disimpulkan dari judul dan isi dokumen",
        )

    for spec in specs:
        if spec.name in values:
            raw, words, snippet = values[spec.name]
            found[spec.name] = _candidate(spec, raw, words, snippet, page_num, review_threshold)
            continue
        fallback = _fallback_value(spec, full_text)
        if fallback is not None:
            value, unique = fallback
            found[spec.name] = ExtractedFieldCandidate(
                field_name=spec.name,
                field_value=value,
                status="ditemukan" if unique else "perlu_verifikasi",
                confidence=FALLBACK_CONFIDENCE,
                page_num=page_num,
                evidence_snippet="Dibaca dari teks dokumen tanpa label",
                is_sensitive=spec.sensitive,
            )

    for spec in schema.fields:
        present = found.get(spec.name)
        if spec.required and (present is None or not present.field_value):
            # Required and unreadable: a person must fill it in, so the file goes to review
            found[spec.name] = ExtractedFieldCandidate(
                field_name=spec.name,
                field_value=None,
                status="perlu_verifikasi",
                confidence=0.0,
                page_num=page_num,
                evidence_snippet="Wajib untuk jenis sertifikat ini tetapi tidak terbaca",
                is_sensitive=spec.sensitive,
            )
        elif present is None:
            found[spec.name] = ExtractedFieldCandidate(
                field_name=spec.name, field_value=None, status="tidak_ditemukan", confidence=0.0,
                page_num=page_num, is_sensitive=spec.sensitive,
            )

    # Scanned pages only (a digital text layer has no OCR slips): confirm the values a wrong
    # character would hurt most.
    if page_image is not None:
        for spec in schema.fields:
            if spec.required and spec.kind in ("id", "amount") and spec.name in found:
                _confirm_by_second_read(spec, found[spec.name], page_image)

    for earlier, later in schema.date_order:
        a, b = found.get(earlier), found.get(later)
        if a and b and a.field_value and b.field_value and _ISO_DATE_RE.match(a.field_value) and _ISO_DATE_RE.match(b.field_value):
            if a.field_value > b.field_value:
                note = f"Urutan tanggal tidak masuk akal: {earlier} setelah {later}"
                for candidate in (a, b):
                    candidate.status = "perlu_verifikasi"
                    candidate.evidence_snippet = f"{candidate.evidence_snippet or ''} | {note}".strip(" |")
