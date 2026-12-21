"""Resolve a model's proposal to a unique line of source words before using any value."""
from __future__ import annotations

import re
from dataclasses import dataclass

from app.agentic.observation import valid_box
from app.canonical.tables import _estimate_char_width
from app.ktp_row import BLOOD_LABEL, GENDER_ROW, is_blood_group
from app.ocr import PageInspectionResult


@dataclass(frozen=True)
class Evidence:
    page: int
    value: str
    box: list[float]
    score: float


def locate(page: PageInspectionResult, value: str, *, label: str | None = None) -> Evidence | None:
    """Match exactly, tolerating only space runs. Never guess or combine multiple rows."""
    if not value or len(value) > 240 or not value.isprintable():
        return None
    words = [w for w in page.words if w.text.strip()]
    text = " ".join(" ".join(w.text.split()) for w in words)
    clean = " ".join(value.split())
    if not clean:
        return None
    match = list(re.finditer(r"(?<!\w)" + re.escape(clean) + r"(?!\w)", text))
    if len(match) > 1 and label:
        # A family head also appears in the member table. Require a unique labelled occurrence.
        prefix = re.compile(r"(?<!\w)(?:" + label + r")\s*[:：]?\s*$", re.I)
        match = [m for m in match if prefix.search(text[:m.start()])]
    if len(match) != 1:
        return None
    start, end = match[0].span()
    offset = 0
    found = []
    for word in words:
        boundary = offset + len(" ".join(word.text.split()))
        if offset < end and boundary > start:
            if not valid_box(page, word.bbox):
                return None
            found.append(word)
        offset = boundary + 1
        if offset >= end:
            break
    if not found or max(w.bbox[1] for w in found) >= min(w.bbox[3] for w in found):
        return None
    box = [op(w.bbox[i] for w in found) for i, op in enumerate((min, min, max, max))]
    return Evidence(page.page_num, text[start:end], box, min(w.confidence for w in found))


# Shared labels can be ambiguous. Only use these when they start a complete line.
_LABELS = {
    "ktp": {
        "rt_rw": r"RT\s*/\s*RW", "kelurahan_desa": r"(?:KEL(?:URAHAN)?\.?\s*/\s*DESA|KELURAHAN|DESA)",
        "kecamatan": r"KECAMATAN", "golongan_darah": BLOOD_LABEL,
        "provinsi": r"PROVINSI", "kabupaten_kota": r"(?:KABUPATEN|KOTA)", "status_perkawinan": r"STATUS PERKAWINAN",
        "berlaku_hingga": r"BERLAKU (?:HINGGA|SAMPAI)",
    },
    "kk": {
        "nomor_kk": r"(?:NO(?:MOR)?\.?(?:\s*KK)?|NOMOR KARTU KELUARGA)",
        # A bare "KEPALA KELUARGA" captions the signature block, where an official's name can follow.
        "nama_kepala_keluarga": r"NAMA KEPALA KELUARGA", "alamat": r"ALAMAT", "rt_rw": r"RT\s*/\s*RW",
        "desa_kelurahan": r"(?:DESA\s*/\s*KELURAHAN|DESA|KELURAHAN)", "kecamatan": r"KECAMATAN",
        "kabupaten_kota": r"(?:KABUPATEN\s*/\s*KOTA|KABUPATEN|KOTA)", "kode_pos": r"KODE POS",
        "provinsi": r"PROVINSI", "tanggal_terbit": r"(?:DIKELUARKAN PADA TANGGAL|TANGGAL TERBIT)",
    },
}


def labelled(page: PageInspectionResult, kind: str) -> dict[str, Evidence]:
    result = {}
    for name, label in _LABELS.get(kind, {}).items():
        # Do not take the value of an adjacent field on two-column forms.
        matches = re.findall(r"^[ \t]*(?:" + label + r")[ \t]*(?:[:：][ \t]*|[ \t]+)([^:\n：]+)$",
                             page.full_text, re.I | re.M)
        if name == "golongan_darah":
            matches.extend(row["blood"] for line in page.full_text.splitlines()
                           if (row := GENDER_ROW.match(line)) and row["blood_label"])
        if name == "nomor_kk":
            # Table headers ("No Nama Lengkap") also start with "No"; the card number is the only 16 digits.
            matches = [m for m in matches if re.fullmatch(r"[0-9]{16}", m.strip())]
        if len(matches) != 1:
            continue
        value = matches[0].strip()
        if name == "golongan_darah" and not is_blood_group(value):
            continue
        if name == "kode_pos" and not re.fullmatch(r"[0-9]{5}", value):
            continue
        source = _first_column(page, locate(page, value, label=label), label)
        if source:
            result[name] = source
    return result


def _first_column(page: PageInspectionResult, source: Evidence | None, label: str) -> Evidence | None:
    """On a two-column line whose right colon OCR lost, the value runs on into the next column."""
    if source is None:
        return None
    x0, y0, x1, y1 = source.box
    words = sorted((w for w in page.words if x0 <= (w.bbox[0] + w.bbox[2]) / 2 <= x1
                    and y0 <= (w.bbox[1] + w.bbox[3]) / 2 <= y1), key=lambda w: w.bbox[0])
    jump = 4 * _estimate_char_width(page.words)
    for i in range(1, len(words)):
        if words[i].bbox[0] - words[i - 1].bbox[2] > jump:
            return locate(page, " ".join(w.text for w in words[:i]), label=label)
    return source
