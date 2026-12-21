"""Entrypoints for the API and the isolated CPU or CUDA worker in Compose."""
from __future__ import annotations

import json
import os
from pathlib import Path
import secrets
import signal
import sys
import threading
import time
from types import SimpleNamespace
from urllib.request import urlopen


ROOT = Path("/srv/docintel/storage")
KEYS = ROOT / "keys.json"
ADMIN = ROOT / "admin-password"
PULSE = Path("/tmp/worker.pulse")
REPORT = ROOT / "worker-device.json"
# ponytail: one ceiling for any job; derive it from pages x worker_page_timeout_seconds if long files reach it.
JOB_PULSE_LIMIT = 1800.0


def check(command: str) -> None:
    if command == "heartbeat":
        if not PULSE.exists() or time.time() - PULSE.stat().st_mtime > 240:
            raise SystemExit(1)
        return
    with urlopen("http://127.0.0.1:8080/ready", timeout=3) as response:
        if json.load(response).get("status") != "ok":
            raise SystemExit(1)


def configure(is_api: bool) -> None:
    from cryptography.fernet import Fernet
    import psycopg

    os.umask(0o077)
    Path.home().mkdir(parents=True, exist_ok=True)
    password = Path("/run/db-key/password").read_text("ascii").strip()
    if len(password) != 64 or not all(c in "0123456789abcdef" for c in password):
        raise RuntimeError("Kunci PostgreSQL tidak valid.")
    socket = "/var/run/postgresql"
    if not KEYS.exists():
        # Never issue a different encryption key for a previously initialized vault.
        with psycopg.connect(host=socket, user="postgres", dbname="docintel", password=password) as conn:
            new_db = conn.execute("SELECT to_regclass('public.users') IS NULL").fetchone()[0]
        if not is_api or not new_db or any((ROOT / "private").glob("*")):
            raise RuntimeError("Pulihkan volume app_data beserta kunci aslinya.")
        with KEYS.open("x", encoding="ascii") as handle:
            json.dump(dict(STORAGE_FERNET_KEY=Fernet.generate_key().decode("ascii"),
                           DATABASE_APP_PASSWORD=secrets.token_hex(32), JWT_SECRET_KEY=secrets.token_hex(48)), handle)
    keys = json.loads(KEYS.read_text("ascii"))
    for name in ("STORAGE_FERNET_KEY", "DATABASE_APP_PASSWORD", "JWT_SECRET_KEY"):
        if not keys[name]:
            raise RuntimeError("Kunci aplikasi tidak lengkap.")
        os.environ[name] = keys[name]
    os.environ["DATABASE_OWNER_URL"] = f"postgresql+psycopg://postgres:{password}@/docintel?host={socket}"


def start_api(db, store) -> None:
    from fastapi import HTTPException
    from sqlalchemy import text
    import uvicorn

    from app.accounts import upsert_account
    from app.api import create_app
    from app.local_workspace import enable_workspace
    from app.demo_seeds import DEMO_PERMISSIONS
    from app.ocr_engines import active_engine, is_installed, model_path
    from app.ocr_runtime import onnx_available
    from app.config import settings
    from app.structured.qwen import runtime_status
    from app.worker_status import worker_status

    db.run_migrations_and_bootstrap()
    with db.owner_session() as session:
        empty = not session.scalar(text("SELECT EXISTS (SELECT 1 FROM users)"))
    if empty:
        if not ADMIN.exists():
            with ADMIN.open("x", encoding="ascii") as handle:
                handle.write(secrets.token_urlsafe(24) + "\n")
        upsert_account(db, username="admin", password=ADMIN.read_text("ascii").strip(),
                       tenant_id="local", role="admin", permissions=list(DEMO_PERMISSIONS))

    app = create_app(db=db, store=store)
    if os.environ.get("LOCAL_WORKSPACE_PORT"):
        enable_workspace(app, db, "local", int(os.environ["LOCAL_WORKSPACE_PORT"]), container=True)
    engine = active_engine()

    @app.get("/ready", include_in_schema=False)
    def ready():
        try:
            with db.app_session("health", "health") as session:
                session.execute(text("SELECT 1"))
        except Exception:
            raise HTTPException(status_code=503, detail="Database tidak tersedia.") from None
        if settings.ocr_backend == "onnxruntime":
            files = onnx_available(engine) and (engine.kind != "paddle" or all(
                (model_path(name) / "inference.yml").is_file() for name in (engine.detection, engine.recognition)
            ))
        else:
            files = is_installed(engine)
        # The API must pass its own check before Compose starts the worker.
        worker = worker_status()
        return {"status": "ok", "engine": engine.key,
                "qwen": runtime_status(worker),
                "worker_status": "ready" if worker else "unavailable",
                "device": worker.device if worker else None,
                "device_mode": worker.device_mode if worker else None,
                "precision": worker.precision if worker else None,
                "fallback_reason": worker.fallback_reason if worker else None,
                "gpu_fallback_pages": worker.gpu_fallback_pages if worker else None,
                "backend": settings.ocr_backend, "ocr_files": "present" if files else "missing"}

    uvicorn.run(app, host="0.0.0.0", port=8080, access_log=False, proxy_headers=False)


def report_device() -> None:
    from app.config import settings
    from app.ocr import gpu_fallback_pages, loaded_ocr_precision
    from app.structured.qwen import probe_model
    from app.worker_status import WorkerStatus

    choice = os.environ.get("DOCINTEL_SELECTION", settings.ocr_device)
    reason = choice if choice in {"gpu_unavailable", "gpu_start_failed"} else None
    WorkerStatus(
        engine=settings.ocr_engine, backend=settings.ocr_backend, device=settings.ocr_device,
        precision=loaded_ocr_precision() or "fp32", gpu_fallback_pages=gpu_fallback_pages(),
        qwen_probe=probe_model(),
        device_mode="auto" if reason else choice, fallback_reason=reason,
    ).publish(REPORT)


def keep_pulse(stop: threading.Event, job: SimpleNamespace, interval: float = 15.0,
               limit: float = JOB_PULSE_LIMIT) -> None:
    """Touch the pulse while the worker is idle or a job runs within the limit. A long job is not a dead
    worker, but a job past the limit stops the pulse so the container turns unhealthy."""
    while True:
        since = job.since  # read once: the main loop clears it when the job ends
        if since is None or time.monotonic() - since < limit:
            PULSE.touch()
        if stop.wait(interval):
            return


def start_worker(db, store) -> None:
    from app.config import settings
    from app.ingest_worker import IngestWorker
    from app.ocr import reader_configuration, warm_up_gpu
    from app.ocr_gpu import CudaDriverUnavailable

    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    if settings.ocr_device == "gpu":
        try:
            warm_up_gpu()
        except CudaDriverUnavailable as exc:
            raise SystemExit(str(exc)) from None
        except Exception as exc:
            raise SystemExit(f"Uji CUDA gagal ({type(exc).__name__}).") from None
    device, precision = reader_configuration()
    worker = IngestWorker(db=db, store=store, worker_id=f"{device}-{precision}-{os.uname().nodename}")
    report_device()
    next_report = time.monotonic() + 15
    job = SimpleNamespace(since=None)
    threading.Thread(target=keep_pulse, args=(stop, job), daemon=True).start()
    try:
        while not stop.is_set():
            try:
                job.since = time.monotonic()
                try:
                    worked = worker.process_next_job()
                finally:
                    job.since = None
                if worked or time.monotonic() >= next_report:
                    report_device()
                    next_report = time.monotonic() + 15
                if not worked:
                    stop.wait(1)
            except Exception as exc:
                print("Worker gagal mengambil pekerjaan:", type(exc).__name__, file=sys.stderr)
                stop.wait(3)
    finally:
        REPORT.unlink(missing_ok=True)


def main(command: str) -> None:
    if command in {"check", "heartbeat"}:
        check(command)
        return
    if command not in {"api", "worker"}:
        raise SystemExit("Pilih api, worker, check atau heartbeat.")
    configure(command == "api")
    # These modules read settings at import time.
    from app.config import settings
    from app.db import DatabaseManager
    from app.security import EncryptedFileStore, enable_offline_network_guard

    if not settings.offline_mode or settings.ocr_device not in {"cpu", "gpu"}:
        raise RuntimeError("Profil Docker memerlukan mode luring dan perangkat yang valid.")
    if settings.ocr_device == "gpu" and (command != "worker" or settings.ocr_backend != "onnxruntime"):
        raise RuntimeError("Hanya worker ONNX Runtime yang dapat memakai GPU.")
    with enable_offline_network_guard():
        db = DatabaseManager()
        store = EncryptedFileStore(settings.private_storage_dir)
        (start_api if command == "api" else start_worker)(db, store)


if __name__ == "__main__":
    main(sys.argv[1])
