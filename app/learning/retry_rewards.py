"""First-action feedback for offline comparison. No document value enters the event or report."""
from __future__ import annotations

import json
import uuid
from collections import defaultdict
from typing import get_args

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.agentic.contracts import POLICY, RetryField
from app.agentic.field_retry import validated
from app.agentic.persistence import evidence
from app.field_quality import beta_lower_bound_95
from app.security import EncryptedFileStore, Principal


def record_retry(session: Session, store: EncryptedFileStore, actor: Principal, document: str, row,
                 label: dict, value: str | None) -> None:
    """Compare a reviewed value to the first regional action, excluding later conditional retries."""
    if (label["label_version"] != 1 or label["split"] != "train" or row.field_name not in get_args(RetryField)
            or not value or not actor.allow_unmasked_nik or not actor.allow_sensitive_pii
            or not actor.allow_confidential or not actor.has_permission("doc:read")):
        return
    run = session.execute(text("""
        SELECT a.id, a.summary, a.encrypted_candidates FROM agent_runs a
        JOIN documents d ON d.id=a.document_id AND d.active_version_id=a.version_id AND d.tenant_id=a.tenant_id
        WHERE a.version_id=:version AND a.document_id=:doc AND a.tenant_id=:tenant AND NOT d.is_demo_data
          AND a.summary->>'mode' IN ('assisted','active') AND a.summary->>'policy_version'=:policy
          AND jsonb_array_length(a.summary->'history') > 0
    """), {"tenant": actor.tenant_id, "doc": document, "version": row.version_id, "policy": POLICY}).one_or_none()
    if not run:
        return
    step = next((s for s in run.summary["history"] if s["plan"].get("field") == row.field_name), None)
    if not step or step["plan"]["page"] != row.page_num:
        return
    plan = step["plan"]
    if plan["action"] not in {"region_pad", "region_contrast"}:
        return
    reviewed = value.strip() if row.field_name == "nik" else validated(row.field_name, value)
    if not reviewed:
        return
    if step["outcome"] == "recovered":
        options = [c.normalized for c in evidence(store, run.id, run.encrypted_candidates)
                   if c.source == "region" and c.attempt == step["iteration"] and c.page == row.page_num
                   and c.field_name == row.field_name and c.status == "requires_review"]
        if len(options) != 1:
            return
        matched = options[0] == reviewed
    elif step["outcome"] == "confirmed":
        matched = validated(row.field_name, row.field_value) == reviewed
    elif step["outcome"] == "no_gain":
        matched = False
    else:
        return  # Conflict, missing reader or interruption is not a supervised outcome.
    page = next(p for p in run.summary["pages"] if p["page"] == row.page_num)
    event = {"label_id": label["id"], "action": plan["action"], "policy": POLICY, "engine": page["engine"],
             "low_contrast": "low_contrast" in page["problems"], "matched": matched}
    session.execute(text("""
        INSERT INTO audit_events (id, actor_id, action, document_id, tenant_id, metadata_safe_json, created_at)
        VALUES (:id, :actor, 'agent.retry_review', :doc, :tenant, CAST(:event AS jsonb), now())
    """), {"id": str(uuid.uuid4()), "actor": actor.user_id, "doc": document,
           "tenant": actor.tenant_id, "event": json.dumps(event)})


def compare_actions(rows) -> dict:
    """Conservative offline ranking, with no live exploration or policy activation."""
    groups = defaultdict(list)
    for row in rows:
        n, matches = row["observations"], row["matches"]
        lower = beta_lower_bound_95(matches, n - matches)
        groups[(row["kind"], row["field"], row["engine"], row["low_contrast"])].append({
            "action": row["action"], "observations": n, "matches": matches, "lower_bound": lower,
        })
    contexts = []
    for (kind, field, engine, contrast), actions in sorted(groups.items()):
        ranked = sorted(actions, key=lambda a: (-a["lower_bound"], a["action"]))
        # Only nominate a candidate for a paired experiment, never infer a causal improvement.
        candidate = None
        if len(ranked) > 1:
            first, other = ranked[:2]
            upper = 1 - beta_lower_bound_95(other["observations"] - other["matches"], other["matches"])
            if first["lower_bound"] > upper:
                candidate = first["action"]
        contexts.append({"kind": kind, "field": field, "engine": engine, "low_contrast": contrast,
                         "actions": ranked, "candidate_for_test": candidate})
    return {"policy": POLICY, "status": "offline_only" if any(c["candidate_for_test"] for c in contexts)
            else "insufficient_data", "contexts": contexts}


def retry_report(session: Session) -> dict:
    rows = session.execute(text("""
        SELECT t.doc_type AS kind, t.field_name AS field, e.metadata_safe_json->>'engine' AS engine,
               (e.metadata_safe_json->>'low_contrast')::boolean AS low_contrast,
               e.metadata_safe_json->>'action' AS action, count(*) AS observations,
               count(*) FILTER (WHERE e.metadata_safe_json->>'matched'='true') AS matches
        FROM audit_events e
        JOIN training_labels t ON t.id=e.metadata_safe_json->>'label_id'
            AND t.tenant_id=e.tenant_id AND t.document_id=e.document_id
        JOIN documents d ON d.id=t.document_id AND d.tenant_id=t.tenant_id AND d.active_version_id=t.version_id
        JOIN workflow_runs w ON w.version_id=t.version_id AND w.tenant_id=t.tenant_id AND w.document_id=t.document_id
        WHERE e.action='agent.retry_review' AND e.metadata_safe_json->>'policy'=:policy
          AND t.label_version=1 AND t.split='train' AND t.target_type='field'
          AND d.status='ready' AND NOT d.is_demo_data AND w.resolution='reviewed' AND w.reviewed_by IS NOT NULL
          AND NOT EXISTS (SELECT 1 FROM training_labels later WHERE later.tenant_id=t.tenant_id
              AND later.target_id=t.target_id AND later.label_version>1)
        GROUP BY 1,2,3,4,5
    """), {"policy": POLICY}).mappings()
    return compare_actions(rows)
