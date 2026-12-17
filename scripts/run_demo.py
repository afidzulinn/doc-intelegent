"""One-command launcher for the local Eximbank document processing website.

Usage:
    python -m scripts.run_demo

The database, the OCR engine, and whether it reads on the graphics card are chosen in the local
operational overview ("Pengaturan sistem"). The server restarts itself in this same process when the choice
changes. Command-line options only set the starting choice.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import subprocess
import threading
import time
from urllib.parse import urlsplit, urlunsplit

import uvicorn

from app.api import create_app
from app.config import REPO_ROOT
from app.db import DatabaseManager
from app.demo_seeds import DEFAULT_DEMO_PASSWORD, seed_demo_environment
from app import launcher as launcher_module
from app.ingest_worker import IngestWorker
from app.launcher import LaunchConfig, Launcher, load_config
from app.config import settings
from app.ocr import use_ocr_engine
from app.security import EncryptedFileStore


def _frontend_bundle_is_fresh(index_html: Path, web_dir: Path) -> bool:
    if not index_html.is_file():
        return False
    built_at = index_html.stat().st_mtime
    sources = [p for p in (web_dir / "src").rglob("*") if p.is_file()]
    sources += [web_dir / name for name in ("index.html", "package.json", "vite.config.ts", "tsconfig.json")]
    return all(p.stat().st_mtime <= built_at for p in sources if p.is_file())


def _ensure_frontend_bundle_built() -> None:
    index_html = REPO_ROOT / "app" / "web_static" / "index.html"
    web_dir = REPO_ROOT / "web"
    if _frontend_bundle_is_fresh(index_html, web_dir) or not (web_dir / "src").is_dir():
        return
    print("[0/4] Bundle frontend usang atau belum ada, membangun ulang web/ -> app/web_static/ ...")
    npm_cmd = "npm.cmd" if Path("C:/Windows").exists() else "npm"
    if not (web_dir / "node_modules").is_dir():
        subprocess.run([npm_cmd, "--prefix", str(web_dir), "install"], check=True)
    subprocess.run([npm_cmd, "--prefix", str(web_dir), "run", "build"], check=True)


def _open_local_pgserver(pg_dir: Path):
    """Start pgserver cleanly on Windows without putting pg_ctl's -l log handle inside PGDATA."""
    import psutil
    import pgserver
    from pgserver._commands import pg_ctl
    from pgserver.postgres_server import PostmasterInfo
    from pgserver.utils import find_suitable_port

    pinfo = PostmasterInfo.read_from_pgdata(pg_dir)
    if pinfo is not None and pinfo.is_running() and pinfo.status == "ready":
        return pgserver.get_server(str(pg_dir))

    # Terminate any half-started postgres process stuck on PGDATA/log sharing violation from an interrupted run
    norm_pgdata = str(pg_dir.resolve()).lower()
    for proc in psutil.process_iter(attrs=["name", "cmdline"]):
        try:
            name = (proc.info.get("name") or "").lower()
            cmdline = " ".join(proc.info.get("cmdline") or []).lower()
            if name in ("postgres.exe", "pg_ctl.exe") and norm_pgdata in cmdline:
                proc.terminate()
                proc.wait(timeout=3)
        except (psutil.Error, OSError):
            pass

    stale_in_pgdata_log = pg_dir / "log"
    if stale_in_pgdata_log.is_file():
        try:
            stale_in_pgdata_log.unlink()
        except OSError:
            pass

    if (pg_dir / "PG_VERSION").is_file():
        ext_log = pg_dir.parent / "pgserver.log"
        port = find_suitable_port("127.0.0.1")
        pg_ctl(
            ["-w", "-o", '-h "127.0.0.1"', "-o", f"-p {port}", "-l", str(ext_log), "start"],
            pgdata=pg_dir,
            timeout=30,
        )

    return pgserver.get_server(str(pg_dir))


def _with_psycopg_scheme(uri: str, db_name: str = "rag_demo") -> str:
    parts = urlsplit(uri)
    scheme = "postgresql+psycopg"
    path = f"/{db_name}"
    return urlunsplit((scheme, parts.netloc, path, parts.query, parts.fragment))


def _ensure_database_exists(base_uri: str, db_name: str = "rag_demo") -> str:
    import psycopg

    raw_pg = urlunsplit(("postgresql", urlsplit(base_uri).netloc, "/postgres", "", ""))
    with psycopg.connect(raw_pg, autocommit=True) as conn:
        exists = conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (db_name,)).fetchone()
        if not exists:
            conn.execute(f'CREATE DATABASE "{db_name}"')
    return _with_psycopg_scheme(base_uri, db_name=db_name)


def _start_background_worker(db: DatabaseManager, store: EncryptedFileStore, stop_event: threading.Event) -> threading.Thread:
    worker = IngestWorker(db=db, store=store, worker_id="demo-live-worker")

    def _loop() -> None:
        while not stop_event.is_set():
            try:
                worked = worker.process_next_job()
                if not worked:
                    stop_event.wait(0.8)
            except Exception as exc:  # noqa: BLE001 - keep the demo worker alive; log type only, never document content
                print(f"      [worker] galat {type(exc).__name__}, mencoba lagi.", flush=True)
                stop_event.wait(1.5)

    t = threading.Thread(target=_loop, name="demo-ingest-worker", daemon=True)
    t.start()
    return t


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Jalankan portal web. Tanpa opsi, pilihan database dan pembaca tulisan diambil dari pengaturan di halaman web."
    )
    parser.add_argument("--host", default="127.0.0.1", help="Alamat bind HTTP lokal (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8000, help="Port HTTP lokal (default: 8000)")
    parser.add_argument("--ocr-device", choices=("cpu", "gpu"), default=None, help="Baca di prosesor atau di kartu grafis (mengganti pilihan tersimpan).")
    parser.add_argument(
        "--skip-ocr-seed",
        action="store_true",
        help="Lewati pembuatan fixture gambar KTP OCR saat startup awal agar booting lebih cepat.",
    )
    parser.add_argument(
        "--database-url",
        default=None,
        help="Mulai dengan PostgreSQL yang sudah berjalan, misalnya kontainer docker-compose (mengganti pilihan tersimpan).",
    )
    parser.add_argument(
        "--check-only",
        action="store_true",
        help="Jalankan migrasi, seed data demo, dan verifikasi kesiapan lalu keluar.",
    )
    return parser.parse_args()


def _initial_config(args: argparse.Namespace) -> LaunchConfig:
    """The saved choice from the web page, with any command-line option taking precedence."""
    config = load_config()
    if args.database_url:
        launcher_module.DOCKER_DATABASE_URL = args.database_url
        config.database = "docker"
    if args.ocr_device:
        config.ocr_device = args.ocr_device
    return config


def _open_database(config: LaunchConfig, pg_dir: Path) -> tuple[DatabaseManager, object | None]:
    external_url = config.database_url()
    if external_url:
        print("[1/3] Memakai PostgreSQL di Docker...")
        return DatabaseManager(owner_url=external_url), None
    print("[1/3] Menyiapkan PostgreSQL bawaan dengan Row-Level Security...")
    pg_server = _open_local_pgserver(pg_dir)
    return DatabaseManager(owner_url=_ensure_database_exists(pg_server.get_uri(), db_name="rag_demo")), pg_server


def _run_once(args: argparse.Namespace, config: LaunchConfig) -> LaunchConfig | None:
    """Start everything for one configuration. Returns the next configuration when a restart was requested."""
    settings.workflow_enabled = True
    runtime_dir = REPO_ROOT / "storage" / "demo_runtime"
    vault_dir = runtime_dir / "private_vault"
    vault_dir.mkdir(parents=True, exist_ok=True)

    settings.ocr_device = config.ocr_device
    use_ocr_engine(config.ocr_engine)
    db, pg_server = _open_database(config, runtime_dir / "pgdata")
    # Owner URL is used for migrations only; runtime queries go through docintel_app (NOBYPASSRLS).
    db.run_migrations_and_bootstrap()
    store = EncryptedFileStore(vault_dir)

    print("[2/3] Memuat akun & dokumen contoh...")
    seed_demo_environment(db=db, store=store, password=DEFAULT_DEMO_PASSWORD, include_ocr_demo=not args.skip_ocr_seed)

    stop_worker = threading.Event()
    _start_background_worker(db, store, stop_worker)

    app = create_app(db=db, store=store)
    if args.host in {"localhost", "127.0.0.1", "::1"}:
        from app.demo_seeds import DEMO_TENANT
        from app.local_workspace import enable_workspace
        enable_workspace(app, db, DEMO_TENANT, args.port)
    server = uvicorn.Server(uvicorn.Config(app, host=args.host, port=args.port, log_level="info"))
    launcher = Launcher(config=config, stop_server=lambda: setattr(server, "should_exit", True))
    app.state.launcher = launcher

    device = "kartu grafis" if config.ocr_device == "gpu" else "prosesor"
    print(f"[3/3] Siap. Pembaca tulisan: {config.ocr_engine} di {device}. Buka alamat ini di browser:")
    print(f"      {'http://' + args.host + ':' + str(args.port)}")
    print("      Pengaturan sistem tersedia di Ringkasan untuk layanan lokal.")

    try:
        if not args.check_only:
            server.run()
    finally:
        stop_worker.set()
        time.sleep(0.2)
        if db.app_engine is not None:
            db.app_engine.dispose()
        db.owner_engine.dispose()
        if pg_server is not None and launcher.pending is None:
            pg_server.cleanup()
    return launcher.pending


def main() -> None:
    args = _parse_args()
    _ensure_frontend_bundle_built()
    config: LaunchConfig | None = _initial_config(args)
    while config is not None:
        config = _run_once(args, config)
        if config is not None:
            print("\n[ulang] Pengaturan diganti dari halaman web. Memulai ulang dengan pilihan baru...\n")


if __name__ == "__main__":
    main()
