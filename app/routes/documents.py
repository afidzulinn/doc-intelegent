"""Document uploads, details, evidence, downloads, and deletion."""

from __future__ import annotations

import base64
from typing import Any

from fastapi import APIRouter, File, HTTPException, Response, UploadFile, status
from sqlalchemy import text

from app.config import settings
from app.routes.auth import CurrentPrincipal, require_perm
from app.routes.dependencies import Database, FileStore, Ingest
from app.security import ValidationError, mask_nik

router = APIRouter()


@router.post("/batch", status_code=status.HTTP_202_ACCEPTED)
async def upload_batch(
    ingest_service: Ingest,
    principal: CurrentPrincipal,
    files: list[UploadFile] = File(...),
) -> dict[str, Any]:
    require_perm(principal, "doc:upload")
    if not files:
        raise HTTPException(status_code=400, detail="Minimal satu file diperlukan")

    results = []
    for uf in files:
        raw = await uf.read()
        try:
            queued = ingest_service.enqueue_upload(
                filename=uf.filename or "upload.bin",
                raw_bytes=raw,
                tenant_id=principal.tenant_id,
                owner_id=principal.user_id,
            )
        except ValidationError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc

        results.append(
            {
                "document_id": queued.document_id,
                "version_id": queued.version_id,
                "job_id": queued.job_id,
                "filename": uf.filename,
                "status": queued.status,
                "page_count": queued.page_count,
            }
        )
    return {"documents": results}

@router.post("/{document_id}/versions", status_code=status.HTTP_202_ACCEPTED)
async def replace_document_version(
    ingest_service: Ingest,
    document_id: str,
    principal: CurrentPrincipal,
    file: UploadFile = File(...),
) -> dict[str, Any]:
    require_perm(principal, "doc:upload")
    raw = await file.read()
    try:
        queued = ingest_service.enqueue_upload(
            filename=file.filename or "replacement.bin",
            raw_bytes=raw,
            tenant_id=principal.tenant_id,
            owner_id=principal.user_id,
            replace_document_id=document_id,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    return {
        "document_id": queued.document_id,
        "version_id": queued.version_id,
        "version_num": queued.version_num,
        "status": queued.status,
    }


@router.get("")
def list_documents(principal: CurrentPrincipal, db_mgr: Database) -> dict[str, Any]:
    require_perm(principal, "doc:read")
    with db_mgr.principal_session(principal) as s:
        rows = s.execute(
            text(
                """
                SELECT id, filename, mime_type, doc_type, sensitivity, status, current_version_num, created_at, updated_at
                FROM documents
                ORDER BY created_at DESC
                """
            )
        ).all()
    return {
        "documents": [
            {
                "document_id": r.id,
                "filename": r.filename,
                "mime_type": r.mime_type,
                "doc_type": r.doc_type,
                "sensitivity": r.sensitivity,
                "status": r.status,
                "version": r.current_version_num,
            }
            for r in rows
        ]
    }

@router.get("/{document_id}")
def get_document_detail(
    db_mgr: Database,
    document_id: str,
    principal: CurrentPrincipal,
) -> dict[str, Any]:
    require_perm(principal, "doc:read")
    with db_mgr.principal_session(principal) as s:
        doc = s.execute(
            text(
                """
                SELECT id, filename, mime_type, doc_type, sensitivity, status, active_version_id, current_version_num, error_message
                FROM documents
                WHERE id = :did
                """
            ),
            {"did": document_id},
        ).one_or_none()
        if doc is None:
            raise HTTPException(status_code=404, detail="Dokumen tidak ditemukan atau tidak diizinkan")

        fields = s.execute(
            text(
                """
                SELECT id, field_name, field_value, status, confidence, page_num, bbox_json, reviewed_by
                FROM extracted_fields
                WHERE document_id = :did AND is_active = true
                ORDER BY field_name ASC
                """
            ),
            {"did": document_id},
        ).all()

        kk_rows = s.execute(
            text(
                """
                SELECT id, row_index, nama_lengkap, nik, jenis_kelamin, tempat_lahir, tanggal_lahir, agama, jenis_pekerjaan, row_valid, status, confidence, page_num, bbox_json
                FROM kk_members
                WHERE document_id = :did AND is_active = true
                ORDER BY row_index ASC
                """
            ),
            {"did": document_id},
        ).all()

        pages = s.execute(
            text(
                """
                SELECT page_num, extraction_method, status, attempts, processing_ms
                FROM document_pages
                WHERE version_id = COALESCE(:vid, (SELECT id FROM document_versions WHERE document_id = :did ORDER BY version_num DESC LIMIT 1))
                ORDER BY page_num ASC
                """
            ),
            {"vid": doc.active_version_id, "did": document_id},
        ).all()

    db_mgr.record_audit_event(
        actor_id=principal.user_id,
        action="document.read",
        tenant_id=principal.tenant_id,
        document_id=document_id,
    )

    return {
        "document_id": doc.id,
        "filename": doc.filename,
        "mime_type": doc.mime_type,
        "doc_type": doc.doc_type,
        "sensitivity": doc.sensitivity,
        "status": doc.status,
        "active_version_id": doc.active_version_id,
        "version": doc.current_version_num,
        "error_message": doc.error_message,
        "pages": [
            {
                "page_num": p.page_num,
                "extraction_method": p.extraction_method,
                "status": p.status,
                "attempts": p.attempts,
                "processing_ms": p.processing_ms,
            }
            for p in pages
        ],
        "fields": [
            {
                "id": f.id,
                "field_name": f.field_name,
                "field_value": (
                    mask_nik(f.field_value, allow_unmasked=principal.allow_unmasked_nik)
                    if f.field_name == "nik"
                    else f.field_value
                ),
                "status": f.status,
                "confidence": f.confidence,
                "page_num": f.page_num,
                "bbox": f.bbox_json,
                "reviewed_by": f.reviewed_by,
            }
            for f in fields
        ],
        "kk_members": [
            {
                "id": m.id,
                "row_index": m.row_index,
                "nama_lengkap": m.nama_lengkap,
                "nik": mask_nik(m.nik, allow_unmasked=principal.allow_unmasked_nik),
                "jenis_kelamin": m.jenis_kelamin,
                "tempat_lahir": m.tempat_lahir,
                "tanggal_lahir": m.tanggal_lahir,
                "agama": m.agama,
                "jenis_pekerjaan": m.jenis_pekerjaan,
                "row_valid": m.row_valid,
                "status": m.status,
                "confidence": m.confidence,
                "page_num": m.page_num,
                "bbox": m.bbox_json,
            }
            for m in kk_rows
        ],
    }


@router.get("/{document_id}/evidence/{target_id}")
def get_source_evidence(
    db_mgr: Database,
    file_store: FileStore,
    document_id: str,
    target_id: str,
    principal: CurrentPrincipal,
) -> dict[str, Any]:
    require_perm(principal, "doc:read")
    with db_mgr.principal_session(principal) as s:
        field_row = s.execute(
            text(
                """
                SELECT ef.id, ef.field_name, ef.field_value, ef.page_num, ef.bbox_json,
                       ef.crop_storage_key, d.sensitivity
                FROM extracted_fields ef
                JOIN documents d ON d.id = ef.document_id
                WHERE ef.id = :tid AND ef.document_id = :did AND ef.is_active = true
                """
            ),
            {"tid": target_id, "did": document_id},
        ).one_or_none()

        chunk_row = None
        if field_row is None:
            chunk_row = s.execute(
                text(
                    """
                    SELECT id, page_num, section_title, content, bbox_json
                    FROM document_chunks
                    WHERE id = :tid AND document_id = :did AND is_active = true
                    """
                ),
                {"tid": target_id, "did": document_id},
            ).one_or_none()

    if field_row is None and chunk_row is None:
        raise HTTPException(status_code=404, detail="Bukti sumber tidak ditemukan atau akses ditolak")

    db_mgr.record_audit_event(
        actor_id=principal.user_id,
        action="document.open_evidence",
        tenant_id=principal.tenant_id,
        document_id=document_id,
        metadata={"target_id": target_id},
    )

    if field_row is not None:
        crop_b64 = None
        may_view_crop = field_row.sensitivity != "sensitive_pii" or principal.allow_unmasked_nik
        if may_view_crop and field_row.crop_storage_key and file_store.exists(field_row.crop_storage_key):
            crop_b64 = base64.b64encode(file_store.read_bytes(field_row.crop_storage_key)).decode("ascii")
        val = (
            mask_nik(field_row.field_value, allow_unmasked=principal.allow_unmasked_nik)
            if field_row.field_name == "nik"
            else field_row.field_value
        )
        return {
            "type": "field",
            "evidence_id": field_row.id,
            "document_id": document_id,
            "field_name": field_row.field_name,
            "field_value": val,
            "page_num": field_row.page_num,
            "bbox": field_row.bbox_json,
            "crop_png_base64": crop_b64,
        }

    assert chunk_row is not None
    return {
        "type": "chunk",
        "evidence_id": chunk_row.id,
        "document_id": document_id,
        "page_num": chunk_row.page_num,
        "section_title": chunk_row.section_title,
        "bbox": chunk_row.bbox_json,
        "content": chunk_row.content,
    }

@router.get("/{document_id}/file")
def download_original_file(
    db_mgr: Database,
    file_store: FileStore,
    document_id: str,
    principal: CurrentPrincipal,
) -> Response:
    require_perm(principal, "doc:read")
    with db_mgr.principal_session(principal) as s:
        row = s.execute(
            text(
                """
                SELECT d.filename, d.mime_type, d.doc_type, d.sensitivity, v.storage_key
                FROM documents d
                JOIN document_versions v ON v.id = d.active_version_id
                WHERE d.id = :did AND d.status IN ('ready', 'needs_review')
                  AND (d.doc_type <> 'unrecognized' OR d.owner_id = :uid)
                """
            ),
            {"did": document_id, "uid": principal.user_id},
        ).one_or_none()

    if row is None:
        raise HTTPException(status_code=404, detail="File tidak ditemukan atau akses ditolak")
    if (row.sensitivity == "sensitive_pii" or row.doc_type in {"ktp", "kk"}) and not principal.allow_unmasked_nik:
        raise HTTPException(
            status_code=403,
            detail="Membuka file asli KTP/KK memerlukan izin eksplisit pii:read_unmasked",
        )

    raw = file_store.read_bytes(row.storage_key)
    db_mgr.record_audit_event(
        actor_id=principal.user_id,
        action="document.download_file",
        tenant_id=principal.tenant_id,
        document_id=document_id,
    )
    return Response(
        content=raw,
        media_type=row.mime_type,
        headers={"Content-Disposition": f'inline; filename="{row.filename}"'},
    )


@router.delete("/{document_id}")
def delete_document_permanently(
    db_mgr: Database,
    file_store: FileStore,
    document_id: str,
    principal: CurrentPrincipal,
) -> dict[str, Any]:
    require_perm(principal, "doc:delete")
    with db_mgr.app_session(
        user_id=principal.user_id,
        tenant_id=principal.tenant_id,
        allow_sensitive_pii=True,
        allow_confidential=True,
    ) as s:
        doc = s.execute(
            text("SELECT id FROM documents WHERE id = :did"),
            {"did": document_id},
        ).one_or_none()
        if doc is None:
            raise HTTPException(status_code=404, detail="Dokumen tidak ditemukan")

        s.execute(text("DELETE FROM documents WHERE id = :did"), {"did": document_id})

    wiped_files = file_store.delete_prefix(f"{principal.tenant_id}/{document_id}")
    db_mgr.record_audit_event(
        actor_id=principal.user_id,
        action="document.delete",
        tenant_id=principal.tenant_id,
        document_id=document_id,
        metadata={"wiped_encrypted_blobs": wiped_files, "backup_retention_days": settings.backup_retention_days},
    )
    return {
        "status": "deleted",
        "document_id": document_id,
        "wiped_encrypted_blobs": wiped_files,
        "backup_retention_days": settings.backup_retention_days,
    }
