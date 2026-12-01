"""Local model registry, artifact SHA-256 verification, and hardware profile detection.

Tracks every local model artifact used for OCR, layout analysis, and vision fallback:
license, commercial eligibility for Indonesia Eximbank, runtime, precision, disk footprint,
and live hardware memory budgeting (RAM + GPU VRAM via nvidia-smi).
"""

from __future__ import annotations

import hashlib
import os
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import psutil

from app.config import REPO_ROOT
from app.ocr_gpu import gpu_runtime_available


@dataclass(frozen=True)
class ModelSpec:
    model_id: str
    name: str
    role: str
    license_id: str
    commercial_production_ok: bool
    license_note: str
    runtime: str
    precision: str
    relative_files: tuple[str, ...]
    source_url: str


MODEL_REGISTRY: tuple[ModelSpec, ...] = (
    ModelSpec(
        model_id="ppocrv5_mobile",
        name="PP-OCRv5 mobile",
        role="OCR utama (deteksi + pengenalan Latin + arah baris)",
        license_id="Apache-2.0",
        commercial_production_ok=True,
        license_note="Boleh dipakai komersial tanpa batas pendapatan.",
        runtime="ONNX Runtime (CPU/CUDA) / Paddle",
        precision="FP32",
        relative_files=(
            "models/paddleocr/official_models/PP-OCRv5_mobile_det/inference.onnx",
            "models/paddleocr/official_models/latin_PP-OCRv5_mobile_rec/inference.onnx",
            "models/paddleocr/official_models/PP-LCNet_x1_0_textline_ori/inference.onnx",
        ),
        source_url="https://github.com/PaddlePaddle/PaddleOCR",
    ),
    ModelSpec(
        model_id="ppocrv6_small",
        name="PP-OCRv6 small",
        role="OCR generasi baru ringan (50 bahasa)",
        license_id="Apache-2.0",
        commercial_production_ok=True,
        license_note="Boleh dipakai komersial tanpa batas pendapatan.",
        runtime="ONNX Runtime (CPU/CUDA) / Paddle",
        precision="FP32",
        relative_files=(
            "models/paddleocr/official_models/PP-OCRv6_small_det/inference.onnx",
            "models/paddleocr/official_models/PP-OCRv6_small_rec/inference.onnx",
        ),
        source_url="https://www.paddleocr.ai/v3.7.0/version3.x/algorithm/PP-OCRv6/PP-OCRv6.html",
    ),
    ModelSpec(
        model_id="ppocrv6_medium",
        name="PP-OCRv6 medium",
        role="OCR generasi baru paling teliti (34,5M parameter)",
        license_id="Apache-2.0",
        commercial_production_ok=True,
        license_note="Boleh dipakai komersial tanpa batas pendapatan.",
        runtime="ONNX Runtime (CPU/CUDA) / Paddle",
        precision="FP32",
        relative_files=(
            "models/paddleocr/official_models/PP-OCRv6_medium_det/inference.onnx",
            "models/paddleocr/official_models/PP-OCRv6_medium_rec/inference.onnx",
        ),
        source_url="https://www.paddleocr.ai/v3.7.0/version3.x/algorithm/PP-OCRv6/PP-OCRv6.html",
    ),
    ModelSpec(
        model_id="ocria_nano",
        name="OCRia-nano-1",
        role="Pembanding OCR + LayoutNet super-ringan (8,1M parameter, CPU-first)",
        license_id="ocria-nano-1-license (Open RAIL-M modified)",
        commercial_production_ok=False,
        license_note="Gratis untuk riset/benchmark/R&D internal; produksi komersial organisasi > USD 2 juta pendapatan/pendanaan butuh lisensi komersial LlamaIndex.",
        runtime="ONNX Runtime (CPU/CUDA)",
        precision="FP32 + INT8 (rec_latin)",
        relative_files=(
            "models/ocria-nano-1/det.onnx",
            "models/ocria-nano-1/router.onnx",
            "models/ocria-nano-1/rec_latin.onnx",
            "models/ocria-nano-1/tablenet.onnx",
        ),
        source_url="https://huggingface.co/llamaindex/OCRia-nano-1",
    ),
    ModelSpec(
        model_id="paddleocr_vl_1_5",
        name="PaddleOCR-VL-1.5",
        role="VLM pembaca halaman kompleks (0,9B parameter)",
        license_id="Apache-2.0",
        commercial_production_ok=True,
        license_note="Boleh dipakai komersial tanpa batas pendapatan.",
        runtime="llama.cpp (CUDA)",
        precision="GGUF",
        relative_files=(
            "models/vlm/PaddleOCR-VL-1.5.gguf",
            "models/vlm/PaddleOCR-VL-1.5-mmproj.gguf",
        ),
        source_url="https://huggingface.co/PaddlePaddle/PaddleOCR-VL-1.5-GGUF",
    ),
    ModelSpec(
        model_id="paddleocr_vl_1_6",
        name="PaddleOCR-VL-1.6",
        role="VLM pembaca halaman kompleks terbaru (0,9B parameter)",
        license_id="Apache-2.0",
        commercial_production_ok=True,
        license_note="Boleh dipakai komersial tanpa batas pendapatan.",
        runtime="llama.cpp (CUDA)",
        precision="GGUF",
        relative_files=(
            "models/vlm/PaddleOCR-VL-1.6/PaddleOCR-VL-1.6-GGUF.gguf",
            "models/vlm/PaddleOCR-VL-1.6/PaddleOCR-VL-1.6-GGUF-mmproj.gguf",
        ),
        source_url="https://huggingface.co/PaddlePaddle/PaddleOCR-VL-1.6-GGUF",
    ),
)


@dataclass(frozen=True)
class HardwareProfile:
    cpu_threads: int
    ram_total_gb: float
    ram_available_gb: float
    gpu_name: str | None
    vram_total_mb: int
    vram_free_mb: int
    onnx_cuda_available: bool
    recommended_ocr_device: str
    max_concurrent_vlm_models: int

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def compute_file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while chunk := fh.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def inspect_installed_models(repo_root: Path = REPO_ROOT, *, include_sha256: bool = False) -> list[dict[str, Any]]:
    """Audit disk presence, byte sizes, and optional SHA-256 digests of registered models."""
    rows: list[dict[str, Any]] = []
    for spec in MODEL_REGISTRY:
        files_info: list[dict[str, Any]] = []
        total_bytes = 0
        all_present = True
        for rel in spec.relative_files:
            full = repo_root / rel
            exists = full.is_file()
            if not exists:
                all_present = False
                files_info.append({"path": rel, "present": False, "bytes": 0})
                continue
            size = full.stat().st_size
            total_bytes += size
            entry: dict[str, Any] = {"path": rel, "present": True, "bytes": size}
            if include_sha256:
                entry["sha256"] = compute_file_sha256(full)
            files_info.append(entry)
        rows.append(
            {
                "model_id": spec.model_id,
                "name": spec.name,
                "role": spec.role,
                "license_id": spec.license_id,
                "commercial_production_ok": spec.commercial_production_ok,
                "license_note": spec.license_note,
                "runtime": spec.runtime,
                "precision": spec.precision,
                "installed": all_present,
                "total_mb": round(total_bytes / (1024 * 1024), 2),
                "files": files_info,
                "source_url": spec.source_url,
            }
        )
    return rows


def detect_hardware_profile() -> HardwareProfile:
    """Detect local CPU, RAM, and NVIDIA GPU VRAM without assuming fixed hardware."""
    vm = psutil.virtual_memory()
    threads = os.cpu_count() or 4
    gpu_name: str | None = None
    vram_total_mb = 0
    vram_free_mb = 0

    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,memory.total,memory.free", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if out.returncode == 0 and out.stdout.strip():
            first_line = out.stdout.strip().splitlines()[0]
            parts = [p.strip() for p in first_line.split(",")]
            if len(parts) >= 3:
                gpu_name = parts[0]
                vram_total_mb = int(float(parts[1]))
                vram_free_mb = int(float(parts[2]))
    except (FileNotFoundError, subprocess.SubprocessError, ValueError):
        pass

    cuda_ok = gpu_runtime_available()
    recommended_device = "gpu" if (cuda_ok and vram_total_mb >= 3072) else "cpu"
    # On 4 GB cards at most 1 quantized VLM fits; larger cards (>= 12 GB) can hold 2
    if vram_total_mb >= 12288:
        max_vlm = 2
    elif vram_total_mb >= 3500:
        max_vlm = 1
    else:
        max_vlm = 0

    return HardwareProfile(
        cpu_threads=threads,
        ram_total_gb=round(vm.total / (1024**3), 1),
        ram_available_gb=round(vm.available / (1024**3), 1),
        gpu_name=gpu_name,
        vram_total_mb=vram_total_mb,
        vram_free_mb=vram_free_mb,
        onnx_cuda_available=cuda_ok,
        recommended_ocr_device=recommended_device,
        max_concurrent_vlm_models=max_vlm,
    )
