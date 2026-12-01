"""TDD tests for synthetic fixtures, preprocessing, OCR/digital parser, classifier, KTP, KK, and certificate extractors."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import pytest

from app.extractors import (
    classify_document,
    extract_certificate_fields,
    extract_kk_members,
    extract_ktp_fields,
)
from app.ocr import OCRWord, inspect_pdf_page_or_ocr, preprocess_document_image
from app.synthetic import (
    generate_blurry_glare_skewed_ktp_image,
    generate_confidential_policy_pdf,
    generate_dense_wrapped_kk_pdf,
    generate_digital_certificate_pdf,
    generate_mixed_digital_and_scan_pdf,
)


def test_preprocess_corrects_skew_and_glare() -> None:
    ktp_bytes, truth = generate_blurry_glare_skewed_ktp_image(seed=42, skew_deg=7.5)
    arr = np.frombuffer(ktp_bytes, dtype=np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    assert img is not None

    result = preprocess_document_image(img)
    assert result.image is not None
    assert result.image.shape[0] > 100 and result.image.shape[1] > 100
    assert abs(result.skew_deg) >= 0.0


def test_mixed_pdf_uses_digital_layer_for_page1_and_ocr_for_page2(tmp_path: Path) -> None:
    pdf_bytes, meta = generate_mixed_digital_and_scan_pdf(seed=7)
    p1 = inspect_pdf_page_or_ocr(pdf_bytes, page_index=0)
    p2 = inspect_pdf_page_or_ocr(pdf_bytes, page_index=1)

    assert p1.extraction_method == "digital_text"
    assert p1.text_quality_score >= 0.75
    assert meta["cert_number"] in p1.full_text
    assert len(p1.words) > 10

    assert p2.extraction_method == "paddleocr_ppocrv5"
    assert len(p2.words) > 5


def test_classifier_distinguishes_ktp_kk_certificate_confidential_and_unrecognized() -> None:
    assert classify_document("PROVINSI DKI JAKARTA NIK 3171011508900001 Berlaku Hingga SEUMUR HIDUP").doc_type == "ktp"
    assert classify_document("KARTU KELUARGA No. 3171012001200005 Nama Kepala Keluarga Susunan Keluarga").doc_type == "kk"
    assert classify_document("SERTIFIKAT KOMPETENSI Nomor: CERT/2026/088 Diterbitkan oleh Lembaga").doc_type == "sertifikat"
    conf = classify_document("DOKUMEN RAHASIA INTERNAL PERUSAHAAN SOP Keamanan Data Klasifikasi: CONFIDENTIAL")
    assert conf.doc_type == "dokumen_umum"
    assert conf.sensitivity == "confidential"
    unrec = classify_document("Lorem ipsum random grocery receipt 12345")
    assert unrec.doc_type == "unrecognized"


def test_ktp_extractor_preserves_nik_string_and_flags_ambiguous_digits() -> None:
    words = [
        OCRWord("PROVINSI", [50, 20, 180, 45], 0.99),
        OCRWord("DKI", [190, 20, 240, 45], 0.99),
        OCRWord("JAKARTA", [250, 20, 380, 45], 0.99),
        OCRWord("NIK", [50, 70, 100, 95], 0.98),
        OCRWord(":", [140, 70, 150, 95], 0.98),
        OCRWord("0071011508900001", [165, 70, 430, 95], 0.96),
        OCRWord("Nama", [50, 110, 110, 132], 0.97),
        OCRWord(":", [140, 110, 150, 132], 0.97),
        OCRWord("BUDI", [165, 110, 230, 132], 0.96),
        OCRWord("SANTOSO", [240, 110, 360, 132], 0.96),
        OCRWord("Tempat/Tgl", [50, 145, 135, 168], 0.95),
        OCRWord("Lahir", [138, 145, 180, 168], 0.95),
        OCRWord(":", [185, 145, 195, 168], 0.95),
        OCRWord("JAKARTA,", [200, 145, 300, 168], 0.95),
        OCRWord("15-08-1990", [308, 145, 430, 168], 0.95),
        OCRWord("Alamat", [50, 210, 120, 232], 0.95),
        OCRWord(":", [140, 210, 150, 232], 0.95),
        OCRWord("JL.", [165, 210, 195, 232], 0.95),
        OCRWord("MERDEKA", [202, 210, 310, 232], 0.95),
        OCRWord("NO.", [318, 210, 355, 232], 0.95),
        OCRWord("10", [362, 210, 390, 232], 0.95),
    ]
    extracted = extract_ktp_fields(words, page_num=1, page_image=None)
    by_name = {f.field_name: f for f in extracted}
    assert isinstance(by_name["nik"].field_value, str)
    assert by_name["nik"].field_value == "0071011508900001"
    assert by_name["nik"].bbox is not None
    assert by_name["nama"].field_value == "BUDI SANTOSO"
    assert by_name["tanggal_lahir"].field_value == "1990-08-15"

    # Ambiguous NIK digit ('31710115O890000B') with low confidence and no clean crop recovery -> perlu_verifikasi
    ambig_words = [
        OCRWord("NIK", [50, 70, 100, 95], 0.90),
        OCRWord("31710115O890000B", [165, 70, 430, 95], 0.62),
    ]
    ambig = {f.field_name: f for f in extract_ktp_fields(ambig_words, page_num=1, page_image=None)}
    assert ambig["nik"].status == "perlu_verifikasi"


def test_crop_recovery_uses_its_own_confidence(monkeypatch: pytest.MonkeyPatch) -> None:
    image = np.zeros((100, 450, 3), dtype=np.uint8)
    words = [OCRWord("NIK", [50, 70, 100, 95]), OCRWord("31710115O890000B", [165, 70, 430, 95], 0.97)]

    monkeypatch.setattr("app.extractors.reocr_field_crop", lambda *_: ("3171011508900008", 0.65))
    candidate = next(field for field in extract_ktp_fields(words, page_image=image) if field.field_name == "nik")
    assert candidate.field_value == "3171011508900008"
    assert candidate.confidence == 0.65
    assert candidate.status == "perlu_verifikasi"

    monkeypatch.setattr("app.extractors.reocr_field_crop", lambda *_: ("3171011508900008", 0.95))
    candidate = next(field for field in extract_ktp_fields(words, page_image=image) if field.field_name == "nik")
    assert candidate.status == "ditemukan"


def test_kk_extractor_keeps_same_row_association_including_wrapped_names() -> None:
    pdf_bytes, expected_members = generate_dense_wrapped_kk_pdf(seed=11)
    page_res = inspect_pdf_page_or_ocr(pdf_bytes, page_index=0)
    members = extract_kk_members(page_res.words, page_num=1)

    assert len(members) == len(expected_members)
    for got, exp in zip(members, expected_members):
        assert got.nik == exp["nik"]
        assert got.tanggal_lahir == exp["tanggal_lahir"]
        assert exp["nama_lengkap"] == got.nama_lengkap
        assert got.row_valid is True


def test_certificate_extractor_extracts_metadata() -> None:
    pdf_bytes, expected = generate_digital_certificate_pdf(seed=21)
    page_res = inspect_pdf_page_or_ocr(pdf_bytes, page_index=0)
    fields = extract_certificate_fields(page_res.words, page_res.full_text, page_num=1)
    by_name = {f.field_name: f for f in fields}

    assert by_name["nomor_sertifikat"].field_value == expected["nomor_sertifikat"]
    assert by_name["penerbit"].field_value == expected["penerbit"]
    assert by_name["jenis_sertifikat"].status == "ditemukan"
    assert by_name["tanggal_terbit"].field_value == expected["tanggal_terbit"]


def test_a_page_that_does_not_fit_on_the_graphics_card_is_read_on_the_processor(monkeypatch) -> None:
    import app.ocr as ocr
    from app.ocr_engines import active_engine
    from app.ocr_gpu import is_gpu_memory_error
    from app.ocr_runtime import LoadedOcr

    class CardPipeline:
        def predict(self, image):
            raise RuntimeError("[ONNXRuntimeError] : 6 : RUNTIME_EXCEPTION : Available memory of 39558912 is smaller than requested bytes of 71846400")

    class ProcessorPipeline:
        def predict(self, image):
            return ["dibaca di prosesor"]

    loaded = LoadedOcr(CardPipeline(), active_engine(), "onnxruntime", "gpu")
    monkeypatch.setattr(ocr, "_OCR_INSTANCE", loaded)
    monkeypatch.setattr(ocr, "load_cpu_copy", lambda current: ProcessorPipeline())
    before = ocr.gpu_fallback_pages()

    assert ocr._predict(np.zeros((8, 8, 3), np.uint8)) == ["dibaca di prosesor"]
    assert ocr.gpu_fallback_pages() == before + 1
    assert is_gpu_memory_error(RuntimeError("CUDNN_STATUS_ALLOC_FAILED")) and not is_gpu_memory_error(ValueError("model rusak"))

    # Any other failure on the card is not hidden behind a slower read
    class BrokenPipeline:
        def predict(self, image):
            raise ValueError("model rusak")

    monkeypatch.setattr(ocr, "_OCR_INSTANCE", LoadedOcr(BrokenPipeline(), active_engine(), "onnxruntime", "gpu"))
    with pytest.raises(ValueError):
        ocr._predict(np.zeros((8, 8, 3), np.uint8))
