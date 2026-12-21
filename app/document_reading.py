"""Assemble per-page reading text, generic key-value pairs, and tables for the document inspector API.

Decrypts stored OCR page payloads strictly in memory (never logs raw text or PII),
respects document sensitivity / `pii:read_unmasked` clearance, and recovers structured
tables and label-value pairs for arbitrary unstructured documents.
"""

from __future__ import annotations

import json
import re
from typing import Any, Sequence

from app.canonical.tables import extract_tables_from_words
from app.ktp_row import GENDER_ROW
from app.ocr import OCRWord
from app.security import EncryptedFileStore

_KV_LINE_RE = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9 /\-\.\(\)]{1,38}?)\s*[:=]\s*(.+?)\s*$")


def _line_pairs(line: str):
    row = GENDER_ROW.match(line)
    if row and row["blood_label"]:
        for label, value in ((row["label"], row["gender"]), (row["blood_label"], row["blood"])):
            if value.strip() not in ("", "-"):
                yield label, value.strip()
    elif match := _KV_LINE_RE.match(line):
        yield match.group(1).strip(" :-="), match.group(2).strip()


def extract_generic_pairs(full_text: str, *, page_num: int = 1, max_pairs: int | None = None) -> list[dict[str, Any]]:
    """Extract clean label: value pairs from unstructured text without inventing missing values."""
    pairs: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for raw_line in full_text.splitlines():
        line = " ".join(raw_line.split())
        if not line or len(line) < 4:
            continue
        for label, value in _line_pairs(line):
            if not label or not value or len(label.split()) > 6:
                continue
            # Skip URLs and timestamps split on a colon.
            if label.lower() in ("http", "https", "mailto") or label.isdigit():
                continue
            key = (label.lower(), value)
            if key in seen:
                continue
            if max_pairs is not None and len(pairs) >= max_pairs:
                return pairs
            seen.add(key)
            pairs.append({"label": label, "value": value, "page_num": page_num})
    return pairs


def load_pages_reading_content(
    page_rows: Sequence[Any],
    file_store: EncryptedFileStore,
    *,
    allow_raw_text: bool,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], int]:
    """Return (enriched_pages, detected_tables, generic_pairs, total_word_count)."""
    enriched_pages: list[dict[str, Any]] = []
    detected_tables: list[dict[str, Any]] = []
    generic_pairs: list[dict[str, Any]] = []
    total_words = 0

    for p in page_rows:
        page_num = int(p.page_num)
        page_text: str | None = None
        word_count = 0
        redacted = False

        ocr_key = getattr(p, "encrypted_ocr_key", None)
        if ocr_key and file_store.exists(ocr_key):
            try:
                cached = json.loads(file_store.read_bytes(ocr_key).decode("utf-8"))
            except (OSError, ValueError, TypeError):
                cached = None
            if isinstance(cached, dict):
                raw_text = str(cached.get("full_text") or "")
                raw_words = cached.get("words") or []
                word_count = len(raw_words) if raw_words else len(raw_text.split())
                total_words += word_count

                if allow_raw_text:
                    page_text = raw_text
                    if raw_words:
                        ocr_words = [
                            OCRWord(
                                text=str(w["text"]),
                                bbox=[float(v) for v in w["bbox"]],
                                confidence=float(w.get("confidence", 0.9)),
                            )
                            for w in raw_words
                            if isinstance(w, dict) and w.get("text") and isinstance(w.get("bbox"), list) and len(w["bbox"]) == 4
                        ]
                        for tbl in extract_tables_from_words(ocr_words, page_num=page_num):
                            detected_tables.append(
                                {
                                    "table_id": tbl.table_id,
                                    "page_num": tbl.page_num,
                                    "n_rows": tbl.n_rows,
                                    "n_cols": tbl.n_cols,
                                    "headers": tbl.headers,
                                    "rows": tbl.to_matrix(),
                                }
                            )
                    generic_pairs.extend(extract_generic_pairs(raw_text, page_num=page_num))
                else:
                    redacted = True

        enriched_pages.append(
            {
                "page_num": page_num,
                "extraction_method": p.extraction_method,
                "page_doc_type": p.page_doc_type,
                "status": p.status,
                "attempts": p.attempts,
                "processing_ms": round(float(p.processing_ms), 2) if p.processing_ms is not None else None,
                "word_count": word_count,
                "text": page_text,
                "redacted": redacted,
            }
        )

    return enriched_pages, detected_tables, generic_pairs, total_words
