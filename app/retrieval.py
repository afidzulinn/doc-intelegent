"""RLS-scoped SQL for verified field lookup and hybrid document retrieval."""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any

from sqlalchemy import Row, text

from app.db import DatabaseManager
from app.embeddings import EmbeddingEngine, format_pgvector
from app.evidence import RetrievedChunk, content_tokens
from app.security import Principal


def lookup_verified_fields(
    db: DatabaseManager,
    principal: Principal,
    field_name: str,
    document_id: str | None,
) -> Sequence[Row[Any]]:
    with db.principal_session(principal) as s:
        params: dict[str, Any] = {"fn": field_name}
        doc_filter = ""
        if document_id:
            doc_filter = "AND ef.document_id = :did"
            params["did"] = document_id

        rows = s.execute(
            text(
                f"""
                SELECT
                  ef.id AS field_id,
                  ef.document_id,
                  d.filename,
                  d.doc_type,
                  d.current_version_num,
                  ef.field_name,
                  ef.field_value,
                  ef.status,
                  ef.page_num,
                  ef.bbox_json
                FROM extracted_fields ef
                JOIN documents d ON d.id = ef.document_id
                WHERE ef.is_active = true
                  AND ef.field_name = :fn
                  AND ef.field_value IS NOT NULL
                  AND ef.status = 'ditemukan'
                  AND d.status IN ('ready', 'needs_review')
                  {doc_filter}
                ORDER BY d.created_at DESC
                """
            ),
            params,
        ).all()
    return rows


def retrieve_chunks(
    db: DatabaseManager,
    embedder: EmbeddingEngine,
    principal: Principal,
    question: str,
    top_k: int = 5,
    document_id: str | None = None,
    retrieval_mode: str = "hybrid",  # 'keyword' | 'dense' | 'hybrid'
    force_exact_scan: bool = True,
) -> list[RetrievedChunk]:
    mode_norm = "keyword" if retrieval_mode == "fts" else retrieval_mode
    keywords = [re.sub(r"[^a-z0-9]", "", token) for token in sorted(content_tokens(question))]
    ts_query_str = " | ".join(filter(None, keywords))

    q_vec_str: str | None = None
    if mode_norm in ("dense", "hybrid"):
        q_vec = embedder.embed_query(question)
        q_vec_str = format_pgvector(q_vec)

    doc_clause = "AND c.document_id = :did" if document_id else ""
    base_params: dict[str, Any] = {"lim": max(top_k * 3, 10)}
    if document_id:
        base_params["did"] = document_id

    dense_rows: Sequence[Row[Any]] = []
    kw_rows: Sequence[Row[Any]] = []

    with db.principal_session(principal) as s:
        if mode_norm in ("dense", "hybrid") and q_vec_str is not None:
            d_params = dict(base_params, qvec=q_vec_str)
            # An arithmetic expression forces exact ranking without disabling relational indexes.
            distance = "(c.embedding <=> CAST(:qvec AS vector))"
            ordering = f"{distance} + 0, c.id" if force_exact_scan else distance
            dense_rows = s.execute(
                text(
                    f"""
                    SELECT
                      c.id, c.document_id, d.filename, d.current_version_num, c.page_num, c.section_title, c.content, c.bbox_json,
                      (1.0 - (c.embedding <=> CAST(:qvec AS vector))) AS sim
                    FROM document_chunks c
                    JOIN documents d ON d.id = c.document_id
                    WHERE c.is_active = true
                      AND c.embedding IS NOT NULL
                      AND d.status = 'ready'
                      {doc_clause}
                    ORDER BY {ordering}
                    LIMIT :lim
                    """
                ),
                d_params,
            ).all()

        if mode_norm in ("keyword", "hybrid") and ts_query_str:
            k_params = dict(base_params, tsq=ts_query_str)
            kw_rows = s.execute(
                text(
                    f"""
                    SELECT
                      c.id, c.document_id, d.filename, d.current_version_num, c.page_num, c.section_title, c.content, c.bbox_json,
                      ts_rank_cd(c.content_tsv, to_tsquery('simple', :tsq)) AS kw_rank
                    FROM document_chunks c
                    JOIN documents d ON d.id = c.document_id
                    WHERE c.is_active = true
                      AND d.status = 'ready'
                      AND c.content_tsv @@ to_tsquery('simple', :tsq)
                      {doc_clause}
                    ORDER BY kw_rank DESC, c.id
                    LIMIT :lim
                    """
                ),
                k_params,
            ).all()

    return _rank_chunks(dense_rows, kw_rows, mode_norm)[:top_k]


def _chunk_from_row(row: Row[Any]) -> RetrievedChunk:
    return RetrievedChunk(
        evidence_id=row.id,
        document_id=row.document_id,
        filename=row.filename,
        page_num=int(row.page_num),
        section_title=row.section_title or "",
        content=row.content,
        bbox=row.bbox_json,
        version_num=int(getattr(row, "current_version_num", 1) or 1),
    )


def _rank_chunks(
    dense_rows: Sequence[Row[Any]],
    keyword_rows: Sequence[Row[Any]],
    retrieval_mode: str,
) -> list[RetrievedChunk]:
    by_id: dict[str, RetrievedChunk] = {}
    rrf_k = 60.0

    for rank, row in enumerate(dense_rows, start=1):
        chunk = _chunk_from_row(row)
        chunk.dense_score = float(row.sim)
        chunk.fused_score = 1.0 / (rrf_k + rank)
        by_id[row.id] = chunk

    for rank, row in enumerate(keyword_rows, start=1):
        chunk = by_id.get(row.id)
        if chunk is None:
            chunk = by_id[row.id] = _chunk_from_row(row)
        chunk.keyword_score = float(row.kw_rank)
        chunk.fused_score += 1.15 / (rrf_k + rank)

    if retrieval_mode == "dense":
        return sorted(by_id.values(), key=lambda chunk: chunk.dense_score, reverse=True)
    if retrieval_mode == "keyword":
        return sorted(by_id.values(), key=lambda chunk: chunk.keyword_score, reverse=True)
    return sorted(by_id.values(), key=lambda chunk: (chunk.fused_score, chunk.dense_score), reverse=True)
