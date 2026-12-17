"""Running the OCR on the graphics card through ONNX Runtime's CUDA provider.

Needs the `onnxruntime-gpu` package in place of `onnxruntime`, plus the CUDA 12 and cuDNN 9
libraries (the `nvidia-*-cu12` packages are enough, no system-wide CUDA install). Nothing here is
imported unless OCR_DEVICE=gpu.

ONNX Runtime does not fail when the card cannot be used: it quietly reads on the processor instead.
`require_gpu` exists so that a machine set to use the card either does, or says why not.
"""

from __future__ import annotations

import ctypes
import importlib.util
import os
from pathlib import Path
import sys
from typing import Any

CUDA_PROVIDER = "CUDAExecutionProvider"
CPU_PROVIDER = "CPUExecutionProvider"
# What ONNX Runtime and CUDA say when the card has no room left for a page
GPU_MEMORY_ERROR_MARKERS = ("Available memory of", "out of memory", "CUDNN_STATUS_ALLOC_FAILED", "CUBLAS_STATUS_ALLOC_FAILED", "cudaErrorMemoryAllocation")


class CudaDriverUnavailable(RuntimeError):
    """No usable NVIDIA driver is visible in this Linux process."""


def linux_cuda_available() -> bool:
    """Provider registration alone does not guarantee an accessible driver."""
    try:
        cuda = ctypes.CDLL("libcuda.so.1")
        count = ctypes.c_int()
        return cuda.cuInit(0) == 0 and cuda.cuDeviceGetCount(ctypes.byref(count)) == 0 and count.value > 0
    except (OSError, AttributeError):
        return False


def _check_driver() -> None:
    # Some CUDA builds crash in native session creation without an assigned device.
    if sys.platform == "linux" and not linux_cuda_available():
        raise CudaDriverUnavailable("Driver CUDA atau perangkat NVIDIA tidak tersedia untuk proses OCR.")


def expose_cuda_libraries() -> None:
    """Let Windows find the CUDA libraries that came as Python packages."""
    spec = importlib.util.find_spec("nvidia")
    for root in (spec.submodule_search_locations or []) if spec else []:
        for folder in Path(root).glob("*/bin"):
            if hasattr(os, "add_dll_directory"):
                os.add_dll_directory(str(folder))
            if str(folder) not in os.environ.get("PATH", ""):
                os.environ["PATH"] = str(folder) + os.pathsep + os.environ.get("PATH", "")


def gpu_runtime_available() -> bool:
    """True when the installed ONNX Runtime can use CUDA. Cheap: does not load a model or touch the card."""
    try:
        import onnxruntime
    except ImportError:
        return False
    expose_cuda_libraries()
    return CUDA_PROVIDER in onnxruntime.get_available_providers()


def gpu_engine_config(memory_mb: int) -> dict[str, Any]:
    """Provider settings for PaddleX's onnxruntime engine.

    `memory_mb` caps each of the three OCR models. Splitting the budget evenly failed on real scans:
    detection on a full 200 DPI page needs far more than recognition of one text line, and only
    one of them runs at a time.
    """
    card = {
        "device_id": 0,
        "gpu_mem_limit": memory_mb * 2**20,
        "arena_extend_strategy": "kSameAsRequested",  # take what a page needs, not the next power of two
        "cudnn_conv_algo_search": "HEURISTIC",  # pages differ in size; an exhaustive search per size costs seconds
        "cudnn_conv_use_max_workspace": "1",  # unlock cuDNN FP16 Tensor Core HMMA kernels
        "do_copy_in_default_stream": "1",
    }
    return {"providers": [CUDA_PROVIDER, CPU_PROVIDER], "provider_options": [card, {}]}


def is_gpu_memory_error(error: BaseException) -> bool:
    """True when a failure means the card ran out of memory for this input, not that the model is broken."""
    message = str(error)
    return any(marker in message for marker in GPU_MEMORY_ERROR_MARKERS)


def cuda_session(model_file: Path, options: Any, memory_mb: int) -> Any:
    """Validate each actual session, including the recognizer and orientation model."""
    import onnxruntime

    _check_driver()
    expose_cuda_libraries()
    session = onnxruntime.InferenceSession(str(model_file), sess_options=options, **gpu_engine_config(memory_mb))
    if session.get_providers()[:1] != [CUDA_PROVIDER]:
        raise RuntimeError("Sesi model OCR tidak dapat menggunakan CUDA.")
    # ORT can otherwise retry a provider failure silently and report GPU as active.
    # app.ocr handles page-level out-of-memory retries explicitly on CPU.
    session.disable_fallback()
    return session


def require_gpu(model_file: Path) -> None:
    """Load one model on the card and check it really landed there."""
    import onnxruntime

    if CUDA_PROVIDER not in onnxruntime.get_available_providers():
        raise RuntimeError("OCR_DEVICE=gpu membutuhkan paket onnxruntime-gpu; yang terpasang hanya bisa memakai prosesor")
    _check_driver()
    options = onnxruntime.SessionOptions()
    options.log_severity_level = 3
    session = onnxruntime.InferenceSession(str(model_file), sess_options=options, providers=[CUDA_PROVIDER, CPU_PROVIDER])
    if session.get_providers()[0] != CUDA_PROVIDER:
        raise RuntimeError("OCR_DEVICE=gpu: kartu grafis tidak bisa dipakai (pustaka CUDA 12 atau cuDNN 9 tidak ditemukan)")
