"""Lightweight CUDA driver check in the CPU image, with no files or network mounted."""
from __future__ import annotations

import os
import platform

from app.ocr_gpu import linux_cuda_available


def cuda_available() -> bool:
    # The pinned PyPI CUDA wheel targets Linux x86-64. Do not build it on ARM.
    if platform.machine() != "x86_64" or os.getenv("OCR_BACKEND") != "onnxruntime":
        return False
    return linux_cuda_available()


if __name__ == "__main__":
    raise SystemExit(0 if cuda_available() else 1)
