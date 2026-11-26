"""Eximbank synthetic corpus balance and N-document scaling benchmark invariants."""

from __future__ import annotations

import contextlib
from pathlib import Path

import pytest

from app.db import DatabaseManager
from app.eximbank_cases import WORKSPACES, build_eximbank_corpus
from app.security import EncryptedFileStore
from scripts.benchmark import compare_scale


def test_corpus_is_balanced_labeled_and_deterministic() -> None:
    workload = build_eximbank_corpus(12, scan_ratio=0.0)
    assert workload.count_by("use_case") == {"UC-1": 4, "UC-2": 4, "UC-3": 4}
    assert workload.count_by("workspace") == {WORKSPACES[0]: 6, WORKSPACES[1]: 6}
    assert not any(d.scanned for d in workload.documents)
    for uc in ("UC-1", "UC-2", "UC-3"):
        assert {d.workspace for d in workload.documents if d.use_case == uc} == set(WORKSPACES)

    doc_keys = {d.key for d in workload.documents}
    assert all(q.doc_key in doc_keys and q.ground_truth and q.question for q in workload.queries)
    kinds = {q.kind for q in workload.queries}
    assert kinds == {"structured", "unstructured"}
    sop_queries = [q for q in workload.queries if q.use_case == "UC-3"]
    assert sop_queries and all(q.canary for q in sop_queries)
    # Unique codes keep every question answerable by exactly one document
    assert len({q.question for q in workload.queries if q.kind == "unstructured"}) == len(
        [q for q in workload.queries if q.kind == "unstructured"]
    )

    again = build_eximbank_corpus(12, scan_ratio=0.0)
    assert [q.question for q in again.queries] == [q.question for q in workload.queries]

    scans = build_eximbank_corpus(40, scan_ratio=0.5)
    assert 10 <= sum(d.scanned for d in scans.documents) <= 30
    assert any(d.mime_type == "image/png" for d in scans.documents)  # KTP photos route through OCR

    with pytest.raises(ValueError):
        build_eximbank_corpus(0)


def test_scale_benchmark_grows_storage_keeps_recall_and_never_leaks(pg_db: DatabaseManager, tmp_path: Path) -> None:
    runs = iter(range(10))

    @contextlib.contextmanager
    def fresh_db():
        pg_db.truncate_all_for_test()
        yield pg_db, EncryptedFileStore(tmp_path / f"store-{next(runs)}")

    report = compare_scale([6, 12], scan_ratio=0.0, db_factory=fresh_db)
    small, large = report["results"]
    assert (small["n"], large["n"]) == (6, 12)
    for row in (small, large):
        assert row["documents_failed"] == 0
        assert row["recall_at_5"] >= 0.8, row
        assert row["structured"]["accuracy"] >= 0.8, row
        assert row["cross_division_canary_leaks"] == 0
        assert row["sql_lookup_p95_ms"] is not None and row["hybrid_retrieval_p95_ms"] is not None
        assert row["pages_per_min_digital"] and row["pages_per_min_scan_ocr"] is None
        assert row["peak_rss_mib"] > 0
    assert large["pgvector_bytes"] > small["pgvector_bytes"] > 0
    assert large["embed_tokens_total"] > small["embed_tokens_total"]
    assert report["devices"]["ocr"].startswith("cpu") and report["devices"]["embedding"].startswith("cpu")
