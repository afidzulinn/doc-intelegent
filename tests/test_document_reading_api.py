"""Unit tests for generic key-value extraction, table recovery, and encrypted page reading payloads."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from app.document_reading import extract_generic_pairs, load_pages_reading_content
from app.security import EncryptedFileStore


@dataclass
class _StubPageRow:
    page_num: int
    extraction_method: str
    page_doc_type: str
    status: str
    attempts: int
    processing_ms: float
    encrypted_ocr_key: str


def test_extract_generic_pairs_reads_unstructured_kv_and_skips_urls() -> None:
    sample = (
        "INVOICE EKSPOR\n"
        "Nomor Faktur: INV-2026-0042\n"
        "Tanggal: 01-12-2026\n"
        "Total Nilai: USD 125.000\n"
        "https://example.invalid/ignore\n"
        "12: 30\n"
    )
    pairs = extract_generic_pairs(sample, page_num=1)
    by_label = {p["label"]: p["value"] for p in pairs}
    assert by_label["Nomor Faktur"] == "INV-2026-0042"
    assert by_label["Tanggal"] == "01-12-2026"
    assert by_label["Total Nilai"] == "USD 125.000"
    assert "https" not in by_label
    assert "12" not in by_label


def test_load_pages_reading_content_returns_text_tables_and_respects_redaction(tmp_path: Path) -> None:
    store = EncryptedFileStore(tmp_path / "priv")
    ocr_key = "tenant/doc/v1/pages/page_1.ocr.enc"

    # Build a synthetic 3x3 table in word boxes plus key-value lines
    words = []
    rows = [
        ("No", "Komoditas", "Nilai"),
        ("1", "Kopi", "USD100"),
        ("2", "Kakao", "USD200"),
    ]
    col_x = [(20, 60), (160, 260), (380, 480)]
    for r_i, row in enumerate(rows):
        y1 = 100.0 + r_i * 30.0
        for (x1, x2), tok in zip(col_x, row):
            words.append({"text": tok, "bbox": [x1, y1, x2, y1 + 16.0], "confidence": 0.97})

    payload = {
        "page_num": 1,
        "extraction_method": "paddleocr_ppocrv5",
        "text_quality_score": 0.0,
        "full_text": "Nomor Dokumen: DOC-991\nNo Komoditas Nilai\n1 Kopi USD100\n2 Kakao USD200",
        "words": words,
    }
    store.save_bytes(ocr_key, json.dumps(payload).encode("utf-8"))
    page_row = _StubPageRow(1, "paddleocr_ppocrv5", "dokumen_umum", "completed", 1, 342.5, ocr_key)

    pages, tables, pairs, total_words = load_pages_reading_content([page_row], store, allow_raw_text=True)
    assert total_words == 9
    assert pages[0]["processing_ms"] == 342.5
    assert pages[0]["redacted"] is False
    assert "DOC-991" in (pages[0]["text"] or "")
    assert len(tables) == 1
    assert tables[0]["n_rows"] == 3 and tables[0]["n_cols"] == 3
    assert any(p["label"] == "Nomor Dokumen" and p["value"] == "DOC-991" for p in pairs)

    # When PII text is restricted, raw text/tables/pairs are redacted while timing & word count remain
    red_pages, red_tables, red_pairs, red_words = load_pages_reading_content([page_row], store, allow_raw_text=False)
    assert red_words == 9
    assert red_pages[0]["text"] is None
    assert red_pages[0]["redacted"] is True
    assert red_tables == []
    assert red_pairs == []
