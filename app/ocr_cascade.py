"""A second reading of hard scanned pages by PaddleOCR-VL-1.6 (MLDP ch. 3, Cascade).

PP-OCR reads every page. `route_page` names why a scanned page is hard. Only those pages go to the
vision reader, and `combine_fields` / `combine_members` merge the two readings:

- both readers agree               -> the value is found
- they disagree                    -> review, with both readings in the evidence
- only the vision reader saw it    -> review, without a crop box (its word positions are not real)

The vision reader is off unless OCR_SECOND_READER_URL points to a llama-server on this computer.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from urllib.parse import urlparse

import numpy as np

from app.extractors import ExtractedFieldCandidate, KKMemberCandidate
from app.ocr import OCRWord, PageInspectionResult
from app.security import get_safe_logger
from app.vlm_adapter import PaddleOcrVlClient, parse_vlm_tables

logger = get_safe_logger("docintel.cascade")

SECOND_ENGINE = "paddleocr_vl_1_6"
OCR_METHOD = "paddleocr_ppocrv5"  # PageInspectionResult.extraction_method of any scanned page
# Same floor as GENERIC_DOCUMENT_MIN_WORDS: below it the first reader effectively read nothing.
ROUTE_MIN_READABLE_WORDS = 8
REQUIRED_FIELD = {"ktp": "nik", "sertifikat": "nomor_sertifikat"}
LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1")

# (page image, page type) -> the page text, or None when the reading failed or looped.
SecondReader = Callable[[np.ndarray, str], str | None]

_ROW_STEP, _CHAR_W, _GAP = 30.0, 12.0, 8.0


def route_page(
    page: PageInspectionResult,
    page_type: str,
    fields: list[ExtractedFieldCandidate],
    members: list[KKMemberCandidate],
) -> tuple[str, ...]:
    """Why this page needs a second reading. Empty when it does not."""
    if page.extraction_method != OCR_METHOD or page.rendered_image is None:
        return ()  # a text layer is exact; a vision reader cannot improve it
    reasons = []
    if page_type == "kk":
        reasons.append("tabel_kk")
    if sum(1 for tok in page.full_text.split() if sum(ch.isalpha() for ch in tok) >= 2) < ROUTE_MIN_READABLE_WORDS:
        reasons.append("sedikit_kata")
    required = REQUIRED_FIELD.get(page_type)
    if (page_type == "kk" and not members) or (
        required and not any(f.field_name == required and f.field_value for f in fields)
    ):
        reasons.append("field_wajib_hilang")
    if any(f.status == "perlu_verifikasi" for f in fields) or any(
        m.status == "perlu_verifikasi" or not m.row_valid for m in members
    ):
        reasons.append("perlu_verifikasi")
    return tuple(reasons)


def _same(a: str, b: str) -> bool:
    return " ".join(a.split()).casefold() == " ".join(b.split()).casefold()


def _second_only(s: ExtractedFieldCandidate, engine: str) -> ExtractedFieldCandidate:
    return replace(s, status="perlu_verifikasi", bbox=None, ocr_engine=engine)


def _combine_one(p: ExtractedFieldCandidate, s: ExtractedFieldCandidate | None, engine: str) -> ExtractedFieldCandidate:
    if s is None or not s.field_value:
        return p  # a value the vision reader missed is no evidence against the first reading
    if not p.field_value:
        return _second_only(s, engine)
    both = "+".join(filter(None, (p.ocr_engine, engine)))
    if _same(p.field_value, s.field_value):
        # The second reading ran the same format checks; only its own "found" may confirm.
        return replace(p, status="ditemukan" if s.status == "ditemukan" else p.status, ocr_engine=both)
    return replace(
        p,
        status="perlu_verifikasi",
        ocr_engine=both,
        evidence_snippet=f"{p.evidence_snippet or p.field_value} | pembaca kedua: {s.field_value}",
    )


def combine_fields(
    primary: list[ExtractedFieldCandidate],
    second: list[ExtractedFieldCandidate],
    engine: str = SECOND_ENGINE,
) -> list[ExtractedFieldCandidate]:
    by_name = {f.field_name: f for f in second}
    out = [_combine_one(p, by_name.pop(p.field_name, None), engine) for p in primary]
    out += [_second_only(s, engine) for s in by_name.values() if s.field_value]
    return out


def combine_members(
    primary: list[KKMemberCandidate],
    second: list[KKMemberCandidate],
    engine: str = SECOND_ENGINE,
) -> list[KKMemberCandidate]:
    """Rows joined by NIK. A row only one reader saw goes to review; nothing is dropped."""
    if not second:
        return primary
    # ponytail: agreement does not promote a row; promote when the row-level error rate is measured.
    first_niks = {m.nik for m in primary if m.nik}
    second_niks = {m.nik for m in second if m.nik}
    kept = [m if m.nik in second_niks else replace(m, status="perlu_verifikasi") for m in primary]
    added = [replace(m, status="perlu_verifikasi", bbox=None, ocr_engine=engine) for m in second if m.nik not in first_niks]
    return kept + added


def _place(words: list[OCRWord], text: str, x: float, y: float) -> None:
    for token in text.split():
        words.append(OCRWord(token, [x, y, x + _CHAR_W * len(token), y + 20.0]))
        x += _CHAR_W * len(token) + _GAP


def text_to_words(text: str) -> list[OCRWord]:
    """Lay the vision reader's text out as words, so the same extractors read both readings.

    A table keeps its columns apart; plain text gets one line per row. Positions are made up,
    which is why a value only the vision reader saw has no crop box.
    """
    words: list[OCRWord] = []
    tables = parse_vlm_tables(text)
    if not tables:
        for row, line in enumerate(text.splitlines()):
            _place(words, line, 10.0, 20.0 + _ROW_STEP * row)
        return words
    y0 = 20.0
    for table in tables:
        widths = [0.0] * table.n_cols
        for cell in table.cells:
            widths[cell.col] = max(widths[cell.col], (_CHAR_W + 1) * len(cell.text) + 4 * _GAP)
        starts = [10.0 + sum(widths[:c]) for c in range(table.n_cols)]
        for cell in table.cells:
            _place(words, cell.text, starts[cell.col], y0 + _ROW_STEP * cell.row)
        y0 += _ROW_STEP * (table.n_rows + 1)
    return words


def vl_second_reader(base_url: str) -> SecondReader:
    """A SecondReader backed by a PaddleOCR-VL-1.6 llama-server on this computer."""
    if urlparse(base_url).hostname not in LOOPBACK_HOSTS:
        raise ValueError("OCR_SECOND_READER_URL hanya boleh menunjuk ke komputer ini (127.0.0.1)")
    client = PaddleOcrVlClient(base_url, version="1.6")

    def read(image: np.ndarray, page_type: str) -> str | None:
        try:
            result = client.read_page(image, task="table" if page_type == "kk" else "ocr")
        except (OSError, ValueError, KeyError) as exc:
            logger.warning("Pembaca kedua gagal (%s); halaman memakai bacaan pertama", type(exc).__name__)
            return None
        if result.looped or result.cut_off:
            logger.warning("Pembaca kedua berulang atau terpotong; halaman memakai bacaan pertama")
            return None
        return result.text

    return read
