"""Validate uploads, save encrypted originals, and enqueue version jobs."""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass

from sqlalchemy import text

from app.config import settings
from app.db import DatabaseManager
from app.document_rows import insert_version
from app.ingest_worker import IngestWorker as IngestWorker
from app.normalize import normalize_office_upload
from app.security import EncryptedFileStore, ValidationError, validate_upload_payload


@dataclass(frozen=True)
class QueuedDocumentInfo:
    document_id: str
    version_id: str
    job_id: str
    version_num: int
    status: str
    page_count: int


class IngestService:
    """Validates uploads, stores encrypted original bytes, and enqueues persistent ingest jobs."""

    def __init__(self, db: DatabaseManager, store: EncryptedFileStore) -> None:
        self.db = db
        self.store = store

    def enqueue_upload(
        self,
        filename: str,
        raw_bytes: bytes,
        tenant_id: str,
        owner_id: str,
        replace_document_id: str | None = None,
        is_demo_data: bool = False,
        requested_types: tuple[str, ...] = (),
    ) -> QueuedDocumentInfo:
        if len(raw_bytes) > settings.max_upload_bytes:
            raise ValidationError(f"Ukuran file melebihi batas maksimum ({len(raw_bytes)} > {settings.max_upload_bytes} byte)")
        filename, raw_bytes = normalize_office_upload(filename, raw_bytes)
        meta = validate_upload_payload(filename, raw_bytes)

        with self.db.app_session(
            user_id=owner_id,
            tenant_id=tenant_id,
            allow_sensitive_pii=True,
            allow_confidential=True,
            is_ingest_worker=True,
        ) as session:
            if replace_document_id:
                row = session.execute(
                    text("SELECT current_version_num FROM documents WHERE id = :d AND tenant_id = :t FOR UPDATE"),
                    {"d": replace_document_id, "t": tenant_id},
                ).one_or_none()
                if row is None:
                    raise FileNotFoundError(f"Dokumen {replace_document_id} tidak ditemukan")
                doc_id = replace_document_id
                version_num = int(row.current_version_num) + 1
                session.execute(
                    text(
                        """
                        UPDATE documents
                        SET current_version_num = :vn,
                            status = 'queued',
                            filename = :fn,
                            mime_type = :mt,
                            is_demo_data = (is_demo_data OR :demo),
                            updated_at = now()
                        WHERE id = :d
                        """
                    ),
                    {"vn": version_num, "fn": meta.filename, "mt": meta.mime_type, "demo": bool(is_demo_data), "d": doc_id},
                )
            else:
                doc_id = str(uuid.uuid4())
                version_num = 1
                session.execute(
                    text(
                        """
                        INSERT INTO documents (id, tenant_id, owner_id, filename, mime_type, doc_type, sensitivity, status, current_version_num, is_demo_data, requested_types)
                        VALUES (:id, :tid, :oid, :fn, :mt, 'pending', 'general', 'queued', 1, :demo, CAST(:req AS jsonb))
                        """
                    ),
                    {
                        "id": doc_id,
                        "tid": tenant_id,
                        "oid": owner_id,
                        "fn": meta.filename,
                        "mt": meta.mime_type,
                        "demo": bool(is_demo_data),
                        # NULL keeps automatic typing. A replacement version keeps the selection it had.
                        "req": json.dumps(list(requested_types)) if requested_types else None,
                    },
                )

            version_id, job_id = insert_version(session, self.store, doc_id=doc_id, tenant_id=tenant_id,
                                                version_num=version_num, meta=meta, raw_bytes=raw_bytes)

        self.db.record_audit_event(
            actor_id=owner_id,
            action="document.upload",
            tenant_id=tenant_id,
            document_id=doc_id,
            metadata={"version_num": version_num, "page_count": meta.page_count, "mime_type": meta.mime_type,
                      "requested_types": list(requested_types)},
        )
        return QueuedDocumentInfo(
            document_id=doc_id,
            version_id=version_id,
            job_id=job_id,
            version_num=version_num,
            status="queued",
            page_count=meta.page_count,
        )
