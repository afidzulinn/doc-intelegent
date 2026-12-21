"""Decide what each page of a file is, and which pages form one document.

Without a selection the page types are the ones the rule classifier always produced. With a
selection, a page of another known type is skipped, and an unknown page goes to the selected type
whose markers it carries.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

import fitz

from app.doc_catalog import CATALOG, NOT_A_DOCUMENT, marker_score
from app.extractors import ClassificationResult, classify_document
from app.ocr import PageInspectionResult
from app.readers.invoice import has_total_line

IDENTITY_PAGE_MAX_WORDS = 150
# An upload that matches no known type is still kept as a general document once it carries this
# many real words. Below that (blank or garbled scans) it stays quarantined for a reviewer.
GENERIC_DOCUMENT_MIN_WORDS = 8

_AMBIGUOUS_DIGITS = str.maketrans({"O": "0", "o": "0", "I": "1", "l": "1", "|": "1", "B": "8", "S": "5"})


@dataclass(frozen=True)
class Segment:
    kind: str
    pages: tuple[int, ...]


def has_sixteen_digit_number(page_text: str) -> bool:
    """True when the page shows something shaped like a NIK or KK number.

    OCR sometimes reads a digit as a letter, so a 16-character token counts when at least 12 of its
    characters are real digits and the rest are letters commonly confused with digits.
    """
    if re.search(r"(?<!\d)\d{16}(?!\d)", page_text):
        return True
    for token in re.findall(r"[0-9OoIlBS|]{16}", page_text):
        if sum(ch.isdigit() for ch in token) >= 12 and token.translate(_AMBIGUOUS_DIGITS).isdigit():
            return True
    return False


def readable_words(text: str) -> int:
    return sum(1 for tok in text.split() if sum(ch.isalpha() for ch in tok) >= 2)


def file_classification(pages: list[PageInspectionResult]) -> ClassificationResult:
    combined = "\n".join(page.full_text for page in pages)
    classification = classify_document(combined)
    if classification.doc_type == "unrecognized" and readable_words(combined) >= GENERIC_DOCUMENT_MIN_WORDS:
        # Clients upload whatever they have. Keep the default-deny sensitivity and treat it as a general document.
        classification = ClassificationResult("dokumen_umum", classification.sensitivity, 0.5)
    return classification


def _rule_page_type(page: PageInspectionResult, file_type: str) -> str:
    target = classify_document(page.full_text).doc_type
    if target == "unrecognized":
        # A page that is not itself an identity card must not be parsed as one just because the
        # file is. An NPWP or cover letter inside a KTP/KK bundle is kept as readable text.
        if file_type in ("ktp", "kk", "npwp"):
            return "dokumen_umum" if readable_words(page.full_text) >= GENERIC_DOCUMENT_MIN_WORDS else "unrecognized"
        return file_type
    if (file_type == "dokumen_umum" and target in ("ktp", "kk")
            and (len(page.words) > IDENTITY_PAGE_MAX_WORDS or not has_sixteen_digit_number(page.full_text))):
        # A narrative page that merely mentions NIK or Kartu Keluarga is not an identity card:
        # it is long, or it carries no 16-digit number at all (a requirements list, for example).
        return "dokumen_umum"
    return target


def _within(selection: tuple[str, ...], rule_type: str, page: PageInspectionResult) -> str:
    if rule_type in selection:
        return rule_type
    if rule_type not in ("unrecognized", "dokumen_umum"):
        return "dilewati"
    if not page.words:
        return "unrecognized"
    scores = {kind: marker_score(kind, page.full_text) for kind in selection}
    best = max(scores, key=scores.__getitem__)
    if scores[best] > 0:
        return best
    # One selected type is the person's statement about the whole file. Review catches a wrong page.
    return selection[0] if len(selection) == 1 else "unrecognized"


def assign_page_types(pages: list[PageInspectionResult], requested: tuple[str, ...] = ()) -> dict[int, str]:
    file_type = file_classification(pages).doc_type
    types = {page.page_num: _rule_page_type(page, file_type) for page in pages}
    if requested:
        types = {page.page_num: _within(requested, types[page.page_num], page) for page in pages}
    return types


def plan_segments(pages: list[PageInspectionResult], page_types: dict[int, str]) -> list[Segment]:
    """Group pages into documents. Identity types take one page each.

    ponytail: an invoice closes on the page that prints its total, so a cover letter right before an
    invoice joins it. Add a reviewer split action if that shows up in real bundles.
    """
    segments: list[Segment] = []
    run: list[int] = []
    run_kind = ""

    def close() -> None:
        nonlocal run, run_kind
        if run:
            segments.append(Segment(run_kind, tuple(run)))
        run, run_kind = [], ""

    for page in pages:
        kind = page_types.get(page.page_num, "unrecognized")
        if kind in NOT_A_DOCUMENT:
            close()
            continue
        spec = CATALOG.get(kind)
        if spec is None or spec.single_page:
            close()
            segments.append(Segment(kind, (page.page_num,)))
            continue
        if kind != run_kind:
            close()
            run_kind = kind
        run.append(page.page_num)
        if kind == "invoice_kesehatan" and has_total_line(page):
            close()
    close()
    return segments


def split_pdf(raw_bytes: bytes, pages: tuple[int, ...]) -> bytes:
    """A new PDF with only these 1-based pages, in order."""
    with fitz.open(stream=raw_bytes, filetype="pdf") as source, fitz.open() as part:
        for number in pages:
            part.insert_pdf(source, from_page=number - 1, to_page=number - 1)
        return part.tobytes(garbage=3, deflate=True)
