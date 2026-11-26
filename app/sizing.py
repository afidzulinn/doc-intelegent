"""A8 capacity sizing formulas, KV-cache & VRAM screening, and multi-GPU profile specifications.

Anti-goal enforced: never multiply RTX 3050 throughput by VRAM, memory bandwidth, or FLOPS ratios
to estimate L40/H100 goodput. Unmeasured hardware profiles carry status_label='BELUM DIUJI'.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
import math
from typing import Any

GPU_PROFILES: dict[str, dict[str, Any]] = {
    "RTX 3050 Laptop 4 GB": {
        "variant": "Laptop WDDM (Ampere GA107)",
        "vram_gib": 4.0,
        "vram_mib": 4096,
        "usable_vram_gib": 3.5,
        "mem_type": "GDDR6",
        "fp8_native": False,
        "recommended_runtime": "llama.cpp (GGUF Q4_K_M, 1 slot)",
        "tier": "Baseline pengembangan & demo lokal",
        "measured_locally": True,
        "reference_url": "nvidia-smi local host (driver 621.24)",
    },
    "NVIDIA L4 24 GB": {
        "variant": "PCIe Gen4 Low-Profile 72W (Ada)",
        "vram_gib": 24.0,
        "vram_mib": 24576,
        "usable_vram_gib": 21.5,
        "mem_type": "GDDR6 ECC",
        "fp8_native": True,
        "recommended_runtime": "vLLM (AWQ / FP8, continuous batching)",
        "tier": "Opsi relevan server hemat daya divisi",
        "measured_locally": False,
        "reference_url": "https://www.nvidia.com/en-us/data-center/l4/",
    },
    "NVIDIA L40 48 GB": {
        "variant": "PCIe Gen4 Passive 300W (Ada)",
        "vram_gib": 48.0,
        "vram_mib": 49152,
        "usable_vram_gib": 44.0,
        "mem_type": "GDDR6 ECC",
        "fp8_native": True,
        "recommended_runtime": "vLLM (BF16 / FP8, PagedAttention + prefix caching)",
        "tier": "Kandidat utama pilot single-GPU on-premise",
        "measured_locally": False,
        "reference_url": "https://www.nvidia.com/en-gb/data-center/l40/",
    },
    "NVIDIA L40S 48 GB": {
        "variant": "PCIe Gen4 350W (Ada Tensor Core ditingkatkan)",
        "vram_gib": 48.0,
        "vram_mib": 49152,
        "usable_vram_gib": 44.0,
        "mem_type": "GDDR6 ECC",
        "fp8_native": True,
        "recommended_runtime": "vLLM / TensorRT-LLM (FP8 / BF16)",
        "tier": "Opsi relevan infrastruktur DC sekelas L40 untuk beban LLM padat",
        "measured_locally": False,
        "reference_url": "https://www.nvidia.com/en-us/data-center/l40s/",
    },
    "NVIDIA H100 SXM 80 GB": {
        "variant": "SXM5 80 GB HBM3 700W (Hopper)",
        "vram_gib": 80.0,
        "vram_mib": 81920,
        "usable_vram_gib": 74.0,
        "mem_type": "HBM3 ECC",
        "fp8_native": True,
        "recommended_runtime": "vLLM / TensorRT-LLM (FP8 Transformer Engine)",
        "tier": "Kandidat beban tinggi terpusat multi-divisi",
        "measured_locally": False,
        "reference_url": "https://www.nvidia.com/en-us/data-center/h100/",
    },
    "NVIDIA H100 PCIe 80 GB": {
        "variant": "PCIe Gen5 80 GB HBM2e 350W (Profil terpisah)",
        "vram_gib": 80.0,
        "vram_mib": 81920,
        "usable_vram_gib": 74.0,
        "mem_type": "HBM2e ECC",
        "fp8_native": True,
        "recommended_runtime": "vLLM / TensorRT-LLM (FP8)",
        "tier": "Profil tersendiri H100 untuk rak PCIe standar tanpa baseboard SXM",
        "measured_locally": False,
        "reference_url": "https://www.nvidia.com/en-us/data-center/h100/",
    },
    "NVIDIA H100 NVL 94 GB": {
        "variant": "PCIe NVL 94 GB HBM3 per GPU 400W (Profil terpisah)",
        "vram_gib": 94.0,
        "vram_mib": 96256,
        "usable_vram_gib": 87.0,
        "mem_type": "HBM3 ECC",
        "fp8_native": True,
        "recommended_runtime": "vLLM / TensorRT-LLM (FP8 konteks panjang)",
        "tier": "Profil tersendiri H100 NVL untuk batch & jendela konteks besar",
        "measured_locally": False,
        "reference_url": "https://www.nvidia.com/en-us/data-center/h100/",
    },
}

MODEL_ARCH_SPECS: dict[str, dict[str, Any]] = {
    "Qwen3-1.7B": {"params_b": 1.7, "n_layers": 28, "n_kv_heads": 8, "d_head": 128},
    "Qwen3-4B": {"params_b": 4.0, "n_layers": 36, "n_kv_heads": 8, "d_head": 128},
    "Qwen3-14B": {"params_b": 14.8, "n_layers": 40, "n_kv_heads": 8, "d_head": 128},
}


@dataclass(frozen=True)
class SizingInput:
    dokumen_per_hari: float = 600.0
    rata_rata_halaman_per_dokumen: float = 4.0
    proporsi_scan: float = 0.35
    jendela_ingest_jam: float = 8.0
    faktor_waktu_efektif: float = 0.85
    headroom: float = 0.25
    request_di_menit_sibuk: float = 24.0
    target_p95_ms: float = 3000.0


PRESET_SCENARIOS: dict[str, dict[str, Any]] = {
    "rendah": {
        "label": "Beban Rendah (Pilot 1 Divisi Trade Finance)",
        "input": asdict(
            SizingInput(
                dokumen_per_hari=120,
                rata_rata_halaman_per_dokumen=3.0,
                proporsi_scan=0.25,
                jendela_ingest_jam=8.0,
                faktor_waktu_efektif=0.85,
                headroom=0.25,
                request_di_menit_sibuk=6.0,
                target_p95_ms=3000.0,
            )
        ),
    },
    "menengah": {
        "label": "Beban Menengah (Pembiayaan + Kepatuhan + KYC)",
        "input": asdict(
            SizingInput(
                dokumen_per_hari=600,
                rata_rata_halaman_per_dokumen=4.0,
                proporsi_scan=0.35,
                jendela_ingest_jam=8.0,
                faktor_waktu_efektif=0.85,
                headroom=0.25,
                request_di_menit_sibuk=24.0,
                target_p95_ms=3000.0,
            )
        ),
    },
    "tinggi": {
        "label": "Beban Tinggi (Skala Penuh LPEI Lintas Kantor)",
        "input": asdict(
            SizingInput(
                dokumen_per_hari=2500,
                rata_rata_halaman_per_dokumen=5.0,
                proporsi_scan=0.50,
                jendela_ingest_jam=10.0,
                faktor_waktu_efektif=0.85,
                headroom=0.30,
                request_di_menit_sibuk=90.0,
                target_p95_ms=2500.0,
            )
        ),
    },
}


def compute_kv_cache_gib(
    *,
    n_layers: int,
    n_kv_heads: int,
    d_head: int,
    ctx_len: int,
    batch_size: int,
    bytes_per_elem: int = 2,
) -> float:
    total_bytes = 2 * n_layers * n_kv_heads * d_head * ctx_len * batch_size * bytes_per_elem
    return round(total_bytes / (1024**3), 3)


def screen_vram_footprint(
    *,
    hardware: str,
    model_family: str,
    precision: str,
    ctx_len: int,
    concurrency: int,
    share_gpu_ocr_gib: float = 0.0,
) -> dict[str, Any]:
    gpu = GPU_PROFILES[hardware]
    arch = MODEL_ARCH_SPECS[model_family]
    bytes_per_param = {"Q4_K_M": 0.62, "AWQ_INT4": 0.60, "FP8": 1.05, "BF16": 2.0}[precision]
    kv_bytes = 1 if precision == "FP8" and gpu["fp8_native"] else 2

    weights_gib = round(arch["params_b"] * bytes_per_param, 2)
    kv_gib = compute_kv_cache_gib(
        n_layers=arch["n_layers"],
        n_kv_heads=arch["n_kv_heads"],
        d_head=arch["d_head"],
        ctx_len=ctx_len,
        batch_size=concurrency,
        bytes_per_elem=kv_bytes,
    )
    runtime_gib = 0.45 if gpu["vram_gib"] <= 4.0 else 1.50
    total_est_gib = round(weights_gib + kv_gib + runtime_gib + share_gpu_ocr_gib, 2)
    fits = total_est_gib <= gpu["usable_vram_gib"]
    return {
        "weights_gib": weights_gib,
        "kv_cache_gib": kv_gib,
        "runtime_buffer_gib": runtime_gib,
        "shared_ocr_gpu_gib": round(share_gpu_ocr_gib, 2),
        "estimated_total_vram_gib": total_est_gib,
        "usable_vram_gib": gpu["usable_vram_gib"],
        "fits_memory_budget": fits,
    }


def calculate_workload_targets(inp: SizingInput) -> dict[str, float]:
    if inp.jendela_ingest_jam <= 0 or inp.faktor_waktu_efektif <= 0:
        raise ValueError("jendela_ingest_jam dan faktor_waktu_efektif harus lebih besar dari 0")
    if not 0.0 <= inp.proporsi_scan <= 1.0:
        raise ValueError("proporsi_scan harus berada di rentang 0 sampai 1")
    if inp.headroom < 0.0:
        raise ValueError("headroom tidak boleh negatif")

    total_halaman_per_hari = inp.dokumen_per_hari * inp.rata_rata_halaman_per_dokumen
    halaman_scan_per_hari = total_halaman_per_hari * inp.proporsi_scan
    jam_efektif = inp.jendela_ingest_jam * inp.faktor_waktu_efektif
    target_total_halaman_per_jam = total_halaman_per_hari / jam_efektif
    target_scan_per_jam = halaman_scan_per_hari / jam_efektif
    target_chat_rps = inp.request_di_menit_sibuk / 60.0
    target_chat_rps_with_headroom = target_chat_rps * (1.0 + inp.headroom)
    target_dokumen_per_jam = inp.dokumen_per_hari / jam_efektif

    return {
        "total_halaman_per_hari": round(total_halaman_per_hari, 2),
        "halaman_scan_per_hari": round(halaman_scan_per_hari, 2),
        "jam_efektif": round(jam_efektif, 3),
        "target_dokumen_per_jam": round(target_dokumen_per_jam, 2),
        "target_total_halaman_per_jam": round(target_total_halaman_per_jam, 2),
        "target_scan_per_jam": round(target_scan_per_jam, 2),
        "target_chat_rps": round(target_chat_rps, 4),
        "target_chat_rps_with_headroom": round(target_chat_rps_with_headroom, 4),
    }


def evaluate_profile_for_targets(
    *,
    profile_row: dict[str, Any],
    targets: dict[str, float],
    target_p95_ms: float,
) -> dict[str, Any]:
    status_label = profile_row.get("status_label", "BELUM DIUJI")
    p95_ms = profile_row.get("chat_p95_ms")
    goodput_rps = profile_row.get("goodput_rps")
    scan_pph = profile_row.get("scan_pages_per_hour")
    req_rps = targets["target_chat_rps_with_headroom"]
    req_scan = targets["target_scan_per_jam"]

    if status_label == "TERUKUR" and goodput_rps is not None:
        p95_ok = (p95_ms is not None) and (float(p95_ms) <= target_p95_ms)
        if not p95_ok or float(goodput_rps) <= 0.0:
            return {
                "hardware": profile_row["hardware"],
                "configuration_id": profile_row.get("configuration_id"),
                "status_label": status_label,
                "chat_feasible": False,
                "chat_replicas_needed": None,
                "ocr_cpu_workers_needed": math.ceil(req_scan / float(scan_pph)) if scan_pph and float(scan_pph) > 0 else None,
                "pilot_minimum_goodput_rps": round(req_rps, 4),
                "pilot_minimum_scan_pages_per_hour": round(req_scan, 2),
                "note": (
                    f"Tidak memenuhi target p95 ({p95_ms} ms > {target_p95_ms} ms) atau goodput 0 RPS pada profil ini; "
                    "gunakan profil GPU server dan validasi dengan pilot."
                ),
            }
        replicas = max(1, math.ceil(req_rps / float(goodput_rps)))
        ocr_workers = max(1, math.ceil(req_scan / float(scan_pph))) if scan_pph and float(scan_pph) > 0 else None
        return {
            "hardware": profile_row["hardware"],
            "configuration_id": profile_row.get("configuration_id"),
            "status_label": status_label,
            "chat_feasible": True,
            "chat_replicas_needed": replicas,
            "ocr_cpu_workers_needed": ocr_workers,
            "pilot_minimum_goodput_rps": None,
            "pilot_minimum_scan_pages_per_hour": None,
            "note": (
                "Replika dihitung dari goodput terukur dibagi target chat RPS dengan headroom; "
                "tetap wajib load-test ulang karena CPU OCR, PostgreSQL, dan storage dipakai bersama."
            ),
        }

    return {
        "hardware": profile_row["hardware"],
        "configuration_id": profile_row.get("configuration_id"),
        "status_label": status_label,
        "chat_feasible": None,
        "chat_replicas_needed": None,
        "ocr_cpu_workers_needed": None,
        "pilot_minimum_goodput_rps": round(req_rps, 4),
        "pilot_minimum_scan_pages_per_hour": round(req_scan, 2),
        "note": (
            f"Perangkat belum diuji langsung. Saat pilot pada {profile_row['hardware']}, buktikan goodput minimal "
            f"{req_rps:.3f} RPS (p95 <= {target_p95_ms:.0f} ms) dan kapasitas scan minimal {req_scan:.1f} halaman/jam."
        ),
    }
