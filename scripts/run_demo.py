"""One-command launcher for the local Eximbank Document Intelligence & RAG demo website.

Usage:
    .\\.venv\\Scripts\\python.exe -m scripts.run_demo [--port 8000] [--no-llm] [--check-only]
"""

from __future__ import annotations

import argparse
import os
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
from app.inference import DeterministicTestLLMClient, LLMClientProtocol
from app.ingest_worker import IngestWorker
from app.llama_manager import LlamaServerManager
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


def main() -> None:
    parser = argparse.ArgumentParser(description="Jalankan portal web demo & evaluasi RAG lokal dalam satu perintah.")
    parser.add_argument("--host", default="127.0.0.1", help="Alamat bind HTTP lokal (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8000, help="Port HTTP lokal (default: 8000)")
    parser.add_argument("--llm-port", type=int, default=8081, help="Port loopback llama-server (default: 8081)")
    parser.add_argument(
        "--model",
        default="Qwen3-4B-Q4_K_M.gguf",
        help="Model default untuk chat RAG (default: Qwen3-4B-Q4_K_M.gguf)",
    )
    parser.add_argument(
        "--no-llm",
        "--deterministic-llm",
        dest="deterministic_llm",
        action="store_true",
        help="Gunakan klien deterministik terikat kutipan tanpa menyalakan proses GPU llama-server.",
    )
    parser.add_argument(
        "--skip-ocr-seed",
        action="store_true",
        help="Lewati pembuatan fixture gambar KTP OCR saat startup awal agar booting lebih cepat.",
    )
    parser.add_argument(
        "--database-url",
        default=os.environ.get("DEMO_DATABASE_URL"),
        help="Pakai PostgreSQL + pgvector yang sudah berjalan (misalnya kontainer docker-compose) alih-alih pgserver lokal. "
        "Contoh: postgresql+psycopg://postgres:postgres_owner_password@127.0.0.1:5432/docintel",
    )
    parser.add_argument(
        "--check-only",
        action="store_true",
        help="Jalankan migrasi, seed data demo, dan verifikasi kesiapan lalu keluar.",
    )
    args = parser.parse_args()

    _ensure_frontend_bundle_built()

    pg_server = None
    runtime_dir = REPO_ROOT / "storage" / "demo_runtime"
    pg_dir = runtime_dir / "pgdata"
    vault_dir = runtime_dir / "private_vault"
    runtime_dir.mkdir(parents=True, exist_ok=True)
    vault_dir.mkdir(parents=True, exist_ok=True)

    if args.database_url:
        print("[1/4] Memakai PostgreSQL + pgvector yang sudah berjalan (--database-url)...")
        owner_url = args.database_url
    else:
        import pgserver

        print("[1/4] Menyiapkan PostgreSQL lokal + ekstensi pgvector & Row-Level Security...")
        pg_server = pgserver.get_server(str(pg_dir))
        owner_url = _ensure_database_exists(pg_server.get_uri(), db_name="rag_demo")

    # Owner URL is used for migrations only; runtime queries go through docintel_app (NOBYPASSRLS).
    db = DatabaseManager(owner_url=owner_url)
    db.run_migrations_and_bootstrap()
    store = EncryptedFileStore(vault_dir)

    print("[2/4] Memuat akun RBAC & fixture DATA DEMO Eximbank...")
    seed_info = seed_demo_environment(
        db=db,
        store=store,
        password=DEFAULT_DEMO_PASSWORD,
        include_ocr_demo=not args.skip_ocr_seed,
    )

    llama_mgr = LlamaServerManager(base_url=f"http://127.0.0.1:{args.llm_port}")
    llm_client: LLMClientProtocol | None = None

    if args.deterministic_llm:
        print("[3/4] Mode --no-llm aktif: memakai klien kutipan deterministik lokal.")
        llm_client = DeterministicTestLLMClient()
    else:
        print(f"[3/4] Menyiapkan server inferensi lokal ({args.model}) pada port {args.llm_port}...")
        booted_client, meta = llama_mgr.resolve_client(args.model, auto_spawn=True)
        if booted_client is not None:
            llm_client = booted_client
            print(f"      Model siap ({meta.get('startup_ms', 0)} ms).")
        else:
            print(f"      Catatan: {meta.get('reason')}. Beralih ke klien kutipan deterministik agar demo tetap berjalan.")
            llm_client = DeterministicTestLLMClient()

    stop_worker = threading.Event()
    _start_background_worker(db, store, stop_worker)

    app = create_app(db=db, store=store, llm_client=llm_client)
    app.state.llama_manager = llama_mgr

    url = f"http://{args.host}:{args.port}"
    print("[4/4] Portal Web Demo & Evaluasi RAG siap diakses!")
    print(f"      URL Aplikasi        : {url}")
    print(f"      Sandi Akun Demo     : {seed_info['default_password']}")
    print("      Akun Klien Demo     : klien-demo      (Dokumen & Chat, PII disamarkan)")
    print("      Akun Reviewer PII   : reviewer-demo   (Dokumen, Verifikasi Field, Crop KTP/KK)")
    print("      Akun Evaluator/Admin: evaluator-admin (Dokumen, Chat, Evaluasi 1.7B vs 4B, Sizing GPU)")

    if args.check_only:
        stop_worker.set()
        llama_mgr.shutdown()
        if pg_server is not None:
            pg_server.cleanup()
        return

    try:
        uvicorn.run(app, host=args.host, port=args.port, log_level="info")
    finally:
        stop_worker.set()
        time.sleep(0.2)
        llama_mgr.shutdown()
        if pg_server is not None:
            pg_server.cleanup()


if __name__ == "__main__":
    main()
