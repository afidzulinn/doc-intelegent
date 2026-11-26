"""Offline E5 fine-tuning on curated triplets and atomic re-indexing of stored chunk vectors."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Iterator

import numpy as np
import pytest
from sqlalchemy import text

from app.chunking import embedding_text_from_search_text
from app.config import settings
from app.db import DatabaseManager
from app.embeddings import EmbeddingEngine
from app.security import enable_offline_network_guard
from scripts.finetune_embeddings import finetune_e5_from_triplets, load_triplets
from scripts.reindex_embeddings import reindex_active_chunks

TRIPLETS = [
    {"query": "Berapa batas remediasi temuan kritikal kredit ekspor?",
     "positive": "Batas remediasi temuan kritikal kredit ekspor adalah 14 hari kerja.",
     "negative": "Komite kredit bersidang setiap hari Kamis."},
    {"query": "Berapa bulan siklus audit sertifikat ISO?",
     "positive": "Audit pengawasan sertifikat ISO 9001 dilakukan setiap 12 bulan.",
     "negative": "Sertifikat berlaku untuk lingkup ekspor produk perikanan."},
    {"query": "Dokumen apa yang wajib untuk KYC debitur UKM ekspor?",
     "positive": "KYC debitur UKM ekspor mewajibkan KTP pengurus, KK, NPWP, dan NIB.",
     "negative": "Laporan keuangan audit disampaikan setiap triwulan."},
]


@pytest.fixture(scope="module")
def finetuned_model(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, dict]:
    root = tmp_path_factory.mktemp("e5ft")
    data = root / "triplets.json"
    # Raw API export shape, as saved from POST /api/v1/datasets/export
    data.write_text(json.dumps({"format": "embedding_triplets", "count": 3, "records": TRIPLETS}), encoding="utf-8")
    report = finetune_e5_from_triplets(
        data, settings.embedding_model_path, root / "e5-finetuned",
        epochs=1, batch_size=3, learning_rate=1e-4, max_steps=1,
    )
    return root / "e5-finetuned", report


@pytest.fixture()
def isolated_shared_engine() -> Iterator[None]:
    original = EmbeddingEngine._shared_instance
    EmbeddingEngine._shared_instance = None
    try:
        yield
    finally:
        EmbeddingEngine._shared_instance = original


def test_load_triplets_accepts_jsonl_and_drops_invalid_rows(tmp_path: Path) -> None:
    path = tmp_path / "t.jsonl"
    path.write_text(
        "\n".join(json.dumps(r) for r in [*TRIPLETS[:2], {"query": "q", "positive": "same", "negative": "same"}, {"query": "q"}]),
        encoding="utf-8",
    )
    assert len(load_triplets(path)) == 2


def test_finetune_writes_valid_offline_checkpoint(finetuned_model: tuple[Path, dict]) -> None:
    out_dir, report = finetuned_model
    assert report["triplets"] == 3 and report["steps_per_epoch"] == 1 and report["device"] == "cpu"
    assert (out_dir / "config.json").is_file()
    assert (out_dir / "model.safetensors").is_file()
    assert not out_dir.with_name(out_dir.name + ".tmp").exists()

    with enable_offline_network_guard():
        base = EmbeddingEngine(str(settings.embedding_model_path.resolve())).embed_query(TRIPLETS[0]["query"])
        tuned = EmbeddingEngine(str(out_dir)).embed_query(TRIPLETS[0]["query"])
    assert len(tuned) == 384
    assert not np.allclose(base, tuned, atol=1e-7), "one training step must move the weights"


def _seed_chunks(pg_db: DatabaseManager) -> None:
    stale = "[" + ",".join(["0.05"] * 384) + "]"
    with pg_db.owner_session() as s:
        for did, tid in (("doc-a", "corp-a"), ("doc-b", "corp-b")):
            s.execute(text("""
                INSERT INTO documents (id, tenant_id, owner_id, filename, mime_type, doc_type, sensitivity, status, active_version_id)
                VALUES (:id, :tid, 'admin', 'sop.pdf', 'application/pdf', 'policy', 'confidential', 'ready', :vid)
            """), {"id": did, "tid": tid, "vid": f"{did}-v2"})
        rows = [
            ("a-v2-0", "doc-a", "doc-a-v2", "corp-a", True, "Remediasi\nBatas remediasi temuan kritikal adalah 14 hari kerja."),
            ("a-v1-0", "doc-a", "doc-a-v1", "corp-a", False, "Remediasi\nBatas remediasi lama adalah 30 hari."),
            ("b-v2-0", "doc-b", "doc-b-v2", "corp-b", True, "KYC\nKYC debitur memerlukan KTP dan NIB."),
        ]
        for cid, did, vid, tid, active, content in rows:
            s.execute(text("""
                INSERT INTO document_chunks (id, document_id, version_id, tenant_id, is_active, page_num, chunk_index, content, embedding)
                VALUES (:id, :did, :vid, :tid, :act, 1, 0, :content, CAST(:emb AS vector))
            """), {"id": cid, "did": did, "vid": vid, "tid": tid, "act": active, "content": content, "emb": stale})


def test_reindex_rewrites_all_tenants_vectors_and_reloads_shared_engine(
    pg_db: DatabaseManager, finetuned_model: tuple[Path, dict], isolated_shared_engine: None,
) -> None:
    out_dir, _ = finetuned_model
    _seed_chunks(pg_db)
    holder = EmbeddingEngine.shared()  # e.g. a running SearchAndRAGService's embedder
    assert holder.model_path != str(out_dir.resolve())

    stats = reindex_active_chunks(pg_db, out_dir, batch_size=2)
    assert stats["chunks_reindexed"] == 3 and stats["active_chunks"] == 2 and stats["batches"] == 2

    with pg_db.owner_session() as s:
        stored = {r.id: (r.content, json.loads(r.emb)) for r in s.execute(
            text("SELECT id, content, embedding::text AS emb FROM document_chunks ORDER BY id")
        )}
    with enable_offline_network_guard():
        expected = EmbeddingEngine(str(out_dir.resolve())).embed_passages(
            [embedding_text_from_search_text(content) for content, _ in stored.values()]
        )
    for (cid, (_, vec)), want in zip(stored.items(), expected, strict=True):
        assert np.allclose(vec, want, atol=1e-5), cid

    # The very same object other services hold now encodes queries with the fine-tuned model.
    assert EmbeddingEngine.shared() is holder
    assert holder.model_path == str(out_dir.resolve()) and holder._model is None


def test_reindex_with_unusable_checkpoint_leaves_vectors_untouched(
    pg_db: DatabaseManager, tmp_path: Path, isolated_shared_engine: None,
) -> None:
    _seed_chunks(pg_db)
    with pytest.raises(Exception):
        reindex_active_chunks(pg_db, tmp_path / "missing-model")
    with pg_db.owner_session() as s:
        first = s.execute(text("SELECT embedding::text FROM document_chunks LIMIT 1")).scalar_one()
    assert json.loads(first)[0] == pytest.approx(0.05)
    assert EmbeddingEngine.shared().model_path == str(settings.embedding_model_path.resolve())
