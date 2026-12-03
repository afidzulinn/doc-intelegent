"""Unit tests for the native fast ONNX OCR pipeline helpers and bidirectional KTP crop recovery."""

from __future__ import annotations

import numpy as np

from app.extractors import extract_ktp_fields
from app.ocr import OCRWord
from app.ocr_fast import (
    REC_MAX_BATCH,
    _compute_sideways_share,
    decode_ctc_with_spans,
    load_det_config,
    load_rec_config,
    plan_width_buckets,
)
from app.ocr_engines import model_path
from app.page_quality import fast_u8_percentiles


def test_plan_width_buckets_splits_wide_aspect_spread_and_caps_batch_size() -> None:
    # Mix of short words (80-110 px) and long sentences (600-720 px)
    widths = [80, 95, 100, 105, 110, 620, 650, 680, 700, 720]
    buckets = plan_width_buckets(widths, max_batch=REC_MAX_BATCH, max_spread=1.65, min_split_batch=4)
    assert len(buckets) == 2
    flat = [idx for batch in buckets for idx in batch]
    assert sorted(flat) == list(range(len(widths)))
    # Short words must not be padded to 720 px alongside long sentences
    first_max = max(widths[i] for i in buckets[0])
    second_min = min(widths[i] for i in buckets[1])
    assert first_max <= 110
    assert second_min >= 620


def test_decode_ctc_with_spans_collapses_blanks_and_computes_word_spans() -> None:
    # Charset: 0=blank, 1='A', 2='B', 3=' ', 4='C'
    charset = ("blank", "A", "B", " ", "C")
    # Sequence of 8 timesteps: A, A, blank, B, space, C, blank, blank -> "AB C"
    seq = [1, 1, 0, 2, 3, 4, 0, 0]
    probs = np.full((1, len(seq), len(charset)), 0.01, dtype=np.float32)
    for t, c in enumerate(seq):
        probs[0, t, c] = 0.96

    texts, scores, spans = decode_ctc_with_spans(probs, charset, valid_widths=[160], batch_width=160)
    assert texts == ["AB C"]
    assert 0.95 <= scores[0] <= 0.97
    assert len(spans[0]) == 2
    # Word 1 ("AB") covers steps 0..3 -> [0.0, 0.5], Word 2 ("C") covers step 5 -> [0.625, 0.75]
    assert spans[0][0][0] == 0.0
    assert spans[0][0][1] < spans[0][1][0]
    assert spans[0][1][1] <= 1.0


def test_fast_u8_percentiles_matches_numpy_on_gradient() -> None:
    grad = np.tile(np.arange(256, dtype=np.uint8), (32, 1))
    q_fast = fast_u8_percentiles(grad, (0.5, 1.0, 50.0, 99.0))
    q_np = [float(v) for v in np.percentile(grad, [0.5, 1.0, 50.0, 99.0])]
    for a, b in zip(q_fast, q_np):
        assert abs(a - b) <= 1.5


def test_compute_sideways_share_distinguishes_horizontal_vs_vertical_boxes() -> None:
    horiz = [np.array([[0, i * 20], [120, i * 20], [120, i * 20 + 16], [0, i * 20 + 16]], dtype=np.float32) for i in range(8)]
    vert = [np.array([[i * 20, 0], [i * 20 + 16, 0], [i * 20 + 16, 120], [i * 20, 120]], dtype=np.float32) for i in range(8)]
    assert _compute_sideways_share(horiz) == 0.0
    assert _compute_sideways_share(vert) == 1.0


def test_config_loaders_read_installed_ppocrv5_yaml() -> None:
    det_dir = model_path("PP-OCRv5_mobile_det")
    rec_dir = model_path("latin_PP-OCRv5_mobile_rec")
    if not (det_dir / "inference.yml").is_file() or not (rec_dir / "inference.yml").is_file():
        return
    det_cfg = load_det_config(det_dir)
    rec_cfg = load_rec_config(rec_dir)
    assert det_cfg.limit_type == "min"
    assert det_cfg.max_side_limit >= 1800
    assert rec_cfg.img_h == 48
    assert rec_cfg.charset[0] == "blank"
    assert rec_cfg.charset[-1] == " "


def test_ktp_bidirectional_date_crop_recovery(monkeypatch) -> None:
    """When NIK is valid 16 digits but tanggal_lahir is garbled, re-OCR the date crop and accept if it matches NIK."""
    # Female born 03-11-1981 -> NIK DD = 03 + 40 = 43, MM = 11, YY = 81
    words = [
        OCRWord("NIK", [10, 40, 40, 56], 0.99),
        OCRWord("7401114311810835", [60, 40, 260, 56], 0.99),
        OCRWord("Nama", [10, 70, 50, 86], 0.99),
        OCRWord("DEWI", [60, 70, 110, 86], 0.99),
        OCRWord("MELANI", [115, 70, 190, 86], 0.99),
        OCRWord("Tempat/Tgl", [10, 100, 90, 116], 0.98),
        OCRWord("Lahir", [95, 100, 130, 116], 0.98),
        OCRWord("BUTON,", [140, 100, 200, 116], 0.95),
        OCRWord("G3-11-1981", [205, 100, 300, 116], 0.72),
    ]
    dummy_img = np.full((200, 400, 3), 255, dtype=np.uint8)
    monkeypatch.setattr("app.extractors.reocr_field_crop", lambda _img, _bbox: ("BUTON, 03-11-1981", 0.96))

    fields = {f.field_name: f for f in extract_ktp_fields(words, page_image=dummy_img, enable_crop_reocr=True)}
    assert fields["nik"].field_value == "7401114311810835"
    assert fields["tanggal_lahir"].field_value == "1981-11-03"
    assert fields["tanggal_lahir"].status == "ditemukan"
