"""Standalone CLI entrypoint for the isolated Document Intelligence ingest worker."""

from __future__ import annotations

import argparse
import subprocess
import sys
import time

from app.config import settings
from app.db import DatabaseManager
from app.ingest_worker import IngestWorker
from app.security import EncryptedFileStore, get_safe_logger

logger = get_safe_logger("docintel.worker_main")


def _run_single_worker(worker_id: str, once: bool, poll_interval: float) -> None:
    db = DatabaseManager()
    db.run_migrations_and_bootstrap()
    store = EncryptedFileStore(settings.private_storage_dir)
    worker = IngestWorker(db=db, store=store, worker_id=worker_id)

    logger.info("Starting isolated ingest worker_id=%s offline_mode=%s", worker_id, settings.offline_mode)
    try:
        while True:
            did_work = worker.process_next_job()
            if not did_work:
                if once:
                    break
                time.sleep(poll_interval)
    except KeyboardInterrupt:
        logger.info("Stopping ingest worker_id=%s", worker_id)


def _run_parallel_workers(base_worker_id: str, workers: int, once: bool, poll_interval: float) -> None:
    # Migrate once before spawning worker processes competing via FOR UPDATE SKIP LOCKED
    db = DatabaseManager()
    db.run_migrations_and_bootstrap()

    procs: list[subprocess.Popen[bytes]] = []
    logger.info("Spawning %s parallel ingest workers (base=%s)", workers, base_worker_id)
    try:
        for i in range(workers):
            cmd = [
                sys.executable,
                "-m",
                "app.worker_main",
                "--worker-id",
                f"{base_worker_id}-{i + 1}",
                "--workers",
                "1",
                "--poll-interval",
                str(poll_interval),
            ]
            if once:
                cmd.append("--once")
            procs.append(subprocess.Popen(cmd))

        for proc in procs:
            proc.wait()
    except KeyboardInterrupt:
        logger.info("Interrupt received; stopping %s parallel workers", len(procs))
        for proc in procs:
            if proc.poll() is None:
                proc.terminate()
        for proc in procs:
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Run isolated Document Intelligence ingest worker.")
    parser.add_argument("--worker-id", default="worker-local-1")
    parser.add_argument("--workers", type=int, default=1, help="Number of parallel worker processes (SKIP LOCKED)")
    parser.add_argument("--once", action="store_true", help="Drain current queue once and exit")
    parser.add_argument("--poll-interval", type=float, default=0.5)
    args = parser.parse_args(argv)

    worker_count = max(1, int(args.workers))
    if worker_count == 1:
        _run_single_worker(args.worker_id, args.once, args.poll_interval)
    else:
        _run_parallel_workers(args.worker_id, worker_count, args.once, args.poll_interval)


if __name__ == "__main__":
    main()
