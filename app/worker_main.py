"""Standalone CLI entrypoint for the isolated Document Intelligence ingest worker."""

from __future__ import annotations

import argparse
import time

from app.config import settings
from app.db import DatabaseManager
from app.ingest_worker import IngestWorker
from app.security import EncryptedFileStore, get_safe_logger

logger = get_safe_logger("docintel.worker_main")


def main() -> None:
    parser = argparse.ArgumentParser(description="Run isolated Document Intelligence ingest worker.")
    parser.add_argument("--worker-id", default="worker-local-1")
    parser.add_argument("--once", action="store_true", help="Drain current queue once and exit")
    parser.add_argument("--poll-interval", type=float, default=0.5)
    args = parser.parse_args()

    db = DatabaseManager()
    db.run_migrations_and_bootstrap()
    store = EncryptedFileStore(settings.private_storage_dir)
    worker = IngestWorker(db=db, store=store, worker_id=args.worker_id)

    logger.info("Starting isolated ingest worker_id=%s offline_mode=%s", args.worker_id, settings.offline_mode)
    while True:
        did_work = worker.process_next_job()
        if not did_work:
            if args.once:
                break
            time.sleep(args.poll_interval)


if __name__ == "__main__":
    main()
