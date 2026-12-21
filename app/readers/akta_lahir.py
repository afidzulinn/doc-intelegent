"""Read a birth certificate extract (Kutipan Akta Kelahiran) from its fixed sentences.

The current extract is written as sentences, not label: value pairs: "bahwa di <tempat> pada
tanggal <tanggal> telah lahir <nama> anak ke <urutan>, <jenis kelamin>, dari ayah <nama> dan ibu
<nama>". Each value is the text between two anchors. A value is kept only with a source location.

ponytail: older bilingual extracts (before the sentence form) are not covered. Their fields stay
empty and the required ones go to review. Add their anchors once labelled samples exist.
"""
from __future__ import annotations

import re

from app.extractors import ExtractedFieldCandidate, name_needs_review
from app.ocr import PageInspectionResult
from app.readers.number_words import words_date_iso, words_to_int
from app.structured.v2 import COLUMNS, REQUIRED

_NAME = r"(?P<v>[^,]+?)"
# field -> (pattern over the flattened page, label regex that must precede the value)
_ANCHORS: dict[str, tuple[str, str | None]] = {
    "nomor_akta": (r"AKTA\s+KELAHIRAN\s+(?:NOMOR|NO\.?)\s*:?\s*(?P<v>[0-9A-Z][0-9A-Z./-]{5,40})", r"NOMOR|NO\.?"),
    "tempat_lahir": (r"\bBAHWA\s+DI\s+(?P<v>.+?)\s*,?\s+PADA\s+TANGGAL\b", r"BAHWA\s+DI"),
    "tanggal_lahir": (r"\bBAHWA\s+DI\s+.+?\s+PADA\s+TANGGAL\s+(?P<v>.+?)\s+TELAH\s+LAHIR\b", r"PADA\s+TANGGAL"),
    "nama": (rf"\bTELAH\s+LAHIR\s+{_NAME}\s*,?\s+ANAK\s+KE\b", r"TELAH\s+LAHIR"),
    "anak_ke": (r"\bANAK\s+KE[\s-]*(?P<v>[0-9]+|[A-Z]+(?:\s+(?:BELAS|PULUH)(?:\s+[A-Z]+)?)?)\s*,", r"ANAK\s+KE"),
    "jenis_kelamin": (r"\bANAK\s+KE\b[^,]*,\s*(?P<v>LAKI-LAKI|LAKI\s+LAKI|PEREMPUAN)\b", None),
    "nama_ayah": (rf"\bDARI\s+AYAH\s+{_NAME}\s+DAN\s+IBU\b", r"DARI\s+AYAH"),
    "nama_ibu": (r"\bDAN\s+IBU\s+(?P<v>.+?)(?=\s+(?:KUTIPAN|DIKELUARKAN)\b|\s*$)", r"DAN\s+IBU"),
    "tempat_terbit": (r"\bDIKELUARKAN\s+DI\s+(?P<v>.+?)\s*,?\s+PADA\s+TANGGAL\b", r"DIKELUARKAN\s+DI"),
    "tanggal_terbit": (r"\bDIKELUARKAN\s+DI\s+.+?\s+PADA\s+TANGGAL\s+(?P<v>.+?)(?=\s+(?:KEPALA|PEJABAT|AN\.)\b|\s*$)", r"PADA\s+TANGGAL"),
}
_COMPILED = {name: re.compile(pattern, re.I) for name, (pattern, _) in _ANCHORS.items()}
_PERSONAL = {"nama", "nama_ayah", "nama_ibu", "tanggal_lahir", "nomor_akta", "tempat_lahir"}
_NAMES = {"nama", "nama_ayah", "nama_ibu"}
_MODERN_NUMBER = re.compile(r"^\d{4}-LT-\d{8}-\d{4,6}$")
MAX_VALUE_CHARS = 80


def _normalise(name: str, raw: str) -> tuple[str, bool]:
    """Return the stored value and whether its format is plausible for the field."""
    value = " ".join(raw.split()).strip(" ,.:")
    if name in ("tanggal_lahir", "tanggal_terbit"):
        iso = words_date_iso(value)
        return (iso or value), iso is not None
    if name == "anak_ke":
        number = int(value) if value.isdigit() else words_to_int(value)
        return (str(number) if number else value), bool(number)
    if name == "jenis_kelamin":
        return ("LAKI-LAKI" if value.upper().startswith("LAKI") else "PEREMPUAN"), True
    if name == "nomor_akta":
        return value.upper(), bool(_MODERN_NUMBER.match(value.upper()))
    if name in _NAMES:
        return value, not name_needs_review(value)
    return value, len(value) >= 2 and any(ch.isalpha() for ch in value)


def _candidate(name: str, page: PageInspectionResult, **kw) -> ExtractedFieldCandidate:
    return ExtractedFieldCandidate(field_name=name, page_num=page.page_num, is_sensitive=name in _PERSONAL, **kw)


def extract_akta_lahir_fields(page: PageInspectionResult, review_threshold: float = 0.82) -> list[ExtractedFieldCandidate]:
    # Imported here: app.structured.evidence imports the ingest pipeline, which imports this reader.
    from app.structured.evidence import locate

    flat = " ".join(page.full_text.split())
    found: list[ExtractedFieldCandidate] = []
    for name in COLUMNS["akta_lahir"]:
        match = _COMPILED[name].search(flat)
        raw = match.group("v").strip(" ,") if match else ""
        if not raw or len(raw) > MAX_VALUE_CHARS:
            required = name in REQUIRED["akta_lahir"]
            found.append(_candidate(
                name, page, field_value=None, confidence=0.0,
                status="perlu_verifikasi" if required else "tidak_ditemukan",
                evidence_snippet="Wajib untuk akta kelahiran tetapi tidak terbaca" if required else None))
            continue
        value, valid = _normalise(name, raw)
        evidence = locate(page, raw, label=_ANCHORS[name][1])
        confident = evidence is not None and evidence.score >= review_threshold
        found.append(_candidate(
            name, page, field_value=value,
            status="ditemukan" if valid and confident else "perlu_verifikasi",
            confidence=round(evidence.score, 4) if evidence else 0.0,
            bbox=evidence.box if evidence else None,
            evidence_snippet=raw if evidence else "Lokasi nilai di halaman tidak dapat dipastikan"))
    return found
