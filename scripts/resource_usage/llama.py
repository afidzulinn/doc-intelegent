"""A private llama-server for one measurement: one model, one port, on the card or on the processor."""

from __future__ import annotations

import json
import subprocess
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.config import REPO_ROOT
from scripts.resource_usage.sampler import gpu_memory_used, wait_for_gpu_release

LLAMA_SERVER = REPO_ROOT / "bin" / "llama-cpp" / "llama-server.exe"
START_TIMEOUT_SECONDS = 240


@dataclass
class RunningModel:
    pid: int
    url: str
    load_seconds: float
    gpu_baseline_mb: float | None
    vram_mb_after_load: float | None

    def read(self, content: Any, *, system: str | None = None, max_tokens: int = 256, extra: dict[str, Any] | None = None) -> dict[str, Any]:
        """Send one page image and instruction to the vision reader (one non-streamed request). Returns llama.cpp's own timings plus the reply text."""
        messages = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": content}]
        body = {"messages": messages, "temperature": 0, "max_tokens": max_tokens, **(extra or {})}
        request = urllib.request.Request(f"{self.url}/v1/chat/completions", json.dumps(body).encode(), {"Content-Type": "application/json"})
        started = time.perf_counter()
        with urllib.request.urlopen(request, timeout=1800) as response:
            reply = json.load(response)
        timings = reply.get("timings") or {}
        return {
            "text": reply["choices"][0]["message"]["content"] or "",
            "seconds": time.perf_counter() - started,
            "prompt_tokens": timings.get("prompt_n"),
            "prompt_ms": timings.get("prompt_ms"),
            "output_tokens": timings.get("predicted_n"),
            "output_tokens_per_second": timings.get("predicted_per_second"),
        }


def _wait_until_ready(url: str, process: subprocess.Popen[bytes]) -> None:
    deadline = time.monotonic() + START_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError("llama-server berhenti saat memuat model (kemungkinan memori kartu grafis tidak cukup)")
        try:
            with urllib.request.urlopen(f"{url}/health", timeout=2) as response:
                if json.load(response).get("status") == "ok":
                    return
        except (urllib.error.URLError, OSError, ValueError):
            time.sleep(0.5)
    raise RuntimeError("llama-server tidak siap dalam batas waktu")


@contextmanager
def running_model(
    model: Path, *, on_gpu: bool, port: int, context_tokens: int, projector: Path | None = None, extra_args: tuple[str, ...] = ()
) -> Iterator[RunningModel]:
    """Start llama-server for `model`, yield it once ready, and stop it afterwards.

    Nothing the server prints is kept: its output can contain the text of a request.
    """
    command = [
        str(LLAMA_SERVER), "--model", str(model), "--host", "127.0.0.1", "--port", str(port),
        "--n-gpu-layers", "99" if on_gpu else "0", "--ctx-size", str(context_tokens), "--parallel", "1", "--fit", "off", *extra_args,
    ]
    if not on_gpu:
        # Without this a CUDA build still borrows the card for prompt processing, and the "processor only" numbers are not
        command += ["--device", "none"]
    if projector is not None:
        command += ["--mmproj", str(projector)] + ([] if on_gpu else ["--no-mmproj-offload"])
    baseline = gpu_memory_used()
    started = time.perf_counter()
    process = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    url = f"http://127.0.0.1:{port}"
    try:
        _wait_until_ready(url, process)
        loaded = gpu_memory_used()
        yield RunningModel(
            pid=process.pid,
            url=url,
            load_seconds=round(time.perf_counter() - started, 1),
            gpu_baseline_mb=baseline,
            vram_mb_after_load=round(loaded - baseline) if loaded is not None and baseline is not None else None,
        )
    finally:
        process.terminate()
        try:
            process.wait(timeout=20)
        except subprocess.TimeoutExpired:
            process.kill()
        wait_for_gpu_release(baseline)
