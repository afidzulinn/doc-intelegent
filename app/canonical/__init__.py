"""Vendor-neutral canonical document representation (schema `canon-1`)."""

from app.canonical.builder import build_canonical_document, build_canonical_page
from app.canonical.models import (
    CANONICAL_SCHEMA_VERSION,
    BBox,
    CanonicalBlock,
    CanonicalDocument,
    CanonicalLine,
    CanonicalPage,
    CanonicalTable,
    CanonicalTableCell,
    CanonicalToken,
)
from app.canonical.tables import extract_tables_from_words

__all__ = [
    "CANONICAL_SCHEMA_VERSION",
    "BBox",
    "CanonicalBlock",
    "CanonicalDocument",
    "CanonicalLine",
    "CanonicalPage",
    "CanonicalTable",
    "CanonicalTableCell",
    "CanonicalToken",
    "build_canonical_document",
    "build_canonical_page",
    "extract_tables_from_words",
]
