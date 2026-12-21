"""Review of extracted fields, family members and document classification."""

from __future__ import annotations

import json
import re
import uuid
from typing import Any

from fastapi import APIRouter, BackgroundTasks, HTTPException
from sqlalchemy import text
from sqlalchemy.orm import Session

from app import api_reference
from app.doc_catalog import CATALOG, PERSONAL_TYPES
from app.field_quality import values_differ
from app.ml_loop import record_training_label
from app.routes.auth import CurrentPrincipal, require_perm
from app.region_teaching import learn_from_correction
from app.routes.dependencies import Database, FileStore
from app.routes.schemas import ReviewPatchRequest
from app.security import EncryptedFileStore, Principal, mask_nik, mask_sensitive_field
from app.workflow.actions import hold_after_review

router = APIRouter()

_PURE_NIK_RE = re.compile(r"^\d{16}$")


def _check_reviewed_identifier(s: Session, version_id: str, value: str | None) -> None:
    from app.agentic.observation import nik_problem

    if nik_problem(value, None) and s.scalar(text("""
        SELECT EXISTS (SELECT 1 FROM agent_runs WHERE version_id = :vid
                       AND summary->>'mode' IN ('active', 'assisted'))
    """), {"vid": version_id}):
        raise HTTPException(422, "Periksa kembali 16 digit NIK pada dokumen sumber")


def _mark_ready_if_verification_complete(s: Session, document_id: str) -> None:
    if hold_after_review(s, document_id):
        return
    rem_verify = s.execute(
        text(
            """
            SELECT
              (SELECT count(*) FROM extracted_fields WHERE document_id = :did AND is_active = true AND status = 'perlu_verifikasi')
              + (SELECT count(*) FROM kk_members WHERE document_id = :did AND is_active = true AND status = 'perlu_verifikasi')
              + (SELECT count(*) FROM review_history h JOIN documents d
                    ON d.id = h.document_id AND d.active_version_id = h.version_id
                 WHERE d.id = :did AND h.target_type = 'agent_run'
                   AND h.reason IN ('reject', 'unreadable', 'request_copy'))
            """
        ),
        {"did": document_id},
    ).scalar_one()
    if int(rem_verify) == 0:
        s.execute(
            text("UPDATE documents SET status = 'ready', updated_at = now() WHERE id = :did AND doc_type != 'unrecognized'"),
            {"did": document_id},
        )


def _snapshot_document_type(s: Session, document_id: str) -> str:
    row = s.execute(
        text(
            """
            SELECT
              CASE WHEN d.doc_type = 'sertifikat' THEN 'sertifikat:' || COALESCE(
                (SELECT t.field_value FROM extracted_fields t
                 WHERE t.document_id = d.id AND t.is_active AND t.field_name = 'tipe_sertifikat' LIMIT 1),
                'umum')
              ELSE d.doc_type END AS doc_type_key
            FROM documents d
            WHERE d.id = :did
            """
        ),
        {"did": document_id},
    ).one()
    return str(row.doc_type_key)


def lock_review_version(session: Session, document_id: str, expected: str | None = None) -> None:
    """A replacement upload may have superseded the evidence opened by the reviewer."""
    row = session.execute(text("""
        SELECT d.active_version_id, d.status, d.current_version_num, v.version_num
        FROM documents d LEFT JOIN document_versions v ON v.id=d.active_version_id
        WHERE d.id=:doc FOR UPDATE OF d
    """), {"doc": document_id}).one_or_none()
    if not row:
        raise HTTPException(404, "Dokumen tidak ditemukan atau akses ditolak")
    if (row.current_version_num != row.version_num or row.status not in {"ready", "needs_review"}
            or (expected is not None and expected != row.active_version_id)):
        raise HTTPException(409, "Versi dokumen berubah. Periksa hasil pemrosesan terbaru.")


@router.patch("/{document_id}/review", **api_reference.REVIEW)
def review_document_field(
    db_mgr: Database,
    file_store: FileStore,
    background: BackgroundTasks,
    document_id: str,
    req: ReviewPatchRequest,
    principal: CurrentPrincipal,
) -> dict[str, Any]:
    require_perm(principal, "doc:review")
    if req.mark_missing and (req.target_type != "field" or req.new_value != ""):
        raise HTTPException(422, "Penolakan isian hanya berlaku untuk kolom opsional tanpa nilai baru.")

    with db_mgr.principal_session(principal) as s:
        lock_review_version(s, document_id)
        if req.target_type == "field":
            result = apply_field_review(s, document_id, req, principal, file_store)
        elif req.target_type == "doc_type":
            result = _review_doc_type(s, document_id, req.new_value)
        else:
            result = _review_member(s, document_id, req, principal)

    db_mgr.record_audit_event(
        actor_id=principal.user_id,
        action="document.review",
        tenant_id=principal.tenant_id,
        document_id=document_id,
        metadata={
            "target_type": req.target_type,
            "target_id": req.target_id,
            "is_audit_sample": req.is_audit_sample,
        },
    )
    if req.target_type == "field":
        # Find the corrected value on the page and remember its place, after the response is sent
        background.add_task(learn_from_correction, db_mgr, file_store, principal, document_id, req.target_id)
    return result


def apply_field_review(
    s: Session,
    document_id: str,
    req: ReviewPatchRequest,
    principal: Principal,
    store: EncryptedFileStore,
    marked_source: tuple[int, list[float]] | None = None,
) -> dict[str, Any]:
    row = s.execute(
        text(
            """
            SELECT id, version_id, field_name, field_value, is_sensitive, status, confidence,
                   page_num, bbox_json, schema_version, ocr_engine
            FROM extracted_fields
            WHERE id = :tid AND document_id = :did AND is_active
            """
        ),
        {"tid": req.target_id, "did": document_id},
    ).one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Field tidak ditemukan")

    doc_type_snap = _snapshot_document_type(s, document_id)
    if req.mark_missing:
        if doc_type_snap != "dokumen_umum" or row.ocr_engine not in {"label", "narrative", "qwen-vl"}:
            raise HTTPException(422, "Kolom ini harus diverifikasi dari sumbernya.")
    elif row.ocr_engine in {"label", "narrative", "qwen-vl", "conflict"} and not req.new_value.strip():
        raise HTTPException(422, "Nilai verifikasi tidak boleh kosong.")
    value = None if req.mark_missing else req.new_value
    status = "tidak_ditemukan" if req.mark_missing else "ditemukan"
    source = marked_source
    if row.ocr_engine == "conflict" and source is None:
        from app.agentic.reporting import conflict_source
        for permission in ("doc:read", "pii:read_sensitive", "pii:read_unmasked", "confidential:read"):
            require_perm(principal, permission)
        source = conflict_source(s, store, document_id, row.version_id, row.field_name, req.new_value)
    page_num, bbox = source or (row.page_num, row.bbox_json)
    if source:
        s.execute(text("""
            UPDATE extracted_fields SET page_num=:page, bbox_json=CAST(:box AS jsonb),
                   crop_storage_key=NULL, ocr_engine=:engine WHERE id=:tid
        """), {"page": page_num, "box": json.dumps(bbox), "tid": row.id,
               "engine": "petugas" if marked_source else row.ocr_engine})

    if row.field_name == "nik":
        _check_reviewed_identifier(s, row.version_id, req.new_value)
    if row.field_name == "nomor_kk" and req.new_value and not _PURE_NIK_RE.fullmatch(req.new_value):
        raise HTTPException(422, "Nomor KK harus berisi 16 digit yang tercetak pada sumber.")
    is_sens = bool(row.is_sensitive)

    s.execute(
        text(
            """
            UPDATE extracted_fields
            SET field_value = :nv,
                status = :status,
                confidence = CASE WHEN :absent THEN confidence ELSE 1.0 END,
                reviewed_by = :uid,
                reviewed_at = now()
            WHERE id = :tid
            """
        ),
        {"nv": value, "status": status, "absent": req.mark_missing, "uid": principal.user_id, "tid": req.target_id},
    )
    masked_old = mask_sensitive_field(row.field_name, row.field_value, is_sensitive=is_sens, allow_unmasked=False)
    masked_new = mask_sensitive_field(row.field_name, value, is_sensitive=is_sens, allow_unmasked=False)
    # Compared before masking: a corrected middle digit of a NIK/NPWP must count as a change
    changed = values_differ(row.field_value, value)

    s.execute(
        text(
            """
            INSERT INTO review_history
              (id, document_id, version_id, tenant_id, target_type, target_id, field_name, old_value, new_value,
               reviewer_id, reason, page_num, bbox_json, old_status, old_confidence, value_changed,
               document_type_snapshot, schema_version, ocr_engine, is_audit_sample)
            VALUES
              (:id, :did, :vid, :tid_tenant, 'field', :tid, :fname, :ov, :nv,
               :uid, :reason, :pnum, CAST(:bbox AS jsonb), :old_status, :old_conf, :changed,
               :dt_snap, :sver, :oeng, :audit)
            """
        ),
        {
            "id": str(uuid.uuid4()),
            "did": document_id,
            "vid": row.version_id,
            "tid_tenant": principal.tenant_id,
            "tid": req.target_id,
            "fname": row.field_name,
            "ov": masked_old,
            "nv": masked_new,
            "uid": principal.user_id,
            "reason": req.reason,
            "pnum": page_num,
            "bbox": json.dumps(bbox) if bbox is not None else "null",
            "old_status": row.status,
            "old_conf": row.confidence,
            "changed": changed,
            "dt_snap": doc_type_snap,
            "sver": row.schema_version,
            "oeng": row.ocr_engine,
            "audit": bool(req.is_audit_sample),
        },
    )
    label = record_training_label(
        s,
        tenant_id=principal.tenant_id,
        document_id=document_id,
        version_id=row.version_id,
        target_type="field",
        target_id=req.target_id,
        doc_type=doc_type_snap,
        field_name=row.field_name,
        masked_old_value=masked_old,
        masked_new_value=masked_new,
        value_changed=changed,
        old_confidence=row.confidence,
        old_status=row.status,
        is_audit_sample=bool(req.is_audit_sample),
        created_by=principal.user_id,
    )
    if not marked_source:
        from app.learning.retry_rewards import record_retry
        record_retry(s, store, principal, document_id, row, label, value)

    _mark_ready_if_verification_complete(s, document_id)

    out_val = mask_sensitive_field(
        row.field_name,
        value,
        is_sensitive=is_sens,
        allow_unmasked=principal.allow_unmasked_nik,
    )
    return {
        "id": row.id,
        "field_name": row.field_name,
        "field_value": out_val,
        "status": status,
        "page_num": page_num,
        "bbox": bbox,
        "reviewed_by": principal.user_id,
    }


def _review_doc_type(s: Session, document_id: str, doc_type: str) -> dict[str, Any]:
    if doc_type not in CATALOG:
        raise HTTPException(status_code=422, detail="Jenis dokumen tidak didukung")
    s.execute(
        text(
            """
            UPDATE documents
            SET doc_type = :nv,
                sensitivity = CASE
                    WHEN :nv = ANY(:personal) THEN 'sensitive_pii'
                    ELSE sensitivity
                END,
                status = 'needs_review', updated_at = now()
            WHERE id = :did
            """
        ),
        {"nv": doc_type, "did": document_id, "personal": sorted(PERSONAL_TYPES)},
    )
    _mark_ready_if_verification_complete(s, document_id)
    status = s.scalar(text("SELECT status FROM documents WHERE id = :did"), {"did": document_id})
    return {"document_id": document_id, "doc_type": doc_type, "status": status}


def _review_member(
    s: Session,
    document_id: str,
    req: ReviewPatchRequest,
    principal: Principal,
) -> dict[str, Any]:
    row = s.execute(
        text(
            """
            SELECT id, version_id, row_index, nik, status, confidence, page_num, bbox_json, schema_version, ocr_engine
            FROM kk_members
            WHERE id = :tid AND document_id = :did AND is_active
            """
        ),
        {"tid": req.target_id, "did": document_id},
    ).one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Baris anggota KK tidak ditemukan")

    candidate_nik = req.new_value.strip()
    updated_nik = candidate_nik if _PURE_NIK_RE.fullmatch(candidate_nik) else row.nik
    _check_reviewed_identifier(s, row.version_id, candidate_nik or row.nik)
    doc_type_snap = _snapshot_document_type(s, document_id)

    s.execute(
        text(
            """
            UPDATE kk_members
            SET nik = :nik_val,
                status = 'ditemukan',
                row_valid = true,
                reviewed_by = :uid,
                reviewed_at = now()
            WHERE id = :tid AND document_id = :did
            """
        ),
        {"nik_val": updated_nik, "uid": principal.user_id, "tid": req.target_id, "did": document_id},
    )
    masked_old_nik = mask_nik(row.nik, allow_unmasked=False)
    masked_new_nik = mask_nik(updated_nik, allow_unmasked=False)
    changed_nik = values_differ(row.nik, updated_nik)
    member_fname = f"kk_nik_baris_{row.row_index}"

    s.execute(
        text(
            """
            INSERT INTO review_history
              (id, document_id, version_id, tenant_id, target_type, target_id, field_name, old_value, new_value,
               reviewer_id, reason, page_num, bbox_json, old_status, old_confidence, value_changed,
               document_type_snapshot, schema_version, ocr_engine, is_audit_sample)
            VALUES
              (:id, :did, :vid, :tid_tenant, 'kk_member', :tid, :fname, :ov, :nv,
               :uid, :reason, :pnum, CAST(:bbox AS jsonb), :old_status, :old_conf, :changed,
               :dt_snap, :sver, :oeng, :audit)
            """
        ),
        {
            "id": str(uuid.uuid4()),
            "did": document_id,
            "vid": row.version_id,
            "tid_tenant": principal.tenant_id,
            "tid": req.target_id,
            "fname": member_fname,
            "ov": masked_old_nik,
            "nv": masked_new_nik,
            "uid": principal.user_id,
            "reason": req.reason,
            "pnum": row.page_num,
            "bbox": json.dumps(row.bbox_json) if row.bbox_json is not None else "null",
            "old_status": row.status,
            "old_conf": row.confidence,
            "changed": changed_nik,
            "dt_snap": doc_type_snap,
            "sver": row.schema_version,
            "oeng": row.ocr_engine,
            "audit": bool(req.is_audit_sample),
        },
    )
    record_training_label(
        s,
        tenant_id=principal.tenant_id,
        document_id=document_id,
        version_id=row.version_id,
        target_type="kk_member",
        target_id=req.target_id,
        doc_type=doc_type_snap,
        field_name=member_fname,
        masked_old_value=masked_old_nik,
        masked_new_value=masked_new_nik,
        value_changed=changed_nik,
        old_confidence=row.confidence,
        old_status=row.status,
        is_audit_sample=bool(req.is_audit_sample),
        created_by=principal.user_id,
    )

    _mark_ready_if_verification_complete(s, document_id)

    return {
        "id": req.target_id,
        "nik": mask_nik(updated_nik, allow_unmasked=principal.allow_unmasked_nik),
        "status": "ditemukan",
        "reviewed_by": principal.user_id,
    }
