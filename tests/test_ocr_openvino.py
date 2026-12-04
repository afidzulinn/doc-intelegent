from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from app.config import settings
from app.ocr_engines import active_engine
from app.ocr_openvino import OpenVinoSession, available_devices, precision_hint
from app.ocr_runtime import choose_device, choose_precision


def test_intel_devices_need_the_onnx_backend(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "ocr_device", "intel_gpu")
    assert choose_device("onnxruntime") == "intel_gpu"
    with pytest.raises(ValueError):
        choose_device("paddle")


def test_intel_precision_labels_follow_the_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    eng = active_engine()
    monkeypatch.setattr(settings, "ocr_precision", "auto")
    assert choose_precision(eng, "onnxruntime", "intel_gpu") == "fp32"
    assert precision_hint("intel_gpu", "auto") == "f32"
    monkeypatch.setattr(settings, "ocr_precision", "fp16")
    assert choose_precision(eng, "onnxruntime", "intel_gpu") == "fp16"
    assert choose_precision(eng, "onnxruntime", "intel_cpu") == "fp32"
    assert precision_hint("intel_gpu", "fp16") == "f16"
    assert precision_hint("intel_cpu", "fp16") == "f32"


def _tiny_model(folder: Path) -> Path:
    """y = relu(x) * 2 with a dynamic NCHW input, the same calling shape as the OCR models."""
    ov = pytest.importorskip("openvino")
    ops = pytest.importorskip("openvino.opset13")
    x = ops.parameter(ov.PartialShape([-1, 3, -1, -1]), ov.Type.f32, name="x")
    y = ops.multiply(ops.relu(x), ops.constant(np.float32(2.0)))
    y.output(0).get_tensor().set_names({"y"})
    path = folder / "tiny.xml"
    ov.save_model(ov.Model([y], [x], "tiny"), str(path))
    return path


@pytest.mark.parametrize("device", ["intel_cpu", "intel_gpu"])
def test_ocria_nano_reads_on_openvino(device: str) -> None:
    """Same synthetic scan and expected strings as the ONNX Runtime CPU test in test_cv_canonical_ocria."""
    pytest.importorskip("openvino")
    from app.ocr_engines import ocria_nano_dir
    from app.ocria_nano import OcriaNanoPipeline, ocria_files_present
    from tests.test_cv_canonical_ocria import _make_clean_scan

    if not ocria_files_present(ocria_nano_dir()):
        pytest.skip("models/ocria-nano-1 not provisioned")
    if device == "intel_gpu" and "GPU" not in [d.split(".")[0] for d in available_devices()]:
        pytest.skip("no Intel GPU visible to OpenVINO")
    out = OcriaNanoPipeline(ocria_nano_dir(), device=device, threads=2).predict(_make_clean_scan())[0]["res"]
    joined = " ".join(out["rec_texts"]).upper().replace("–", "-").replace("—", "-")
    assert "INDONESIA" in joined
    assert "EXIMBANK" in joined
    assert "LPEI-2026-00981" in joined


@pytest.mark.parametrize("device", ["intel_cpu", "intel_gpu"])
def test_openvino_session_matches_numpy(device: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    model = _tiny_model(tmp_path)
    if device == "intel_gpu" and "GPU" not in [d.split(".")[0] for d in available_devices()]:
        pytest.skip("no Intel GPU visible to OpenVINO")
    monkeypatch.setattr(settings, "paddle_cache_dir", tmp_path / "paddleocr")
    session = OpenVinoSession(model, device=device, threads=2)
    assert session.get_inputs()[0].name == "x"
    assert session.get_outputs()[0].name == "y"
    for shape in ((1, 3, 48, 160), (4, 3, 48, 320)):  # two shapes, like width-bucketed recognition
        x = np.random.default_rng(0).standard_normal(shape).astype(np.float32)
        (out,) = session.run(["y"], {"x": x})
        assert out.shape == shape
        np.testing.assert_allclose(out, np.maximum(x, 0) * 2, rtol=1e-2, atol=1e-2)
