"""Atomically re-embed every stored chunk with a new E5 checkpoint (e.g. after fine-tuning).

All vectors are recomputed and written inside ONE PostgreSQL transaction that holds a lock blocking
concurrent ingest writes, so the index never mixes two vector spaces. After commit, the shared
``EmbeddingEngine`` is reloaded in place so queries in this process use the same model.

    python -m scripts.reindex_embeddings --model models/multilingual-e5-small-finetuned

Afterwards set ``EMBEDDING_MODEL_PATH`` to the same path and restart the API and ingest worker.
"""

from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path

from sqlalchemy import text

from app.chunking import embedding_text_from_search_text
from app.db import DatabaseManager
from app.embeddings import EmbeddingEngine, format_pgvector
from app.security import enable_offline_network_guard

os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")


def reindex_active_chunks(db: DatabaseManager, model_path: Path, *, batch_size: int = 32) -> dict[str, int]:
    """Recompute ``document_chunks.embedding`` for every stored chunk in a single transaction.

    Inactive (superseded-version) chunks are re-embedded too: a version can be re-activated and
    must never resurface with vectors from the previous model.
    """
    engine = EmbeddingEngine(str(Path(model_path).resolve()))
    started = time.perf_counter()
    updated = active = batches = 0
    with enable_offline_network_guard():
        engine.embed_query("warmup")  # fail before taking the lock if the checkpoint is unusable
        # Owner session: a maintenance job spanning all tenants, not a user request.
        with db.owner_session() as s:
            s.execute(text("LOCK TABLE document_chunks IN SHARE ROW EXCLUSIVE MODE"))
            rows = s.execute(
                text("SELECT id, content, is_active FROM document_chunks ORDER BY document_id, version_id, id")
            ).all()
            for start in range(0, len(rows), batch_size):
                batch = rows[start:start + batch_size]
                vectors = engine.embed_passages([embedding_text_from_search_text(r.content) for r in batch])
                s.execute(
                    text("UPDATE document_chunks SET embedding = CAST(:emb AS vector) WHERE id = :id"),
                    [{"id": r.id, "emb": format_pgvector(v)} for r, v in zip(batch, vectors, strict=True)],
                )
                updated += len(batch)
                active += sum(1 for r in batch if r.is_active)
                batches += 1
        # Commit happened on context exit; only now switch the in-process query encoder.
    EmbeddingEngine.reload(str(Path(model_path).resolve()))
    return {
        "chunks_reindexed": updated,
        "active_chunks": active,
        "batches": batches,
        "elapsed_ms": int((time.perf_counter() - started) * 1000),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--batch-size", type=int, default=32)
    args = parser.parse_args()
    db = DatabaseManager()
    try:
        print(json.dumps(reindex_active_chunks(db, args.model, batch_size=args.batch_size), indent=2))
    finally:
        db.owner_engine.dispose()


if __name__ == "__main__":
    main()
