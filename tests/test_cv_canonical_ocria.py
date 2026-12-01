"""Unit tests for adaptive CV preprocessing, canon-1 canonical models, table recovery, OCRia-nano-1, and model registry."""

from __future__ import annotations

import cv2
import numpy as np
import pytest

from app.canonical import (
    CANONICAL_SCHEMA_VERSION,
    build_canonical_document,
    extract_tables_from_words,
)
from app.model_registry import MODEL_REGISTRY, detect_hardware_profile, inspect_installed_models
from app.ocr import OCRWord, PageInspectionResult, preprocess_document_image
from app.ocr_engines import ENGINES, is_installed, ocria_nano_dir
from app.ocria_nano import OcriaNanoPipeline, clean_latin, merge_collinear, ocria_files_present, order_quad
from app.page_quality import (
    estimate_skew_irls,
    map_bbox_with_homography,
    measure_page_quality,
    quarter_turn_transform,
    validate_quad_homography,
)


def _make_clean_scan() -> np.ndarray:
    img = np.full((600, 900, 3), 245, dtype=np.uint8)
    cv2.putText(img, "INDONESIA EXIMBANK", (80, 120), cv2.FONT_HERSHEY_SIMPLEX, 1.4, (20, 20, 20), 3, cv2.LINE_AA)
    cv2.putText(img, "CERTIFICATE NO: LPEI-2026-00981", (80, 220), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (20, 20, 20), 2, cv2.LINE_AA)
    cv2.putText(img, "ISSUED DATE: 15-08-2026", (80, 300), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (20, 20, 20), 2, cv2.LINE_AA)
    return img


def test_adaptive_quality_skips_clahe_on_clean_scan_and_triggers_on_shadow() -> None:
    clean = _make_clean_scan()
    q_clean = measure_page_quality(clean)
    assert not q_clean.is_blank
    assert not q_clean.needs_clahe
    prep = preprocess_document_image(clean)
    assert "clahe_lab" not in prep.applied_steps
    assert prep.quality is not None

    # Heavy left-to-right shadow gradient should trigger CLAHE
    grad = np.linspace(0.35, 1.0, 900, dtype=np.float32)[None, :, None]
    shadowed = np.clip(clean.astype(np.float32) * grad, 0, 255).astype(np.uint8)
    q_shadow = measure_page_quality(shadowed)
    assert q_shadow.needs_clahe
    prep_shadow = preprocess_document_image(shadowed)
    assert "clahe_lab" in prep_shadow.applied_steps

    blank = np.full((500, 700, 3), 248, dtype=np.uint8)
    q_blank = measure_page_quality(blank)
    assert q_blank.is_blank
    assert not q_blank.needs_clahe
    assert not q_blank.needs_sharpen


def test_homography_validation_rejects_degenerate_quad_and_accepts_rectangle() -> None:
    dst = np.array([[0, 0], [399, 0], [399, 299], [0, 299]], dtype=np.float32)
    good = np.array([[40, 30], [450, 35], [440, 330], [35, 325]], dtype=np.float32)
    mat_good = cv2.getPerspectiveTransform(good, dst)
    assert validate_quad_homography(good, dst, mat_good)

    # Severely pinched / acute-angle degenerate quad
    bad = np.array([[40, 30], [450, 30], [180, 90], [60, 320]], dtype=np.float32)
    mat_bad = cv2.getPerspectiveTransform(bad, dst)
    assert not validate_quad_homography(bad, dst, mat_bad)


def test_irls_deskew_ignores_outliers_and_tracks_coordinate_roundtrip() -> None:
    angles = [4.1, 4.0, 4.2, 3.9, 4.1, -14.5]
    lengths = [220.0, 250.0, 190.0, 210.0, 240.0, 60.0]
    est, inliers = estimate_skew_irls(angles, lengths)
    assert 3.8 <= est <= 4.3
    assert inliers > 0.85

    # Quarter-turn coordinate round-trip (90 deg CW then inverse)
    w, h = 800, 500
    t90 = quarter_turn_transform(w, h, 90)
    t90_inv = np.linalg.inv(t90)
    orig_box = [100.0, 50.0, 260.0, 90.0]
    turned_box = map_bbox_with_homography(orig_box, t90)
    recovered = map_bbox_with_homography(turned_box, t90_inv, bounds=(w, h))
    assert recovered == orig_box


def test_canonical_table_extraction_and_document_builder() -> None:
    words: list[OCRWord] = []
    # 4-row, 3-column table with clear vertical gutters
    rows_data = [
        ("No", "Komoditas", "Nilai"),
        ("1", "Kopi Arabika", "USD 120.000"),
        ("2", "Kakao Olahan", "USD 85.500"),
        ("3", "Minyak Sawit", "USD 240.000"),
    ]
    col_x = [(40, 80), (200, 380), (540, 700)]
    for r_idx, row_vals in enumerate(rows_data):
        y1 = 100.0 + r_idx * 34.0
        y2 = y1 + 18.0
        for (x1, x2), cell_txt in zip(col_x, row_vals):
            parts = cell_txt.split()
            span = (x2 - x1) / len(parts)
            for p_idx, part in enumerate(parts):
                words.append(
                    OCRWord(
                        text=part,
                        bbox=[x1 + p_idx * span, y1, x1 + (p_idx + 1) * span - 4.0, y2],
                        confidence=0.96,
                    )
                )

    tables = extract_tables_from_words(words, page_num=1)
    assert len(tables) == 1
    tbl = tables[0]
    assert tbl.n_rows == 4
    assert tbl.n_cols == 3
    assert tbl.headers == ["No", "Komoditas", "Nilai"]
    assert tbl.to_matrix()[2] == ["2", "Kakao Olahan", "USD 85.500"]

    inspection = PageInspectionResult(
        page_num=1,
        extraction_method="paddleocr_ppocrv5",
        text_quality_score=0.0,
        words=words,
        full_text="\n".join(" ".join(r) for r in rows_data),
        page_size=(800.0, 600.0),
    )
    doc = build_canonical_document("doc-001", "sertifikat", [inspection], ocr_engine="ppocrv5_mobile")
    assert doc.schema_version == CANONICAL_SCHEMA_VERSION
    assert len(doc.pages) == 1
    assert len(doc.pages[0].tables) == 1
    assert any(b.kind == "table" for b in doc.pages[0].blocks)


def test_prose_paragraph_not_detected_as_table() -> None:
    words: list[OCRWord] = []
    lines = [
        "Dokumen ini menerangkan bahwa perusahaan telah memenuhi persyaratan ekspor",
        "sesuai ketentuan yang berlaku di wilayah hukum Republik Indonesia tahun ini",
        "dan berlaku selama dua tahun sejak tanggal diterbitkan oleh pejabat berwenang.",
    ]
    for r_idx, line in enumerate(lines):
        x = 50.0
        y1 = 80.0 + r_idx * 28.0
        for tok in line.split():
            w = len(tok) * 9.0
            words.append(OCRWord(text=tok, bbox=[x, y1, x + w, y1 + 16.0], confidence=0.98))
            x += w + 8.0
    assert extract_tables_from_words(words, page_num=1) == []


def test_ocria_helpers_and_optional_local_inference() -> None:
    assert clean_latin("RЕPUBLІK INDОNESIA") == "REPUBLIK INDONESIA"
    q = order_quad(np.array([[100, 40], [10, 40], [10, 20], [100, 20]], dtype=np.float32))
    assert q[0][0] < q[1][0] and q[0][1] < q[3][1]

    b1 = np.array([[10, 20], [80, 20], [80, 40], [10, 40]], dtype=np.float32)
    b2 = np.array([[86, 20], [160, 20], [160, 40], [86, 40]], dtype=np.float32)
    merged = merge_collinear([b1, b2], gap=0.6)
    assert len(merged) == 1

    model_dir = ocria_nano_dir()
    if not ocria_files_present(model_dir):
        pytest.skip("models/ocria-nano-1 not provisioned")

    assert is_installed(ENGINES["ocria_nano"])
    pipe = OcriaNanoPipeline(model_dir, device="cpu", threads=2)
    out = pipe.predict(_make_clean_scan())[0]["res"]
    joined = " ".join(out["rec_texts"]).upper().replace("\u2013", "-").replace("\u2014", "-")
    assert "INDONESIA" in joined
    assert "EXIMBANK" in joined
    assert "LPEI-2026-00981" in joined


def test_model_registry_license_and_hardware_profile() -> None:
    by_id = {m.model_id: m for m in MODEL_REGISTRY}
    assert by_id["ppocrv5_mobile"].commercial_production_ok is True
    assert by_id["ocria_nano"].commercial_production_ok is False
    assert "USD 2 juta" in by_id["ocria_nano"].license_note

    audited = inspect_installed_models(include_sha256=False)
    assert len(audited) == len(MODEL_REGISTRY)
    hw = detect_hardware_profile()
    assert hw.cpu_threads >= 1
    assert hw.ram_total_gb > 0.0
    assert hw.recommended_ocr_device in ("cpu", "gpu")
