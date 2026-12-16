"""Transactional local delivery queue. Consumers receive references to approved versions only."""
from __future__ import annotations

import json
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.workflow.manager import Outcome


def dispatch(session: Session, tenant: str, document_id: str, version_id: str, outcome: Outcome) -> None:
    if outcome.summary is None:
        return
    ready = outcome.document.status == "ready"
    session.execute(text("""
        INSERT INTO workflow_runs (tenant_id, document_id, version_id, summary, queue, resolution, dispatched_at)
        VALUES (:tenant, :doc, :version, CAST(:summary AS jsonb), :queue, :resolution,
                CASE WHEN :ready THEN now() END)
    """), {"tenant": tenant, "doc": document_id, "version": version_id,
           "summary": json.dumps(outcome.summary), "queue": outcome.summary["queue"],
           "resolution": "automatic" if ready else "pending", "ready": ready})


def hold_after_review(session: Session, document_id: str) -> bool:
    """A correction invalidates a previous handoff until a reviewer releases the corrected version."""
    version = session.scalar(text("""
        UPDATE workflow_runs w SET resolution = 'pending', reviewed_by = NULL, dispatched_at = NULL
        FROM documents d WHERE d.id = :doc AND d.id = w.document_id AND d.active_version_id = w.version_id
        RETURNING w.version_id
    """), {"doc": document_id})
    if version:
        set_status(session, document_id, version, "needs_review")
    return bool(version)


def set_status(session: Session, doc: str, version: str, status: str) -> None:
    session.execute(text("""
        UPDATE documents SET status = :status, updated_at = now()
        WHERE id = :doc AND active_version_id = :version
    """), {"status": status, "doc": doc, "version": version})
    session.execute(text("UPDATE document_versions SET status=:status WHERE id=:version"),
                    {"status": status, "version": version})


def blockers(session: Session, row) -> list[str]:
    issues = []
    if row.current_version_num != row.version_num or row.status not in ("ready", "needs_review"):
        issues.append("version_changed")
    if row.doc_type == "unrecognized":
        issues.append("unrecognized")
    if row.doc_type != row.summary["kind"]:
        issues.append("classification_changed")
    if "empty_page" in row.summary["reasons"]:
        issues.append("empty_page")
    if "required_labels" in row.summary["reasons"]:
        issues.append("required_labels")
    params = {"vid": row.version_id}
    if session.scalar(text("""
        SELECT EXISTS (SELECT 1 FROM review_history WHERE version_id=:vid AND target_type='agent_run'
                        AND reason IN ('reject','unreadable','request_copy'))
    """), params):
        issues.append("source_rejected")
    fields = session.execute(text("""
        SELECT field_name, status, field_value IS NOT NULL AND length(trim(field_value)) > 0 AS present
        FROM extracted_fields WHERE version_id=:vid AND is_active
    """), params).all()
    required = {"ktp": {"nik"}, "npwp": {"nomor_npwp", "nama_wajib_pajak"},
                "sertifikat": {"nomor_sertifikat"}}.get(row.doc_type, set())
    if required - {x.field_name for x in fields if x.present and x.status == "ditemukan"}:
        issues.append("required_field")
    if any(x.status == "perlu_verifikasi" for x in fields):
        issues.append("unverified")
    members = session.execute(text("""
        SELECT status, row_valid FROM kk_members WHERE version_id=:vid AND is_active
    """), params).all()
    if (row.doc_type == "kk" and not members) or any(not m.row_valid or m.status == "perlu_verifikasi" for m in members):
        issues.append("invalid_row")
    return issues


def find(session: Session, document_id: str, *, lock: bool = False):
    return session.execute(text("""
        SELECT w.version_id, w.summary, w.queue, w.resolution, w.dispatched_at,
               d.doc_type, d.sensitivity, d.status, d.current_version_num, v.version_num
        FROM documents d JOIN workflow_runs w ON w.version_id = d.active_version_id AND w.document_id = d.id
        JOIN document_versions v ON v.id = w.version_id
        WHERE d.id = :doc
    """ + (" FOR UPDATE OF d, w" if lock else "")), {"doc": document_id}).one_or_none()


def describe(session: Session, row) -> dict:
    return {"version_id": row.version_id, "resolution": row.resolution,
            "status": row.status, "dispatched_at": row.dispatched_at,
            "blockers": blockers(session, row) if row.resolution == "pending" else [],
            **row.summary}


def approve(session: Session, document_id: str, version_id: str, actor: str) -> None:
    session.execute(text("""
        UPDATE workflow_runs SET resolution='reviewed', reviewed_by=:actor, dispatched_at=now()
        WHERE version_id=:vid AND resolution='pending'
    """), {"actor": actor, "vid": version_id})
    set_status(session, document_id, version_id, "ready")


def outbox(session: Session, queue: str | None, limit: int, offset: int) -> list[dict]:
    rows = session.execute(text("""
        SELECT w.document_id, w.version_id, w.queue, w.dispatched_at, w.resolution, d.doc_type
        FROM workflow_runs w JOIN documents d ON w.version_id = d.active_version_id
        JOIN document_versions v ON v.id=w.version_id AND v.version_num=d.current_version_num
        WHERE w.dispatched_at IS NOT NULL AND d.status='ready' AND v.status='ready'
          AND (CAST(:queue AS text) IS NULL OR w.queue=:queue)
        ORDER BY w.dispatched_at DESC, w.version_id LIMIT :limit OFFSET :offset
    """), {"queue": queue, "limit": limit, "offset": offset}).mappings().all()
    return [dict(r) for r in rows]
