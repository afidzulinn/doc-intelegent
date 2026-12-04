"""Experiment: run the fast OCR pipeline on Intel CPU or Intel GPU through OpenVINO.

OCR_DEVICE=intel_cpu or intel_gpu. Needs the `openvino` package (`pip install -e '.[openvino]'`).
OpenVINO reads the same `inference.onnx` files; no conversion step is needed.

`OpenVinoSession` copies the small part of `onnxruntime.InferenceSession` that `app.ocr_fast` uses
(`get_inputs`, `get_outputs`, `run`), so the pipeline code stays the same.

Known limits of the experiment:
- Detection and recognition inputs have dynamic shapes. The GPU plugin compiles kernels per new
  shape, so the first pages are slow. Compiled kernels are cached under `models/openvino_cache`.
- Compute precision is FP32 on both devices. OCR_PRECISION=fp16 switches the GPU to FP16, which
  misread a character in the first test (see `precision_hint`).
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from app.config import settings

INTEL_DEVICES = {"intel_cpu": "CPU", "intel_gpu": "GPU"}


@dataclass(frozen=True)
class _Port:
    name: str


def openvino_device(device: str) -> str:
    if device not in INTEL_DEVICES:
        raise ValueError(f"Bukan perangkat OpenVINO: {device}")
    return INTEL_DEVICES[device]


def precision_hint(device: str, wanted: str) -> str:
    """f32 unless OCR_PRECISION=fp16 on the GPU.

    The GPU plugin's own default (f16) made OCRia-nano-1 read "LPEI" as "LPEL" on a clean synthetic
    scan (Intel UHD, 4 Dec 2026); f32 read it right at the same warm speed.
    """
    return "f16" if device == "intel_gpu" and wanted == "fp16" else "f32"


def available_devices() -> list[str]:
    """OpenVINO device names on this machine, e.g. ["CPU", "GPU"]. Empty when openvino is missing."""
    try:
        import openvino as ov
    except ImportError:
        return []
    return list(ov.Core().available_devices)


class OpenVinoSession:
    """A compiled OpenVINO model behind the `InferenceSession` calls that `app.ocr_fast` makes."""

    def __init__(self, model_file: Path, *, device: str, threads: int) -> None:
        try:
            import openvino as ov
        except ImportError as exc:
            raise RuntimeError(f"OCR_DEVICE={device} membutuhkan paket openvino: pip install -e '.[openvino]'") from exc

        target = openvino_device(device)
        core = ov.Core()
        if not any(name.split(".")[0] == target for name in core.available_devices):
            raise RuntimeError(f"OCR_DEVICE={device}: OpenVINO tidak menemukan perangkat {target} (ada: {core.available_devices})")
        cache_dir = settings.paddle_cache_dir.parent / "openvino_cache"
        cache_dir.mkdir(parents=True, exist_ok=True)
        config: dict[str, Any] = {
            "PERFORMANCE_HINT": "LATENCY",
            "INFERENCE_PRECISION_HINT": precision_hint(device, settings.ocr_precision),
            "CACHE_DIR": str(cache_dir),
        }
        if target == "CPU":
            config["INFERENCE_NUM_THREADS"] = max(1, threads)
        self.device = device
        self._compiled = core.compile_model(core.read_model(str(model_file)), target, config)
        self._request = self._compiled.create_infer_request()
        self._lock = threading.Lock()

    def get_inputs(self) -> list[_Port]:
        return [_Port(port.get_any_name()) for port in self._compiled.inputs]

    def get_outputs(self) -> list[_Port]:
        return [_Port(port.get_any_name()) for port in self._compiled.outputs]

    def get_providers(self) -> list[str]:
        return [f"OpenVINO:{openvino_device(self.device)}"]

    def run(self, output_names: list[str] | None, feed: dict[str, np.ndarray]) -> list[np.ndarray]:
        # ponytail: one infer request behind a lock (ORT sessions are thread-safe, infer requests are not);
        # an AsyncInferQueue if pages ever read in parallel
        names = output_names or [port.name for port in self.get_outputs()]
        with self._lock:
            results = self._request.infer(feed)
            return [np.array(results[self._compiled.output(name)]) for name in names]
