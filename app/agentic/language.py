"""Versioned, conservative Indonesian/English label recognition. No value translation."""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Literal

from rapidfuzz.distance import Levenshtein

Language = Literal["id", "en", "mixed", "unknown"]
ALIAS_VERSION = "id-en-1"

_LABELS = {
    "full_name": ("nama lengkap|nama", "full name"),
    "date_of_birth": ("tanggal lahir|tgl lahir", "date of birth|dob"),
    "place_of_birth": ("tempat lahir", "place of birth"),
    "address": ("alamat", "address"),
    "nationality": ("kewarganegaraan", "nationality"),
    "document_number": ("nomor dokumen|no dokumen", "document number|document no"),
    "issue_date": ("tanggal terbit|tgl terbit|tanggal penerbitan", "issue date|date of issue"),
    "expiry_date": ("masa berlaku|berlaku hingga", "expiry date|expiration date|valid until"),
    "account_number": ("nomor rekening|no rekening", "account number|account no"),
    "company_name": ("nama perusahaan", "company name"),
    "certificate_number": ("nomor sertifikat|no sertifikat", "certificate number|certificate no"),
    "policy_number": ("nomor polis|no polis", "policy number|policy no"),
    "amount": ("jumlah|jumlah uang|total tagihan", "amount|total amount|amount due"),
    "quantity": ("jumlah barang|kuantitas", "quantity|qty"),
    "currency": ("mata uang", "currency"),
    "nik": ("nik|nomor induk kependudukan", ""),
    "npwp": ("npwp|nomor pokok wajib pajak", ""),
    "passport_number": ("nomor paspor", "passport number|passport no"),
    "tax_id": ("", "tax identification number|tin"),
}
_ALIASES = {
    alias: (key, language)
    for key, pair in _LABELS.items()
    for language, names in zip(("id", "en"), pair)
    for alias in names.split("|") if alias
}
_ID = frozenset(
    "yang dan dari untuk dengan oleh telah ini pada dalam berlaku diterbitkan "
    "sertifikat asuransi rekening tagihan faktur jumlah tanggal lahir kelurahan kecamatan "
    "provinsi perusahaan kewarganegaraan keluarga penduduk kartu nama alamat lengkap dokumen nomor "
    "polis penjaminan penanggung tertanggung pertanggungan kredit periode berakhir".split()
)
_EN = frozenset(
    "the and this of for with issued by shall from under on valid invoice amount due balance "
    "payment account certificate insurance statement agreement company number birth address "
    "nationality document name full date policy expiry".split()
)


def detect_language(text: str) -> Language:
    # Distinct cues, not frequency. A single repeated label must not dominate.
    words = set(re.findall(r"[a-z]+", text.casefold()))
    ind, eng = len(words & _ID), len(words & _EN)
    if min(ind, eng) >= 3:
        return "mixed"
    if max(ind, eng) < 3:
        return "unknown"
    return "id" if ind > eng else "en"


def combine_languages(pages: Iterable[Language]) -> Language:
    codes = set(pages) - {"unknown"}
    if "mixed" in codes or len(codes) > 1:
        return "mixed"
    return next(iter(codes), "unknown")


def identify_label(label: str) -> tuple[str, Language, bool] | None:
    key = " ".join(label.casefold().replace(".", " ").split())
    if key in _ALIASES:
        name, lang = _ALIASES[key]
        return name, lang, False
    # Never fuzzy-match identifiers, short abbreviations, or multiple plausible fields.
    if len(key) < 9 or not key.replace(" ", "").isalpha():
        return None
    hits = {
        pair for alias, pair in _ALIASES.items()
        if pair[0] in {"date_of_birth", "place_of_birth", "company_name", "full_name", "issue_date", "expiry_date"}
        and Levenshtein.distance(alias, key, score_cutoff=1) <= 1
    }
    if len(hits) == 1:
        name, lang = hits.pop()
        return name, lang, True
    return None
