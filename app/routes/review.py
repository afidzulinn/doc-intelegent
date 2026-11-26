"""Review of extracted fields, family members and document classification."""

from __future__ import annotations

import json
import uuid
from typing import Any

from fastapi import APIRouter, HTTPException
from sqlalchemy import text
from sqlalchemy.orm import Session

from app import api_reference
from app.routes.auth import CurrentPrincipal, require_perm
from app.routes.dependencies import Database
from app.routes.schemas import ReviewPatchRequest
from app.security import Principal, mask_nik

router = APIRouter()


@router.patch("/{document_id}/review", **api_reference.REVIEW)
def review_document_field(
    db_mgr: Database,
    document_id: str,
    req: ReviewPatchRequest,
    principal: CurrentPrincipal,
) -> dict[str, Any]:
    require_perm(principal, "doc:review")

    with db_mgr.principal_session(principal) as s:
        doc = s.execute(
            text("SELECT id, active_version_id FROM documents WHERE id = :did FOR UPDATE"),
            {"did": document_id},
        ).one_or_none()
        if doc is None:
            raise HTTPException(status_code=404, detail="Dokumen tidak ditemukan atau akses ditolak")

        if req.target_type == "field":
            result = _review_field(s, document_id, req, principal)
        elif req.target_type == "doc_type":
            result = _review_doc_type(s, document_id, req.new_value)
        else:
            result = _review_member(s, document_id, req.target_id, principal.user_id)

    db_mgr.record_audit_event(
        actor_id=principal.user_id,
        action="document.review",
        tenant_id=principal.tenant_id,
        document_id=document_id,
        metadata={"target_type": req.target_type, "target_id": req.target_id},
    )
    return result

def _review_field(
    s: Session,
    document_id: str,
    req: ReviewPatchRequest,
    principal: Principal,
) -> dict[str, Any]:
    row = s.execute(
        text(
            """
            SELECT id, version_id, field_name, field_value, page_num, bbox_json
            FROM extracted_fields
            WHERE id = :tid AND document_id = :did
            """
        ),
        {"tid": req.target_id, "did": document_id},
    ).one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Field tidak ditemukan")

    s.execute(
        text(
            """
            UPDATE extracted_fields
            SET field_value = :nv,
                status = 'ditemukan',
                confidence = 1.0,
                reviewed_by = :uid,
                reviewed_at = now()
            WHERE id = :tid
            """
        ),
        {"nv": str(req.new_value), "uid": principal.user_id, "tid": req.target_id},
    )
    s.execute(
        text(
            """
            INSERT INTO review_history
              (id, document_id, version_id, tenant_id, target_type, target_id, field_name, old_value, new_value, reviewer_id, reason, page_num, bbox_json)
            VALUES
              (:id, :did, :vid, :tid_tenant, 'field', :tid, :fname, :ov, :nv, :uid, :reason, :pnum, CAST(:bbox AS jsonb))
            """
        ),
        {
            "id": str(uuid.uuid4()),
            "did": document_id,
            "vid": row.version_id,
            "tid_tenant": principal.tenant_id,
            "tid": req.target_id,
            "fname": row.field_name,
            "ov": mask_nik(row.field_value, allow_unmasked=False) if row.field_name == "nik" else row.field_value,
            "nv": mask_nik(req.new_value, allow_unmasked=False) if row.field_name == "nik" else req.new_value,
            "uid": principal.user_id,
            "reason": req.reason,
            "pnum": row.page_num,
            "bbox": json.dumps(row.bbox_json) if row.bbox_json is not None else "null",
        },
    )

    # Mark document ready if no remaining fields/rows require verification
    rem_verify = s.execute(
        text(
            """
            SELECT
              (SELECT count(*) FROM extracted_fields WHERE document_id = :did AND is_active = true AND status = 'perlu_verifikasi')
              + (SELECT count(*) FROM kk_members WHERE document_id = :did AND is_active = true AND status = 'perlu_verifikasi')
            """
        ),
        {"did": document_id},
    ).scalar_one()
    if int(rem_verify) == 0:
        s.execute(
            text("UPDATE documents SET status = 'ready', updated_at = now() WHERE id = :did AND doc_type != 'unrecognized'"),
            {"did": document_id},
        )

    out_val = (
        mask_nik(str(req.new_value), allow_unmasked=principal.allow_unmasked_nik)
        if row.field_name == "nik"
        else str(req.new_value)
    )
    return {
        "id": row.id,
        "field_name": row.field_name,
        "field_value": out_val,
        "status": "ditemukan",
        "page_num": row.page_num,
        "bbox": row.bbox_json,
        "reviewed_by": principal.user_id,
    }


def _review_doc_type(s: Session, document_id: str, doc_type: str) -> dict[str, Any]:
    if doc_type not in {"ktp", "kk", "sertifikat", "dokumen_umum"}:
        raise HTTPException(status_code=422, detail="Jenis dokumen tidak didukung")
    s.execute(
        text("""
            UPDATE documents
            SET doc_type = :nv,
                sensitivity = CASE
                    WHEN :nv IN ('ktp', 'kk') AND sensitivity = 'general' THEN 'sensitive_pii'
                    ELSE sensitivity
                END,
                status = 'ready', updated_at = now()
            WHERE id = :did
        """),
        {"nv": doc_type, "did": document_id},
    )
    return {"document_id": document_id, "doc_type": doc_type, "status": "ready"}


def _review_member(s: Session, document_id: str, member_id: str, reviewer_id: str) -> dict[str, Any]:
    s.execute(
        text(
            """
            UPDATE kk_members
            SET status = 'ditemukan', row_valid = true, reviewed_by = :uid, reviewed_at = now()
            WHERE id = :tid AND document_id = :did
            """
        ),
        {"uid": reviewer_id, "tid": member_id, "did": document_id},
    )
    return {"id": member_id, "status": "ditemukan", "reviewed_by": reviewer_id}
