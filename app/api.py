"""FastAPI REST application for batch upload, status, field review, structured lookup + RAG Q&A, evidence viewing, revocation, and hard deletion."""

from __future__ import annotations

import base64
import json
import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import Depends, FastAPI, File, HTTPException, Response, UploadFile, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field
from sqlalchemy import text

from app.config import settings
from app.db import DatabaseManager
from app.ingest import IngestService
from app.rag import LLMClientProtocol, SearchAndRAGService
from app.security import (
    EncryptedFileStore,
    Principal,
    ValidationError,
    create_access_token,
    decode_access_token,
    get_safe_logger,
    mask_nik,
    verify_password,
)

logger = get_safe_logger("docintel.api")
bearer_scheme = HTTPBearer(auto_error=False)


class LoginRequest(BaseModel):
    username: str
    password: str


class ReviewPatchRequest(BaseModel):
    target_type: str = Field(..., pattern="^(field|kk_member|doc_type)$")
    target_id: str
    new_value: str
    reason: str = Field(default="Verified against source document", min_length=3)


class QueryRequest(BaseModel):
    question: str = Field(..., min_length=2, max_length=1000)
    document_id: str | None = None
    top_k: int = Field(default=4, ge=1, le=10)
    retrieval_mode: str = Field(default="hybrid", pattern="^(keyword|dense|hybrid)$")
    context_reduction: str = Field(default="full", pattern="^(full|scr_medium|scr_minimal)$")


class RevokeAccessRequest(BaseModel):
    user_id: str
    revoked_permissions: list[str] | None = None  # None means revoke entire account


def create_app(
    db: DatabaseManager | None = None,
    store: EncryptedFileStore | None = None,
    llm_client: LLMClientProtocol | None = None,
) -> FastAPI:
    db_mgr = db or DatabaseManager()
    file_store = store or EncryptedFileStore(settings.private_storage_dir)
    ingest_service = IngestService(db=db_mgr, store=file_store)
    rag_service = SearchAndRAGService(db=db_mgr, llm_client=llm_client)

    # Live revocation registry enforced immediately across active tokens & sessions
    revoked_accounts: set[str] = set()
    revoked_perms_by_user: dict[str, set[str]] = {}

    app = FastAPI(
        title="Local Document Intelligence API",
        version="0.1.0",
        description="Airgapped KTP, KK, Certificate & Corporate RAG API with PostgreSQL RLS",
    )
    app.state.db = db_mgr
    app.state.store = file_store
    app.state.revoked_accounts = revoked_accounts
    app.state.revoked_perms_by_user = revoked_perms_by_user

    def get_current_principal(
        creds: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    ) -> Principal:
        if creds is None or not creds.credentials:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token Bearer diperlukan")
        try:
            principal = decode_access_token(creds.credentials)
        except PermissionError as exc:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc

        if principal.user_id in revoked_accounts:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Akses akun telah dicabut")

        dropped = revoked_perms_by_user.get(principal.user_id)
        if dropped:
            principal = Principal(
                user_id=principal.user_id,
                tenant_id=principal.tenant_id,
                role=principal.role,
                permissions=frozenset(p for p in principal.permissions if p not in dropped),
            )
        return principal

    def require_perm(principal: Principal, perm: str) -> None:
        if not principal.has_permission(perm):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"Izin '{perm}' diperlukan")

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {"status": "ok", "offline_mode": settings.offline_mode}

    @app.post("/api/v1/auth/login")
    def login(req: LoginRequest) -> dict[str, Any]:
        with db_mgr.owner_session() as s:
            user = s.execute(
                text("SELECT id, password_hash, tenant_id, role, permissions FROM users WHERE username = :u"),
                {"u": req.username},
            ).one_or_none()
        if user is None or not verify_password(req.password, user.password_hash):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Kredensial salah")
        perms = list(user.permissions) if isinstance(user.permissions, list) else json.loads(user.permissions)
        tok = create_access_token(user.id, user.tenant_id, user.role, perms)
        return {"access_token": tok, "token_type": "bearer"}

    @app.post("/api/v1/documents/batch", status_code=status.HTTP_202_ACCEPTED)
    async def upload_batch(
        files: list[UploadFile] = File(...),
        principal: Principal = Depends(get_current_principal),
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

    @app.post("/api/v1/documents/{document_id}/versions", status_code=status.HTTP_202_ACCEPTED)
    async def replace_document_version(
        document_id: str,
        file: UploadFile = File(...),
        principal: Principal = Depends(get_current_principal),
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

    @app.get("/api/v1/documents")
    def list_documents(principal: Principal = Depends(get_current_principal)) -> dict[str, Any]:
        require_perm(principal, "doc:read")
        with db_mgr.app_session(
            user_id=principal.user_id,
            tenant_id=principal.tenant_id,
            allow_sensitive_pii=principal.allow_sensitive_pii,
            allow_confidential=principal.allow_confidential,
        ) as s:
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

    @app.get("/api/v1/documents/{document_id}")
    def get_document_detail(
        document_id: str,
        principal: Principal = Depends(get_current_principal),
    ) -> dict[str, Any]:
        require_perm(principal, "doc:read")
        with db_mgr.app_session(
            user_id=principal.user_id,
            tenant_id=principal.tenant_id,
            allow_sensitive_pii=principal.allow_sensitive_pii,
            allow_confidential=principal.allow_confidential,
        ) as s:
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

    @app.patch("/api/v1/documents/{document_id}/review")
    def review_document_field(
        document_id: str,
        req: ReviewPatchRequest,
        principal: Principal = Depends(get_current_principal),
    ) -> dict[str, Any]:
        require_perm(principal, "doc:review")

        with db_mgr.app_session(
            user_id=principal.user_id,
            tenant_id=principal.tenant_id,
            allow_sensitive_pii=principal.allow_sensitive_pii,
            allow_confidential=principal.allow_confidential,
        ) as s:
            doc = s.execute(
                text("SELECT id, active_version_id FROM documents WHERE id = :did FOR UPDATE"),
                {"did": document_id},
            ).one_or_none()
            if doc is None:
                raise HTTPException(status_code=404, detail="Dokumen tidak ditemukan atau akses ditolak")

            if req.target_type == "field":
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
                result_payload = {
                    "id": row.id,
                    "field_name": row.field_name,
                    "field_value": out_val,
                    "status": "ditemukan",
                    "page_num": row.page_num,
                    "bbox": row.bbox_json,
                    "reviewed_by": principal.user_id,
                }
            elif req.target_type == "doc_type":
                s.execute(
                    text("UPDATE documents SET doc_type = :nv, status = 'ready', updated_at = now() WHERE id = :did"),
                    {"nv": req.new_value, "did": document_id},
                )
                result_payload = {"document_id": document_id, "doc_type": req.new_value, "status": "ready"}
            else:
                s.execute(
                    text(
                        """
                        UPDATE kk_members
                        SET status = 'ditemukan', row_valid = true, reviewed_by = :uid, reviewed_at = now()
                        WHERE id = :tid AND document_id = :did
                        """
                    ),
                    {"uid": principal.user_id, "tid": req.target_id, "did": document_id},
                )
                result_payload = {"id": req.target_id, "status": "ditemukan", "reviewed_by": principal.user_id}

        db_mgr.record_audit_event(
            actor_id=principal.user_id,
            action="document.review",
            tenant_id=principal.tenant_id,
            document_id=document_id,
            metadata={"target_type": req.target_type, "target_id": req.target_id},
        )
        return result_payload

    @app.get("/api/v1/documents/{document_id}/evidence/{target_id}")
    def get_source_evidence(
        document_id: str,
        target_id: str,
        principal: Principal = Depends(get_current_principal),
    ) -> dict[str, Any]:
        require_perm(principal, "doc:read")
        with db_mgr.app_session(
            user_id=principal.user_id,
            tenant_id=principal.tenant_id,
            allow_sensitive_pii=principal.allow_sensitive_pii,
            allow_confidential=principal.allow_confidential,
        ) as s:
            field_row = s.execute(
                text(
                    """
                    SELECT id, field_name, field_value, page_num, bbox_json, crop_storage_key, evidence_snippet
                    FROM extracted_fields
                    WHERE id = :tid AND document_id = :did AND is_active = true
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
            if field_row.crop_storage_key and file_store.exists(field_row.crop_storage_key):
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

    @app.get("/api/v1/documents/{document_id}/file")
    def download_original_file(
        document_id: str,
        principal: Principal = Depends(get_current_principal),
    ) -> Response:
        require_perm(principal, "doc:read")
        with db_mgr.app_session(
            user_id=principal.user_id,
            tenant_id=principal.tenant_id,
            allow_sensitive_pii=principal.allow_sensitive_pii,
            allow_confidential=principal.allow_confidential,
        ) as s:
            row = s.execute(
                text(
                    """
                    SELECT d.filename, d.mime_type, d.sensitivity, v.storage_key
                    FROM documents d
                    JOIN document_versions v ON v.id = COALESCE(d.active_version_id, (
                        SELECT id FROM document_versions WHERE document_id = d.id ORDER BY version_num DESC LIMIT 1
                    ))
                    WHERE d.id = :did
                    """
                ),
                {"did": document_id},
            ).one_or_none()

        if row is None:
            raise HTTPException(status_code=404, detail="File tidak ditemukan atau akses ditolak")
        if row.sensitivity == "sensitive_pii" and not principal.allow_unmasked_nik:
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

    @app.post("/api/v1/query")
    def query_documents(
        req: QueryRequest,
        principal: Principal = Depends(get_current_principal),
    ) -> dict[str, Any]:
        require_perm(principal, "search:query")
        return rag_service.answer_question(
            principal=principal,
            question=req.question,
            document_id=req.document_id,
            top_k=req.top_k,
            retrieval_mode=req.retrieval_mode,
            context_reduction=req.context_reduction,
        )

    @app.delete("/api/v1/documents/{document_id}")
    def delete_document_permanently(
        document_id: str,
        principal: Principal = Depends(get_current_principal),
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

    @app.post("/api/v1/admin/revoke-access")
    def revoke_user_access(
        req: RevokeAccessRequest,
        principal: Principal = Depends(get_current_principal),
    ) -> dict[str, Any]:
        require_perm(principal, "doc:delete")
        if req.revoked_permissions is None:
            revoked_accounts.add(req.user_id)
        else:
            revoked_perms_by_user.setdefault(req.user_id, set()).update(req.revoked_permissions)
        db_mgr.record_audit_event(
            actor_id=principal.user_id,
            action="access.revoke",
            tenant_id=principal.tenant_id,
            metadata={"target_user_id": req.user_id, "revoked_permissions": req.revoked_permissions},
        )
        return {"status": "revoked", "user_id": req.user_id}

    return app
