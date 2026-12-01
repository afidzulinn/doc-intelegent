"""Unit tests for gated FP16 ONNX OCR precision selection and parity helpers."""

from __future__ import annotations

import pytest

from app.config import settings
from app.ocr_engines import ENGINES, model_path
from app.ocr_fp16 import FP16_FILENAME, verify_fp16_parity_and_speed
from app.ocr_gpu import gpu_runtime_available
from app.ocr_runtime import choose_precision, fp16_available


def test_choose_precision_respects_device_and_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    eng = ENGINES["ppocrv5_mobile"]
    monkeypatch.setattr(settings, "ocr_precision", "fp32")
    assert choose_precision(eng, "onnxruntime", "gpu") == "fp32"

    monkeypatch.setattr(settings, "ocr_precision", "auto")
    assert choose_precision(eng, "onnxruntime", "cpu") == "fp32"
    assert choose_precision(eng, "paddle", "gpu") == "fp32"
    expected = "fp16" if fp16_available(eng) else "fp32"
    assert choose_precision(eng, "onnxruntime", "gpu") == expected

    monkeypatch.setattr(settings, "ocr_precision", "invalid")
    with pytest.raises(ValueError, match="OCR_PRECISION"):
        choose_precision(eng, "onnxruntime", "gpu")


def test_ppocrv5_fp16_artifacts_pass_gpu_parity_gate_when_present() -> None:
    if not gpu_runtime_available():
        pytest.skip("onnxruntime-gpu not available")
    det_dir = model_path("PP-OCRv5_mobile_det")
    if not (det_dir / FP16_FILENAME).is_file():
        pytest.skip("inference_fp16.onnx not built yet")
    rep = verify_fp16_parity_and_speed(det_dir, warmup_runs=1, timed_runs=3)
    assert rep.passed is True
    assert rep.all_finite is True
    assert rep.cosine_similarity >= 0.995
