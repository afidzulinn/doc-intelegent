"""Sample processor, memory and graphics-card use of one process while it works."""

from __future__ import annotations

import statistics
import subprocess
import threading
import time
from dataclasses import dataclass, field
from typing import Any

import psutil

INTERVAL_SECONDS = 0.5
LOGICAL_CPUS = psutil.cpu_count() or 1


def gpu_snapshot() -> tuple[float, float] | None:
    """(memory used in MiB, utilisation in percent) for the first graphics card, or None without one."""
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.used,utilization.gpu", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=5, check=True,
        ).stdout.strip().splitlines()[0]
        used, util = (float(part) for part in out.split(","))
        return used, util
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None


def gpu_memory_used() -> float | None:
    snap = gpu_snapshot()
    return snap[0] if snap else None


@dataclass
class Sampler:
    """`with Sampler(pid) as s: work()` then `s.summary()`.

    Processor use is reported in cores (1.0 = one logical core fully busy). Graphics memory is the
    card's total minus `gpu_baseline_mb`, because Windows does not report it per process.
    """

    pid: int
    include_children: bool = True
    gpu_baseline_mb: float | None = None
    _cpu: list[float] = field(default_factory=list, init=False)
    _ram: list[float] = field(default_factory=list, init=False)
    _gpu_mem: list[float] = field(default_factory=list, init=False)
    _gpu_util: list[float] = field(default_factory=list, init=False)
    _stop: threading.Event = field(default_factory=threading.Event, init=False)
    _thread: threading.Thread | None = field(default=None, init=False)

    def _processes(self) -> list[psutil.Process]:
        try:
            root = psutil.Process(self.pid)
            return [root, *root.children(recursive=True)] if self.include_children else [root]
        except psutil.Error:
            return []

    def _run(self) -> None:
        known: dict[int, psutil.Process] = {}
        while not self._stop.is_set():
            cpu = ram = 0.0
            for proc in self._processes():
                tracked = known.setdefault(proc.pid, proc)
                try:
                    cpu += tracked.cpu_percent(interval=None)  # the first call for a process primes it and returns 0
                    ram += tracked.memory_info().rss
                except psutil.Error:
                    continue
            self._cpu.append(cpu / 100.0)
            self._ram.append(ram / 2**20)
            snap = gpu_snapshot()
            if snap is not None:
                self._gpu_mem.append(snap[0])
                self._gpu_util.append(snap[1])
            self._stop.wait(INTERVAL_SECONDS)

    def __enter__(self) -> Sampler:
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=10)

    def summary(self) -> dict[str, Any]:
        cpu = self._cpu[1:] or self._cpu  # drop the priming sample
        result: dict[str, Any] = {
            "cpu_cores_avg": round(statistics.fmean(cpu), 1) if cpu else None,
            "cpu_cores_peak": round(max(cpu), 1) if cpu else None,
            "cpu_percent_of_machine_avg": round(100 * statistics.fmean(cpu) / LOGICAL_CPUS) if cpu else None,
            "ram_mb_peak": round(max(self._ram)) if self._ram else None,
        }
        if self._gpu_util:
            result["gpu_util_percent_avg"] = round(statistics.fmean(self._gpu_util))
            result["gpu_util_percent_peak"] = round(max(self._gpu_util))
            if self.gpu_baseline_mb is not None:
                result["vram_mb_peak"] = round(max(self._gpu_mem) - self.gpu_baseline_mb)
        return result


def wait_for_gpu_release(baseline_mb: float | None, tolerance_mb: float = 150.0, timeout: float = 15.0) -> None:
    """After a model server stops, wait until the card's memory is back near where it started."""
    if baseline_mb is None:
        return
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        used = gpu_memory_used()
        if used is None or used <= baseline_mb + tolerance_mb:
            return
        time.sleep(0.5)
