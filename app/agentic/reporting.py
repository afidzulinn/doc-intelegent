"""Tenant-scoped queries. RLS restricts these rows to visible active document versions."""

from typing import Literal

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.agentic.persistence import evidence
from app.learning.retry_rewards import retry_report
from app.security import EncryptedFileStore, Principal


def conflict_source(session: Session, store: EncryptedFileStore, document_id: str, version: str,
                    name: str, value: str) -> tuple[int, list[float]]:
    """Resolve only a sealed choice for this field on the locked, active version."""
    row = session.execute(text("""
        SELECT id, encrypted_candidates FROM agent_runs
        WHERE document_id=:doc AND version_id=:version
    """), {"doc": document_id, "version": version}).one_or_none()
    if row:
        for candidate in evidence(store, row.id, row.encrypted_candidates):
            if (candidate.field_name == name and candidate.status == "conflicting"
                    and candidate.source == "structured" and candidate.raw == value and candidate.bbox):
                return candidate.page, candidate.bbox
    raise HTTPException(422, "Pilih salah satu nilai yang berbeda atau tandai area yang benar di halaman.")


def document_run(session: Session, document_id: str) -> dict:
    row = session.execute(text("""
        SELECT a.summary, d.status, a.encrypted_candidates IS NOT NULL AS has_candidates,
            (SELECT h.reason FROM review_history h WHERE h.target_id = a.id
             AND h.target_type = 'agent_run' ORDER BY h.created_at DESC LIMIT 1) AS disposition
        FROM documents d LEFT JOIN agent_runs a ON a.version_id = d.active_version_id
        WHERE d.id = :id
    """), {"id": document_id}).one_or_none()
    if row is None:
        raise HTTPException(404, "Dokumen tidak ditemukan")
    if not row.summary:
        return {"runs": []}
    return {"runs": [{**row.summary, "document_status": row.status, "has_candidates": row.has_candidates,
                      "disposition": row.disposition}]}


def candidates(session: Session, store: EncryptedFileStore, run_id: str) -> tuple[str, list[dict]]:
    row = session.execute(text("""
        SELECT document_id, encrypted_candidates FROM agent_runs WHERE id = :id
    """), {"id": run_id}).one_or_none()
    if not row or not row.encrypted_candidates:
        raise HTTPException(404, "Kandidat tidak ditemukan")
    return row.document_id, [c.model_dump() for c in evidence(store, run_id, row.encrypted_candidates)]


Disposition = Literal["reject", "unreadable", "request_copy"]


def review_run(session: Session, principal: Principal, run_id: str, action: Disposition) -> dict:
    row = session.execute(text("""
        SELECT a.document_id, a.version_id, a.summary->>'mode' AS mode, d.status
        FROM agent_runs a JOIN documents d ON d.active_version_id = a.version_id
        WHERE a.id = :id FOR UPDATE OF d
    """), {"id": run_id}).one_or_none()
    if not row:
        raise HTTPException(404, "Proses tidak ditemukan")
    if row.mode == "shadow" or row.status not in ("needs_review", "ready"):
        raise HTTPException(409, "Versi ini tidak dapat ditinjau")
    session.execute(text("""
        INSERT INTO review_history
          (id, document_id, version_id, tenant_id, target_type, target_id, field_name, reviewer_id, reason)
        VALUES (gen_random_uuid()::text, :doc, :version, :tenant, 'agent_run', :run, 'document', :actor, :action)
    """), {"doc": row.document_id, "version": row.version_id, "tenant": principal.tenant_id,
           "run": run_id, "actor": principal.user_id, "action": action})
    session.execute(text("UPDATE documents SET status = 'needs_review', updated_at = now() WHERE id = :id"),
                    {"id": row.document_id})
    from app.workflow.actions import hold_after_review
    hold_after_review(session, row.document_id)
    return {"disposition": action, "document_status": "needs_review"}


def performance(session: Session) -> dict:
    # Aggregate before transport. Never fetch document text, names or candidate values.
    rows = session.execute(text("""
        SELECT summary->>'mode' AS mode, summary->>'policy_version' AS policy,
            summary->>'language' AS language, count(*) AS documents,
            count(*) FILTER (WHERE (summary#>>'{decision,review_required}')::boolean) AS review,
            count(*) FILTER (WHERE jsonb_array_length(summary->'history') > 0) AS attempted,
            sum((summary#>>'{decision,recovered}')::int) AS recovered,
            percentile_cont(0.95) WITHIN GROUP
              (ORDER BY (summary#>>'{decision,duration_ms}')::float) AS p95_ms
        FROM agent_runs GROUP BY 1,2,3 ORDER BY 1,2,3
    """)).mappings().all()
    actions = session.execute(text("""
        SELECT summary->>'mode' AS mode, step#>>'{plan,action}' AS action, count(*) AS attempts,
               count(*) FILTER (WHERE step->>'outcome' = 'recovered') AS recovered,
               avg((step#>>'{plan,area_ratio}')::float) AS mean_area_ratio
        FROM agent_runs CROSS JOIN LATERAL jsonb_array_elements(summary->'history') step
        GROUP BY 1,2 ORDER BY 1,2
    """)).mappings().all()
    engines = session.execute(text("""
        SELECT page->>'engine' AS engine, count(*) AS pages FROM agent_runs
        CROSS JOIN LATERAL jsonb_array_elements(summary->'pages') page GROUP BY 1 ORDER BY 1
    """)).mappings().all()
    return {"groups": [dict(r) for r in rows], "actions": [dict(r) for r in actions],
            "engines": [dict(r) for r in engines], "feedback": retry_report(session)}


def cancel_job(session: Session, principal: Principal, job_id: str) -> dict:
    row = session.execute(text("""
        SELECT j.status, j.version_id, j.document_id, v.published_at, v.version_num, d.current_version_num
        FROM ingest_jobs j JOIN document_versions v ON v.id = j.version_id AND v.tenant_id = j.tenant_id
        JOIN documents d ON d.id = j.document_id AND d.id = v.document_id
        WHERE j.id = :id AND j.tenant_id = :tenant AND d.owner_id = :actor FOR UPDATE OF j, d, v
    """), {"id": job_id, "tenant": principal.tenant_id, "actor": principal.user_id}).one_or_none()
    if not row:
        raise HTTPException(404, "Pekerjaan tidak ditemukan")
    if row.status == "cancelled":
        return {"status": "cancelled"}
    if row.published_at or row.status not in ("queued", "processing"):
        raise HTTPException(409, "Pekerjaan sudah berakhir")
    session.execute(text("UPDATE ingest_jobs SET status = 'cancelled', completed_at = now() WHERE id = :id"),
                    {"id": job_id})
    session.execute(text("UPDATE document_versions SET status = 'cancelled' WHERE id = :id"), {"id": row.version_id})
    if row.version_num == row.current_version_num:
        session.execute(text("""
            UPDATE documents d SET status = COALESCE(
                (SELECT v.status FROM document_versions v WHERE v.id = d.active_version_id), 'cancelled'),
                updated_at = now() WHERE d.id = :id
        """), {"id": row.document_id})
    return {"status": "cancelled"}
