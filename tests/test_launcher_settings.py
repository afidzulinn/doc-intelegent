"""Choosing the database, OCR engine, and reading device from the web page instead of the command line."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import launcher as launcher_module
from app.api import create_app
from app.db import DatabaseManager
from app.launcher import LaunchConfig, Launcher, load_config, save_config, validation_error
from app.security import EncryptedFileStore


@pytest.fixture
def launcher_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """OCR model files and the GPU runtime are not part of these tests: both are reported present."""
    monkeypatch.setattr(launcher_module, "CONFIG_PATH", tmp_path / "launch.json")
    monkeypatch.setattr(launcher_module, "is_installed", lambda engine: True)
    monkeypatch.setattr(launcher_module, "onnx_available", lambda engine: True)
    monkeypatch.setattr(launcher_module, "gpu_runtime_available", lambda: True)
    return tmp_path


def test_config_round_trip_and_fallback_to_defaults(launcher_env: Path) -> None:
    path = launcher_env / "launch.json"
    save_config(LaunchConfig(database="docker", ocr_engine="ppocrv6_small", ocr_device="gpu"), path)
    assert load_config(path) == LaunchConfig(database="docker", ocr_engine="ppocrv6_small", ocr_device="gpu")

    path.write_text("{ not json", encoding="utf-8")
    assert load_config(path) == LaunchConfig()
    # A saved choice that no longer works must not block start-up
    save_config(LaunchConfig(ocr_engine="tidak_ada"), path)
    assert load_config(path) == LaunchConfig()
    # Choices saved by the earlier question-answering version are ignored, not fatal
    path.write_text('{"database": "docker", "answer_mode": "gpu", "model": "Qwen3-4B-Q4_K_M.gguf"}', encoding="utf-8")
    assert load_config(path) == LaunchConfig(database="docker")


def test_validation_names_the_problem(launcher_env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert validation_error(LaunchConfig()) is None
    assert validation_error(LaunchConfig(ocr_device="gpu")) is None
    assert "tidak dikenal" in (validation_error(LaunchConfig(ocr_engine="tidak_ada")) or "")
    assert "tidak dikenal" in (validation_error(LaunchConfig(ocr_device="tpu")) or "")  # type: ignore[arg-type]
    monkeypatch.setattr(launcher_module, "gpu_runtime_available", lambda: False)
    assert "onnxruntime-gpu" in (validation_error(LaunchConfig(ocr_device="gpu")) or "")
    assert validation_error(LaunchConfig(ocr_device="cpu")) is None
    assert LaunchConfig(database="builtin").database_url() is None
    assert LaunchConfig(database="docker").database_url() == launcher_module.DOCKER_DATABASE_URL


def test_system_routes_apply_a_valid_choice_and_refuse_the_rest(
    pg_db: DatabaseManager, tmp_path: Path, launcher_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = create_app(db=pg_db, store=EncryptedFileStore(tmp_path / "priv"))
    client = TestClient(app)

    # Not started by the launcher: the page hides the panel and changes are refused
    assert client.get("/api/v1/system/config").json() == {"managed": False}
    refused = client.post("/api/v1/system/config", json={"database": "builtin", "ocr_device": "cpu"})
    assert refused.status_code == 409

    stopped: list[bool] = []
    monkeypatch.setattr(launcher_module, "RESTART_DELAY_SECONDS", 0.0)
    app.state.launcher = Launcher(config=LaunchConfig(), stop_server=lambda: stopped.append(True))
    monkeypatch.setattr(launcher_module, "docker_database_reachable", lambda timeout=0.4: False)
    monkeypatch.setattr("app.routes.system.docker_database_reachable", lambda: False)

    options = client.get("/api/v1/system/config").json()
    assert options["managed"] is True and options["current"]["ocr_device"] == "gpu"
    assert options["gpu_available"] is True
    assert [db["id"] for db in options["databases"]] == ["builtin", "docker"]
    assert {e["id"] for e in options["ocr_engines"]} >= {"ppocrv5_mobile", "ppocrv6_small"}

    # Docker is not running: refused with the command that fixes it, and nothing restarts
    down = client.post("/api/v1/system/config", json={"database": "docker"})
    assert down.status_code == 422 and "docker compose up" in down.json()["detail"]
    # An unknown engine is refused; a database URL or command is not even accepted by the schema
    assert client.post("/api/v1/system/config", json={"database": "builtin", "ocr_engine": "tidak_ada"}).status_code == 422
    assert client.post("/api/v1/system/config", json={"database": "builtin", "ocr_engine": "x; rm -rf"}).status_code == 422
    assert client.post("/api/v1/system/config", json={"database": "postgresql://evil"}).status_code == 422
    assert stopped == []

    accepted = client.post("/api/v1/system/config", json={"database": "builtin", "ocr_engine": "ppocrv6_small", "ocr_device": "gpu"})
    assert accepted.status_code == 200 and accepted.json()["status"] == "restarting"
    assert load_config(launcher_env / "launch.json") == LaunchConfig(ocr_engine="ppocrv6_small", ocr_device="gpu")
    assert app.state.launcher.pending == LaunchConfig(ocr_engine="ppocrv6_small", ocr_device="gpu")
    for _ in range(50):
        if stopped:
            break
        __import__("time").sleep(0.02)
    assert stopped == [True]


def test_system_routes_are_closed_to_other_computers(pg_db: DatabaseManager, tmp_path: Path) -> None:
    app = create_app(db=pg_db, store=EncryptedFileStore(tmp_path / "priv"))
    client = TestClient(app, client=("192.168.1.20", 50000))
    assert client.get("/api/v1/system/config").status_code == 403
    assert client.post("/api/v1/system/config", json={"database": "builtin"}).status_code == 403
