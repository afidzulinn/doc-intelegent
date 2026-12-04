"""What the local server starts with, chosen in the web page instead of on the command line.

`python -m scripts.run_demo` reads the saved choice, starts the server, and keeps a `Launcher` on
`app.state`. When someone picks a different database, OCR engine, or reading device in the browser,
the route saves the choice and asks the launcher to restart; the launcher loop then rebuilds
everything with the new choice in the same process.

Only choices from a fixed list are accepted. A browser can never hand the server a database URL.
"""

from __future__ import annotations

import json
import os
import socket
import threading
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

from app.config import REPO_ROOT
from app.ocr_engines import DEFAULT_ENGINE, ENGINES, is_installed
from app.ocr_gpu import gpu_runtime_available
from app.ocr_runtime import onnx_available

DatabaseChoice = Literal["builtin", "docker"]
ReadingDevice = Literal["cpu", "gpu"]

CONFIG_PATH = REPO_ROOT / "storage" / "demo_runtime" / "launch.json"
# The PostgreSQL container from docker-compose.yml. Override with DEMO_DATABASE_URL for other credentials.
DOCKER_DATABASE_URL = os.environ.get(
    "DEMO_DATABASE_URL", "postgresql+psycopg://postgres:postgres_owner_password@127.0.0.1:5432/docintel"
)
RESTART_DELAY_SECONDS = 0.4
SAVED_KEYS = ("database", "ocr_engine", "ocr_device")


@dataclass
class LaunchConfig:
    database: DatabaseChoice = "builtin"
    ocr_engine: str = DEFAULT_ENGINE
    ocr_device: ReadingDevice = "gpu"

    def database_url(self) -> str | None:
        """External database URL, or None for the database the launcher runs itself."""
        return DOCKER_DATABASE_URL if self.database == "docker" else None


def _default_config() -> LaunchConfig:
    preferred = LaunchConfig(ocr_device="gpu" if gpu_runtime_available() else "cpu")
    return preferred if not validation_error(preferred) else LaunchConfig(ocr_device="cpu")


def load_config(path: Path | None = None) -> LaunchConfig:
    path = path or CONFIG_PATH
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        config = LaunchConfig(**{k: raw[k] for k in SAVED_KEYS if k in raw})
    except (OSError, ValueError, TypeError):
        return _default_config()
    return config if not validation_error(config) else _default_config()


def save_config(config: LaunchConfig, path: Path | None = None) -> None:
    path = path or CONFIG_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(asdict(config), indent=2), encoding="utf-8")


def docker_database_reachable(timeout: float = 0.4) -> bool:
    target = urlsplit(DOCKER_DATABASE_URL)
    try:
        with socket.create_connection((target.hostname or "127.0.0.1", target.port or 5432), timeout=timeout):
            return True
    except OSError:
        return False


def validation_error(config: LaunchConfig) -> str | None:
    """Why this choice cannot be started, in words for the person choosing, or None when it can."""
    if config.database not in ("builtin", "docker"):
        return "Pilihan tempat penyimpanan tidak dikenal."
    engine = ENGINES.get(config.ocr_engine)
    if engine is None:
        return "Pilihan pembaca tulisan (OCR) tidak dikenal."
    if not is_installed(engine):
        return f"Berkas model {engine.label} belum ada di folder models/paddleocr."
    if config.ocr_device not in ("cpu", "gpu"):
        return "Pilihan perangkat baca tidak dikenal."
    if config.ocr_device == "gpu" and engine.kind == "indra":
        return f"{engine.label} hanya berjalan di prosesor."
    if config.ocr_device == "gpu" and not onnx_available(engine):
        return f"{engine.label} belum punya berkas inference.onnx, jadi belum bisa dibaca di kartu grafis."
    if config.ocr_device == "gpu" and not gpu_runtime_available():
        return "Paket onnxruntime-gpu belum terpasang, jadi pembacaan di kartu grafis belum tersedia."
    return None


def describe_options(current: LaunchConfig) -> dict[str, Any]:
    """Everything the settings panel shows: the current choice and what else can be picked."""
    docker_up = docker_database_reachable()
    return {
        "current": asdict(current),
        "databases": [
            {"id": "builtin", "label": "Bawaan", "note": "Disimpan di folder proyek. Tidak perlu menyiapkan apa pun.", "available": True},
            {
                "id": "docker",
                "label": "PostgreSQL di Docker",
                "note": "Kontainer PostgreSQL di port 5432." if docker_up else "Kontainer belum menyala. Jalankan: docker compose up -d postgres",
                "available": docker_up,
            },
        ],
        "ocr_engines": [
            {"id": engine.key, "label": engine.label, "note": engine.note, "available": is_installed(engine), "fast": onnx_available(engine)}
            for engine in ENGINES.values()
        ],
        "gpu_available": gpu_runtime_available(),
    }


@dataclass
class Launcher:
    """Handle the running server gives the web routes so they can ask for a restart."""

    config: LaunchConfig
    stop_server: Callable[[], None]
    pending: LaunchConfig | None = field(default=None, init=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)

    def request_restart(self, config: LaunchConfig) -> None:
        """Save the choice and stop the server shortly, after the HTTP response has been sent."""
        with self._lock:
            save_config(config)
            self.pending = config
        threading.Timer(RESTART_DELAY_SECONDS, self.stop_server).start()
