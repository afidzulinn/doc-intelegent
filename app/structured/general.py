"""Local extraction for general documents. Each proposal must occur in the source."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.document_reading import extract_generic_pairs
from app.ocr import PageInspectionResult
from app.structured.evidence import Evidence, locate

# Keep structured-1 stable. Approved extra fields go to the existing 'tambahan' map.
EXTRA_FIELDS = ("jatuh_tempo", "tenor", "tujuan", "komoditas", "negara_tujuan")
_ALIASES = {
    "nomor_dokumen": ("nomor dokumen", "no dokumen", "nomor surat", "nomor faktur", "no faktur",
                      "invoice number", "invoice no", "document number", "no surat", "nomor perjanjian"),
    "tanggal_dokumen": ("tanggal", "tanggal dokumen", "tanggal surat", "tanggal faktur", "invoice date",
                        "issue date", "document date", "tanggal terbit"),
    "perihal": ("perihal", "hal", "subject"),
    "departemen": ("departemen", "department", "divisi", "division"),
    "organisasi": ("organisasi", "nama perusahaan", "company name", "organization", "organisation"),
    "total": ("total", "total nilai", "total tagihan", "jumlah tagihan", "nilai pembiayaan", "plafon",
              "jumlah pembiayaan", "nilai kontrak", "total amount", "amount due", "grand total"),
    "mata_uang": ("mata uang", "currency"),
    "jatuh_tempo": ("jatuh tempo", "tanggal jatuh tempo", "batas akhir pembayaran", "batas pembayaran",
                    "tenggat pembayaran", "due date", "maturity date", "payment deadline", "payment due date"),
    "tenor": ("tenor", "jangka waktu", "loan term"),
    "tujuan": ("tujuan pembiayaan", "tujuan penggunaan", "purpose"),
    "komoditas": ("komoditas", "commodity"),
    "negara_tujuan": ("negara tujuan", "negara tujuan pengiriman", "negara tujuan ekspor", "destination country"),
}
_KEYS = {alias: key for key, aliases in _ALIASES.items() for alias in aliases}
_UNIT = r"(?:Rp\.?|IDR|USD|SGD|EUR|GBP)"
_MONEY = rf"{_UNIT}\s*[0-9]+(?:[.,][0-9]+)*(?:\s+(?:ribu|juta|miliar|milyar|triliun|million|billion))?"
_DATE = r"(?:[0-9]{4}-[0-9]{2}-[0-9]{2}|[0-9]{1,2}[./-][0-9]{1,2}[./-][0-9]{4}|[0-9]{1,2}\s+[a-z]{3,10}\s+[0-9]{4})"
_PHRASES = {
    "total": rf"\b(?:pembiayaan|pinjaman|kredit|pembayaran|tagihan|nilai kontrak|plafon|loan|financing|payment)"
             rf"\s+(?:sebesar\s+|senilai\s+|diusulkan\s+|of\s+|amounting to\s+)?({_MONEY})(?!\w|[.,]\w)",
    "tenor": r"\b(?:jangka waktu(?: pembayaran)?|tenor|loan term|term of)\s+(?:selama\s+|of\s+)?"
             r"([0-9]{1,4}\s+(?:hari|bulan|tahun|days?|months?|years?))\b",
    "jatuh_tempo": rf"\b(?:jatuh tempo|paling lambat|due(?: date)?|payable by)\s+"
                   rf"(?:(?:pada|tanggal|on|by)\s+){{0,2}}({_DATE})\b",
    "tujuan": r"\b(?:kegiatan|tujuan|untuk|mendukung)\s+(ekspor|impor)\b",
    "komoditas": r"\b(?:(?:komoditas|commodity)\s+|(?:ekspor|export)\s+(?!(?:komoditas|commodity)\b)"
                 r"(?=[a-z]+(?:[ -][a-z]+){0,4}?\s+(?:ke|to)\b))([a-z]+(?:[ -][a-z]+){0,4}?)"
                 r"(?=\s+(?:ke|dengan|untuk|to|for)\b|[.,;]|$)",
    "negara_tujuan": r"\b(?:ekspor|export)(?:\s+[a-z-]+){0,6}?\s+(?:ke|to)\s+"
                     r"([a-z]+(?:[ -][a-z]+){0,3}?)(?=\s+(?:dengan|dalam|untuk|with|for)\b|[.,;]|$)",
}
_PATTERNS = {key: re.compile(pattern, re.I) for key, pattern in _PHRASES.items()}
_LIMIT = 48


@dataclass
class GeneralPage:
    matches: list[tuple[str, Evidence, str]] = field(default_factory=list, repr=False)
    unreadable_totals: list[Evidence] = field(default_factory=list, repr=False)
    rejected: int = 0
    limited: bool = False


def labelled_value(name: str, text: str) -> str | None:
    """A detector may return the whole printed line for a tightly cropped value."""
    if "\n" in text or "\r" in text:
        return None
    pairs = extract_generic_pairs(text)
    if len(pairs) != 1 or _KEYS.get(pairs[0]["label"].casefold().replace(".", "")) != name:
        return None
    return pairs[0]["value"]


def _values(text: str):
    for pair in extract_generic_pairs(text):
        key = _KEYS.get(pair["label"].casefold().replace(".", ""))
        if key:
            yield key, pair["value"], "label"
    # Context may wrap to another line. The proposed value still needs one unique source line.
    paragraph = " ".join(text.split())
    for key, pattern in _PATTERNS.items():
        for match in pattern.finditer(paragraph):
            yield key, match.group(1), "narrative"


def short_financial_form(page: PageInspectionResult) -> bool:
    """Two independent anchors on a single page. A currency alone cannot identify a form."""
    names = {name for name, _, _ in read_general(page).matches}
    return "total" in names and bool(names & {"nomor_dokumen", "tanggal_dokumen", "jatuh_tempo", "tenor"})


def read_general(page: PageInspectionResult) -> GeneralPage:
    result = GeneralPage()
    for i, (key, value, source) in enumerate(_values(page.full_text)):
        if i >= _LIMIT:
            result.limited = True
            break
        # Identifiers never enter a free-form text slot. Grouped currency can exceed 12 digits.
        if len(re.sub(r"\D", "", value)) >= 12 and not (
            key == "total" and re.fullmatch(_MONEY, value, re.I) and not re.search(r"\d{16}", value)
        ):
            result.rejected += 1
            continue
        if key == "total" and not re.fullmatch(rf"(?:{_MONEY}|[0-9]+(?:[.,][0-9]+)*)", value, re.I):
            if (source == "label" and page.extraction_method != "digital_text"
                    and re.fullmatch(rf"(?:{_UNIT}\s*)?[0-9OoIl., ]{{3,40}}", value, re.I)
                    and re.search("[0-9]", value) and (anchor := locate(page, value))):
                # A damaged digit is a location to inspect, never an inferred amount.
                result.unreadable_totals.append(anchor)
            result.rejected += 1
            continue
        evidence = locate(page, value)
        if not evidence:
            result.rejected += 1
            continue
        result.matches.append((key, evidence, source))
        # The unit may share an OCR token with the number. Keep the source spelling and box.
        unit = re.match(_UNIT, evidence.value, re.I) if key == "total" else None
        if unit:
            currency = Evidence(evidence.page, unit.group(), evidence.box, evidence.score)
            result.matches.append(("mata_uang", currency, source))
    return result
