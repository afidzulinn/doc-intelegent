"""Synthetic KTP rows only. Keep the source, display and structured fields distinct."""
import json
from types import SimpleNamespace

import pytest

from app.config import settings
from app.document_reading import extract_generic_pairs, load_pages_reading_content
from app.extractors import ClassificationResult, extract_ktp_fields
from app.ingest_pipeline import ExtractedVersion
from app.ocr import OCRWord, PageInspectionResult
from app.security import EncryptedFileStore
from app.structured.evidence import labelled
from app.structured.planner import plan_pages
from app.structured.spreadsheet import csv_bytes


@pytest.mark.parametrize("line,expected", [
    ("Jenis Kelamin : PEREMPUAN Gol. Darah :", [("Jenis Kelamin", "PEREMPUAN")]),
    ("Jenis Kelamin: LAKI-LAKI Gol. Darah: -", [("Jenis Kelamin", "LAKI-LAKI")]),
    ("JENIS KELAMIN:LAKI-LAKIGol.Darah:AB", [("JENIS KELAMIN", "LAKI-LAKI"), ("Gol.Darah", "AB")]),
    ("Jenis Kelamin : PEREMPUAN Gol Darah O", [("Jenis Kelamin", "PEREMPUAN"), ("Gol Darah", "O")]),
    ("Jenis Kelamin： Laki-laki Golongan Darah： A+", [("Jenis Kelamin", "Laki-laki"), ("Golongan Darah", "A+")]),
    ("Jenis Kelamin : Gol. Darah : B", [("Gol. Darah", "B")]),
    ("Jenis Kelamin: Gol. Darah:", []),
    ("Catatan: periksa Gol. Darah: AB", [("Catatan", "periksa Gol. Darah: AB")]),
    ("Waktu: 12:45", [("Waktu", "12:45")]),
])
def test_only_split_the_adjacent_ktp_labels(line, expected):
    pairs = extract_generic_pairs(line + "\n" + line, page_num=3)
    assert pairs == [{"label": label, "value": value, "page_num": 3} for label, value in expected]
    assert extract_generic_pairs(line, page_num=3, max_pairs=1) == pairs[:1]


def test_existing_encrypted_page_is_read_without_rewriting_or_unmasking(tmp_path):
    store = EncryptedFileStore(tmp_path / "private")
    row = SimpleNamespace(page_num=2, encrypted_ocr_key="page.enc", extraction_method="paddleocr_ppocrv5",
                          page_doc_type="ktp", status="completed", attempts=1, processing_ms=1)
    line = "Jenis Kelamin : PEREMPUAN Gol. Darah :"
    payload = json.dumps({"full_text": line}).encode()
    store.save_bytes(row.encrypted_ocr_key, payload)
    pages, _, pairs, _ = load_pages_reading_content([row], store, allow_raw_text=True)
    assert pages[0]["text"] == line and store.read_bytes(row.encrypted_ocr_key) == payload
    assert pairs == [{"page_num": 2, "label": "Jenis Kelamin", "value": "PEREMPUAN"}]
    exported = csv_bytes(dict(generic_pairs=pairs, fields=[], kk_members=[], detected_tables=[]))
    assert b"PEREMPUAN" in exported and b"Darah" not in exported
    assert load_pages_reading_content([row], store, allow_raw_text=False)[2] == []


def test_gender_and_blood_group_have_separate_evidence():
    words = [OCRWord("Jenis Kelamin :", [2, 5, 95, 20]), OCRWord("LAKI-LAKI", [100, 5, 160, 20], .94),
             OCRWord("Gol. Darah :", [165, 5, 240, 20], .5), OCRWord("AB", [246, 5, 269, 20], .61)]
    page = PageInspectionResult(1, "digital_text", 1, words=words, full_text=" ".join(w.text for w in words),
                                page_size=(300, 90))
    gender = next(f for f in extract_ktp_fields(words) if f.field_name == "jenis_kelamin")
    assert gender.field_value == "LAKI-LAKI" and gender.status == "ditemukan"
    assert gender.bbox == words[1].bbox and gender.confidence == .94
    blood = labelled(page, "ktp")["golongan_darah"]
    assert blood.value == "AB" and blood.box == words[3].bbox and blood.score == .61


def test_one_ocr_box_and_empty_adjacent_field_cannot_be_filled_from_other_text(monkeypatch):
    monkeypatch.setattr(settings, "qwen_vl_enabled", True)
    line = "Jenis Kelamin: PEREMPUAN Gol. Darah :"
    words = [OCRWord(line, [3, 5, 270, 20]), OCRWord("Blok A", [2, 41, 70, 62])]
    page = PageInspectionResult(1, "digital_text", 1, words=words, full_text=line + "\nBlok A",
                                page_size=(300, 90))
    gender = next(f for f in extract_ktp_fields(words) if f.field_name == "jenis_kelamin")
    assert gender.field_value == "PEREMPUAN" and gender.bbox == words[0].bbox
    document = ExtractedVersion(ClassificationResult("ktp", "sensitive_pii", .99),
                                {"jenis_kelamin": (gender, None)}, [], "needs_review", {1: "ktp"})
    guesses = [("golongan_darah", "A"), ("jenis_kelamin", "PEREMPUAN Gol. Darah")]
    plan = plan_pages([page], settings, lambda: False, lambda *_: guesses, document=document)
    assert not plan.proposals and plan.rejected == 2
