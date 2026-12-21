"""Level 10: hardware profile, latency, throughput and scaling. Only measured hardware is reported.

GPU timing note: ONNX Runtime and llama.cpp calls used here return after the device finished, so
wall-clock timing around a call needs no extra synchronisation. A future PyTorch path must call
torch.cuda.synchronize() before reading the clock.
"""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys

import psutil

from scripts.evaluation.records import Metric, not_evaluated, value

LEVEL = "L10 operational and hardware performance"
TARGET_DEVICES = ("CPU only", "NVIDIA RTX 3050 4 GB", "NVIDIA L40", "NVIDIA H100")


def _cpu_model() -> str:
    if sys.platform == "win32":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
                return winreg.QueryValueEx(key, "ProcessorNameString")[0].strip()
        except OSError:
            pass
    try:
        with open("/proc/cpuinfo", encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("model name"):
                    return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or "unknown"


def _gpus() -> list[dict]:
    exe = shutil.which("nvidia-smi")
    if not exe:
        return []
    try:
        out = subprocess.run([exe, "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=10, check=False).stdout
        head = subprocess.run([exe], capture_output=True, text=True, timeout=10, check=False).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    cuda = next((part.split(":")[1].strip().split()[0] for part in head.split("|") if "CUDA Version" in part), None)
    gpus = []
    for line in out.strip().splitlines():
        name, memory, driver = (x.strip() for x in line.split(","))
        gpus.append({"model": name, "memory_mb": int(memory), "driver": driver, "cuda": cuda})
    return gpus


def hardware_profile(worker_count: int = 1) -> dict:
    from app.config import settings
    gpus = _gpus()
    return {
        "cpu_model": _cpu_model(), "cpu_cores_physical": psutil.cpu_count(logical=False),
        "cpu_cores_logical": psutil.cpu_count(logical=True), "ram_gb": round(psutil.virtual_memory().total / 1024**3, 2),
        "os": f"{platform.system()} {platform.release()}", "python": platform.python_version(),
        "gpus": gpus, "gpu_note": None if gpus else "no NVIDIA GPU detected (nvidia-smi not found or no device)",
        "ocr_engine": settings.ocr_engine, "ocr_backend": settings.ocr_backend, "ocr_device_requested": settings.ocr_device,
        "ocr_precision": getattr(settings, "ocr_precision", None), "batch_size": 1, "worker_count": worker_count,
        "process_affinity": len(psutil.Process().cpu_affinity()) if hasattr(psutil.Process(), "cpu_affinity") else os.cpu_count(),
    }


def device_label(profile: dict) -> str:
    return profile["gpus"][0]["model"] if profile["gpus"] else "CPU only"


def percentile(values: list[float], q: float) -> float | None:
    """Nearest-rank percentile."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, -(-round(q * 100) * len(ordered) // 100))
    return ordered[min(rank, len(ordered)) - 1]


def latency_metrics(preds: list[dict], members: dict[str, int], pages: dict[str, int], wall: float | None,
                    label: str, peak_rss: int | None = None, cpu: list[float] | None = None) -> list[Metric]:
    """preds: predictions in run order. The first document is the cold start when label says so."""
    n = len(preds)
    totals = [sum((p.get("timings") or {}).values()) for p in preds]
    out = []
    stages = sorted({k for p in preds for k in (p.get("timings") or {})})
    for stage in stages:
        values = [p["timings"][stage] for p in preds if stage in (p.get("timings") or {})]
        out.append(value(f"latency_{stage}_mean_s[{label}]", LEVEL, f"mean seconds in stage {stage}",
                         sum(values) / len(values) if values else None, len(values)))
    for q in (0.5, 0.9, 0.95, 0.99):
        out.append(value(f"latency_p{int(q * 100)}_s[{label}]", LEVEL, f"nearest-rank P{int(q * 100)} of end-to-end "
                         f"seconds per document (n={n}; tail percentiles of a small n are not reliable)",
                         percentile(totals, q), n))
    out.append(value(f"failed_documents[{label}]", LEVEL, "documents whose prediction failed (kept in every rate)",
                     sum(1 for p in preds if p.get("failed")), n))
    if wall:
        out += [
            value(f"pages_per_second[{label}]", LEVEL, "pages / wall seconds", sum(pages.values()) / wall, n),
            value(f"documents_per_minute[{label}]", LEVEL, "documents / wall minutes", 60 * n / wall, n),
            value(f"members_per_second[{label}]", LEVEL, "ground-truth members / wall seconds", sum(members.values()) / wall, n),
        ]
    if peak_rss is not None:
        out.append(value(f"peak_ram_mb[{label}]", LEVEL, "peak resident memory of the process", peak_rss / 1024**2, n))
    if cpu:
        out.append(value(f"average_cpu_percent[{label}]", LEVEL, "mean process CPU percent (100 = one core)",
                         sum(cpu) / len(cpu), n))
    for name in ("peak_vram_mb", "average_gpu_percent", "gpu_memory_allocated_mb"):
        out.append(not_evaluated(f"{name}[{label}]", LEVEL, name.replace("_", " "), "no GPU in this run"))
    out.append(not_evaluated(f"queue_wait_s[{label}]", LEVEL, "time from upload to job start",
                             "in-process run has no queue; measure through the API stack"))
    out.append(not_evaluated(f"cost_per_document[{label}]", LEVEL, "cost per document", "no cost inputs configured"))
    return out


def scaling_rows(sequential_wall: float | None, runs: dict[int, dict]) -> list[dict]:
    """runs: workers -> {wall, documents, failed, p95, peak_rss_mb}. Speedup = sequential / parallel wall time."""
    rows = []
    for workers, r in sorted(runs.items()):
        speedup = sequential_wall / r["wall"] if sequential_wall and r["wall"] else None
        rows.append({**r, "workers": workers, "speedup": speedup,
                     "parallel_efficiency": speedup / workers if speedup else None,
                     "documents_per_minute": 60 * r["documents"] / r["wall"] if r["wall"] else None})
    return rows
