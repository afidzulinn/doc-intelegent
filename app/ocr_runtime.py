"""Load the active OCR engine on the fastest backend that works on this machine.

Two backends are known:

- `onnxruntime`: used when every model of the engine has an `inference.onnx` next to its Paddle
  files. On the reference laptop a certificate scan takes 2 to 3 s this way.
- `paddle`: the fallback. Detection runs on plain Paddle because it fails under oneDNN on
  paddlepaddle 3.3.1 (ConvertPirAttribute2RuntimeAttribute); recognition and line orientation are
  swapped to oneDNN after loading. The same scan takes 6 s or more.

`settings.ocr_backend` is "auto" (prefer onnxruntime), "onnxruntime", or "paddle".
`settings.ocr_device` is "cpu" or "gpu"; the card is only reachable through the onnxruntime backend.
"""

from __future__ import annotations

import os
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator

import numpy as np

from app.config import settings
from app.ocr_engines import LINE_ORIENTATION_MODEL, OcrEngine, active_engine, is_installed, model_path, ocria_nano_dir
from app.ocr_fp16 import FP16_FILENAME
from app.ocr_gpu import expose_cuda_libraries, gpu_engine_config, require_gpu
from app.ocr_openvino import INTEL_DEVICES

COMPONENTS = ("text_detection", "text_recognition", "textline_orientation")
CPU_THREADS = min(os.cpu_count() or 4, 8)


@dataclass
class LoadedOcr:
    pipeline: Any
    engine: OcrEngine
    backend: str  # "onnxruntime" | "paddle"
    device: str = "cpu"  # "cpu" | "gpu"
    precision: str = "fp32"  # "fp16" | "fp32"
    cpu_fallback: Any = None  # a processor copy, built the first time a page does not fit on the card


def onnx_available(engine: OcrEngine) -> bool:
    if engine.kind == "ocria_nano":
        return is_installed(engine)
    return all((model_path(name) / "inference.onnx").is_file() for name in engine.models)


def fp16_available(engine: OcrEngine) -> bool:
    """True when at least one ONNX component of `engine` has a gated FP16 artifact."""
    if engine.kind != "paddle":
        return False
    return any((model_path(name) / FP16_FILENAME).is_file() for name in engine.models)


def choose_precision(engine: OcrEngine, backend: str, device: str) -> str:
    wanted = settings.ocr_precision
    if wanted not in ("auto", "fp16", "fp32"):
        raise ValueError(f"OCR_PRECISION tidak dikenal: {wanted}")
    if device in INTEL_DEVICES:
        return "fp16" if device == "intel_gpu" and wanted == "fp16" else "fp32"  # see app.ocr_openvino.precision_hint
    if device != "gpu" or backend != "onnxruntime" or engine.kind != "paddle":
        return "fp32"
    if wanted == "fp32":
        return "fp32"
    if wanted == "fp16":
        if not fp16_available(engine):
            raise FileNotFoundError(
                f"Berkas {FP16_FILENAME} untuk {engine.label} belum tersedia; jalankan python -m scripts.optimize_ocr_fp16"
            )
        return "fp16"
    return "fp16" if fp16_available(engine) else "fp32"


def choose_backend(engine: OcrEngine) -> str:
    wanted = settings.ocr_backend
    if wanted not in ("auto", "onnxruntime", "paddle"):
        raise ValueError(f"OCR_BACKEND tidak dikenal: {wanted}")
    if engine.kind == "ocria_nano":
        if wanted == "paddle":
            raise ValueError("OCRia-nano-1 hanya berjalan lewat ONNX Runtime")
        if not onnx_available(engine):
            raise FileNotFoundError(f"Berkas ONNX OCRia-nano-1 belum lengkap di {ocria_nano_dir()}")
        return "onnxruntime"
    if wanted == "onnxruntime" and not onnx_available(engine):
        raise FileNotFoundError(f"Berkas inference.onnx untuk {engine.label} belum lengkap di {model_path(engine.detection).parent}")
    if wanted == "paddle":
        return "paddle"
    return "onnxruntime" if onnx_available(engine) else "paddle"


def choose_device(backend: str) -> str:
    wanted = settings.ocr_device
    if wanted not in ("cpu", "gpu", *INTEL_DEVICES):
        raise ValueError(f"OCR_DEVICE tidak dikenal: {wanted}")
    if wanted == "gpu" and backend != "onnxruntime":
        raise ValueError("OCR_DEVICE=gpu hanya tersedia lewat ONNX Runtime; berkas inference.onnx mesin ini belum lengkap")
    if wanted in INTEL_DEVICES and backend != "onnxruntime":
        raise ValueError(f"OCR_DEVICE={wanted} membaca berkas inference.onnx; berkas mesin ini belum lengkap")
    return wanted


def _onnx_engine_config(engine: OcrEngine, device: str) -> dict[str, Any]:
    config: dict[str, Any] = {
        "intra_op_num_threads": CPU_THREADS,
        "graph_optimization_level": 99,  # ORT_ENABLE_ALL: Conv+BN+Act, MatMul+Add, GELU/LayerNorm fusion
        "enable_mem_pattern": True,
        "log_severity_level": 3,
    }
    if device == "gpu":
        expose_cuda_libraries()
        det_fp16 = model_path(engine.detection) / FP16_FILENAME
        probe = det_fp16 if (settings.ocr_precision != "fp32" and det_fp16.is_file()) else (model_path(engine.detection) / "inference.onnx")
        require_gpu(probe)
        config.update(gpu_engine_config(settings.ocr_gpu_memory_mb))
    return config


@contextmanager
def _prefer_fp16_onnx(enabled: bool) -> Iterator[None]:
    """Temporarily direct PaddleX's ONNXRuntimeRunner to load `inference_fp16.onnx` where present."""
    if not enabled:
        yield
        return
    from paddlex.inference.models.runners.onnxruntime_runner import ONNXRuntimeRunner

    original = ONNXRuntimeRunner._get_model_path

    def _get_fp16_or_fp32(self: Any) -> Path:
        candidate = Path(self.model_dir) / FP16_FILENAME
        if candidate.is_file():
            return candidate
        return original(self)

    ONNXRuntimeRunner._get_model_path = _get_fp16_or_fp32  # type: ignore[method-assign]
    try:
        yield
    finally:
        ONNXRuntimeRunner._get_model_path = original  # type: ignore[method-assign]


def _local_model_dirs(engine: OcrEngine) -> dict[str, str]:
    """Explicit model folders, so nothing is looked up online. Missing files fail loudly."""
    if not settings.offline_mode:
        return {}
    dirs = {}
    for component, name in zip(COMPONENTS, engine.models):
        path = model_path(name)
        if not (path / "inference.pdiparams").is_file():
            raise FileNotFoundError(f"Model OCR lokal belum tersedia: {path}")
        dirs[f"{component}_model_dir"] = str(path)
    return dirs


def _accelerate_recognition(pipeline: Any, model_dirs: dict[str, str], recognition_model: str) -> bool:
    """Paddle backend only: run recognition and line orientation under oneDNN.

    Recognition is where a dense scanned page spends its time: a 180-line KK page took 75 to 140 s
    without oneDNN and 11 s with it. Any failure leaves the original, slower models in place.
    """
    try:
        inner = getattr(pipeline.paddlex_pipeline, "_pipeline", pipeline.paddlex_pipeline)
        fast = {"paddle_static": {"run_mode": "mkldnn", "cpu_threads": CPU_THREADS, "enable_cinn": False}}
        swaps = []
        for attr, name, key in (
            ("text_rec_model", recognition_model, "text_recognition_model_dir"),
            ("textline_orientation_model", LINE_ORIENTATION_MODEL, "textline_orientation_model_dir"),
        ):
            current = getattr(inner, attr, None)
            if current is None:
                continue
            batch_size = int(getattr(getattr(current, "batch_sampler", None), "batch_size", 1) or 1)
            config = {"model_name": name, "batch_size": batch_size, "engine_config": fast}
            if key in model_dirs:
                config["model_dir"] = model_dirs[key]
            model = inner.create_model(config)
            # Prove the accelerated copy actually runs before it replaces the working one
            list(model.predict([np.full((48, 240, 3), 255, np.uint8)]))
            swaps.append((attr, model))
        for attr, model in swaps:
            setattr(inner, attr, model)
        return bool(swaps)
    except Exception:  # noqa: BLE001 - acceleration is optional; the plain models keep working
        return False


def load_ocr() -> LoadedOcr:
    engine = active_engine()
    backend = choose_backend(engine)
    device = choose_device(backend)
    precision = choose_precision(engine, backend, device)
    return LoadedOcr(_build_pipeline(engine, backend, device, precision), engine, backend, device, precision)


def load_cpu_copy(loaded: LoadedOcr) -> Any:
    """The same engine and backend on the processor, for pages that do not fit on the graphics card."""
    return _build_pipeline(loaded.engine, loaded.backend, "cpu", "fp32")


def _build_pipeline(engine: OcrEngine, backend: str, device: str, precision: str = "fp32") -> Any:
    if device in INTEL_DEVICES:
        return _build_openvino_pipeline(engine, device, precision)
    if engine.kind == "ocria_nano":
        from app.ocria_nano import OcriaNanoPipeline

        return OcriaNanoPipeline(
            ocria_nano_dir(),
            device=device,
            threads=CPU_THREADS,
            gpu_memory_mb=settings.ocr_gpu_memory_mb,
        )

    if backend == "onnxruntime":
        from app.ocr_fast import FastPaddleOnnxPipeline

        det_yml = model_path(engine.detection) / "inference.yml"
        rec_yml = model_path(engine.recognition) / "inference.yml"
        if det_yml.is_file() and rec_yml.is_file():
            if device == "gpu":
                expose_cuda_libraries()
                det_fp16 = model_path(engine.detection) / FP16_FILENAME
                probe = det_fp16 if (precision == "fp16" and det_fp16.is_file()) else (model_path(engine.detection) / "inference.onnx")
                require_gpu(probe)
            return FastPaddleOnnxPipeline(
                engine,
                device=device,
                precision=precision,
                threads=CPU_THREADS,
                gpu_memory_mb=settings.ocr_gpu_memory_mb,
                enable_cascade=(settings.ocr_cascade_rec != "off"),
            )

    os.environ["PADDLE_PDX_CACHE_HOME"] = str(settings.paddle_cache_dir.resolve())
    os.environ["PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK"] = "True"
    from paddleocr import PaddleOCR

    model_dirs = _local_model_dirs(engine)
    common: dict[str, Any] = {
        "text_detection_model_name": engine.detection,
        "text_recognition_model_name": engine.recognition,
        "textline_orientation_batch_size": 8,
        "use_doc_orientation_classify": False,
        "use_doc_unwarping": False,
        "use_textline_orientation": True,
        "device": "cpu",
        **model_dirs,
    }
    if backend == "onnxruntime":
        with _prefer_fp16_onnx(precision == "fp16"):
            return PaddleOCR(engine="onnxruntime", engine_config=_onnx_engine_config(engine, device), **common)
    pipeline = PaddleOCR(cpu_threads=4, enable_mkldnn=False, **common)
    _accelerate_recognition(pipeline, model_dirs, engine.recognition)
    return pipeline


def _build_openvino_pipeline(engine: OcrEngine, device: str, precision: str) -> Any:
    """Experiment: OCRia-nano-1, or the native PP-OCR fast pipeline (needs inference.yml), on OpenVINO sessions."""
    from app.ocr_fast import FastPaddleOnnxPipeline

    if engine.kind == "ocria_nano":
        from app.ocria_nano import OcriaNanoPipeline

        return OcriaNanoPipeline(ocria_nano_dir(), device=device, threads=CPU_THREADS)
    if engine.kind != "paddle":
        raise ValueError(f"OCR_DEVICE={device} belum didukung untuk {engine.label}")
    for name in (engine.detection, engine.recognition):
        if not (model_path(name) / "inference.yml").is_file():
            raise FileNotFoundError(f"OCR_DEVICE={device} membutuhkan {model_path(name) / 'inference.yml'}")
    return FastPaddleOnnxPipeline(
        engine,
        device=device,
        precision=precision,
        threads=CPU_THREADS,
        gpu_memory_mb=settings.ocr_gpu_memory_mb,
        enable_cascade=False,  # the cascade is tuned for the CUDA FP16 path
    )
