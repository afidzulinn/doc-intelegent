"""Indonesian numbers and dates written in words, as on a civil registry extract."""
from __future__ import annotations

import datetime as dt

from app.extractors import _normalize_date_iso

_UNITS = {"NOL": 0, "SATU": 1, "DUA": 2, "TIGA": 3, "EMPAT": 4, "LIMA": 5, "ENAM": 6, "TUJUH": 7,
          "DELAPAN": 8, "SEMBILAN": 9}
_WHOLE = {"SEPULUH": 10, "SEBELAS": 11, "SERATUS": 100}
_SCALE = {"PULUH": 10, "RATUS": 100}
_MONTHS = {"JANUARI": 1, "FEBRUARI": 2, "MARET": 3, "APRIL": 4, "MEI": 5, "JUNI": 6, "JULI": 7,
           "AGUSTUS": 8, "SEPTEMBER": 9, "OKTOBER": 10, "NOVEMBER": 11, "DESEMBER": 12}
_FILLER = {"TANGGAL", "BULAN", "TAHUN"}


def words_to_int(text: str) -> int | None:
    """'dua ribu lima belas' -> 2015. Any word that is not a number word gives None."""
    tokens = text.upper().replace("-", " ").replace(",", " ").split()
    if not tokens:
        return None
    total = current = last = 0
    for token in tokens:
        if token in _UNITS:
            last = _UNITS[token]
        elif token in _WHOLE:
            current += _WHOLE[token]
        elif token == "BELAS":
            current, last = current + last + 10, 0
        elif token in _SCALE:
            current, last = current + last * _SCALE[token], 0
        elif token == "SERIBU":
            total += 1000
        elif token == "RIBU":
            total, current, last = total + (current + last) * 1000, 0, 0
        else:
            return None
    return total + current + last


def _part(tokens: list[str]) -> int | None:
    if len(tokens) == 1 and tokens[0].isdigit():
        return int(tokens[0])
    return words_to_int(" ".join(tokens))


def words_date_iso(text: str) -> str | None:
    """A date in digits or in words, to YYYY-MM-DD. An impossible date gives None."""
    digits = _normalize_date_iso(text)
    tokens = [t for t in text.upper().replace(",", " ").split() if t not in _FILLER]
    month_at = next((i for i, t in enumerate(tokens) if t in _MONTHS), None)
    if digits is None and month_at is not None and 0 < month_at < len(tokens) - 1:
        day, year = _part(tokens[:month_at]), _part(tokens[month_at + 1:])
        if day is not None and year is not None:
            digits = f"{year:04d}-{_MONTHS[tokens[month_at]]:02d}-{day:02d}"
    try:
        return dt.date.fromisoformat(digits).isoformat() if digits else None
    except ValueError:
        return None
