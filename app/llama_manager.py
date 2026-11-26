"""Single-GPU llama-server supervisor and sequential model swap lock for 4 GB VRAM."""

from __future__ import annotations

from collections.abc import Callable, Iterator
import contextlib
from pathlib import Path
import subprocess
import sys
import threading
import time
from typing import Any
from urllib.parse import urlparse

import httpx

from app.config import REPO_ROOT, settings
from app.inference import LLMClientProtocol, create_llm_client
from app.langchain_llm import validate_loopback_url

ClientResolver = Callable[[str, bool], tuple[LLMClientProtocol | None, dict[str, Any]]]


def _win_flags() -> dict[str, int]:
    return {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}


class LlamaServerManager:
    """Supervises at most one loopback llama-server process so 1.7B and 4B never collide on 4 GB VRAM."""

    def __init__(
        self,
        base_url: str | None = None,
        models_dir: Path | None = None,
        llama_bin: Path | None = None,
        *,
        client_resolver: ClientResolver | None = None,
    ) -> None:
        self.base_url = validate_loopback_url(base_url or settings.llm_server_url, offline_mode=settings.offline_mode)
        parsed = urlparse(self.base_url)
        self.host = parsed.hostname or "127.0.0.1"
        self.port = parsed.port or 8081
        self.models_dir = models_dir or (REPO_ROOT / "models" / "llm")
        self.llama_bin = llama_bin or (REPO_ROOT / "bin" / "llama-cpp" / "llama-server.exe")
        self._client_resolver = client_resolver

        self._lock = threading.RLock()
        self._busy_for_eval = False
        self._proc: subprocess.Popen[bytes] | None = None
        self.active_model: str | None = None

    @property
    def busy_for_eval(self) -> bool:
        return self._busy_for_eval

    @contextlib.contextmanager
    def exclusive_eval_lock(self) -> Iterator[None]:
        with self._lock:
            self._busy_for_eval = True
            try:
                yield
            finally:
                self._busy_for_eval = False

    def probe_running_model(self) -> str | None:
        try:
            with httpx.Client(trust_env=False, timeout=1.0) as client:
                r = client.get(f"{self.base_url}/v1/models")
                if r.status_code == 200:
                    data = r.json().get("data") or []
                    if data and isinstance(data[0], dict):
                        return str(data[0].get("id") or "")
        except Exception:
            return None
        return None

    def stop_managed_process(self) -> float:
        t0 = time.perf_counter()
        if self._proc is not None:
            if self._proc.poll() is None:
                self._proc.terminate()
                try:
                    self._proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    self._proc.kill()
                    self._proc.wait(timeout=5)
            self._proc = None
            self.active_model = None
        return round((time.perf_counter() - t0) * 1000.0, 2)

    def resolve_client(self, model_name: str, *, auto_spawn: bool = False) -> tuple[LLMClientProtocol | None, dict[str, Any]]:
        if self._client_resolver is not None:
            return self._client_resolver(model_name, auto_spawn)

        running = self.probe_running_model()
        if running and Path(running).name == model_name:
            self.active_model = model_name
            return (
                create_llm_client(self.base_url, model_name),
                {"model": model_name, "status_label": "TERUKUR", "startup_ms": 0.0, "swapped": False},
            )

        if not auto_spawn:
            return (
                None,
                {
                    "model": model_name,
                    "status_label": "BELUM DIUJI",
                    "startup_ms": None,
                    "swapped": False,
                    "reason": f"Server model {model_name} tidak aktif pada {self.base_url} dan auto_spawn_gpu=False",
                },
            )

        model_path = self.models_dir / model_name
        if not self.llama_bin.is_file() or not model_path.is_file():
            return (
                None,
                {
                    "model": model_name,
                    "status_label": "BELUM DIUJI",
                    "startup_ms": None,
                    "swapped": False,
                    "reason": f"Bobot atau llama-server belum tersedia lokal untuk {model_name}",
                },
            )

        # If an external unmanaged llama-server holds the port with a different model, do not collide
        if running and self._proc is None:
            return (
                None,
                {
                    "model": model_name,
                    "status_label": "BELUM DIUJI",
                    "startup_ms": None,
                    "swapped": False,
                    "reason": f"Port {self.port} sedang dipakai proses eksternal ({running}); matikan dahulu untuk auto-swap",
                },
            )

        stop_ms = self.stop_managed_process()
        cmd = [
            str(self.llama_bin),
            "--model",
            str(model_path),
            "--alias",
            model_name,
            "--host",
            self.host,
            "--port",
            str(self.port),
            "--n-gpu-layers",
            "99",
            "--ctx-size",
            str(settings.llm_context_tokens),
            "--parallel",
            "1",
            "--reasoning",
            "off",
            "--no-cache-prompt",
            "--fit",
            "off",
        ]
        t_boot = time.perf_counter()
        self._proc = subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            **_win_flags(),
        )
        deadline = time.monotonic() + 120.0
        ready = False
        with httpx.Client(trust_env=False, timeout=0.6) as client:
            while time.monotonic() < deadline:
                if self._proc.poll() is not None:
                    break
                try:
                    if client.get(f"{self.base_url}/health").status_code == 200:
                        ready = True
                        break
                except httpx.RequestError:
                    pass
                time.sleep(0.25)

        if not ready:
            self.stop_managed_process()
            return (
                None,
                {
                    "model": model_name,
                    "status_label": "BELUM DIUJI",
                    "startup_ms": None,
                    "swapped": False,
                    "reason": f"Gagal menyalakan llama-server untuk {model_name} dalam batas waktu",
                },
            )

        startup_ms = round((time.perf_counter() - t_boot) * 1000.0, 2)
        self.active_model = model_name
        return (
            create_llm_client(self.base_url, model_name),
            {
                "model": model_name,
                "status_label": "TERUKUR",
                "startup_ms": startup_ms,
                "stop_previous_ms": stop_ms,
                "swapped": True,
            },
        )

    def shutdown(self) -> None:
        with self._lock:
            self.stop_managed_process()
