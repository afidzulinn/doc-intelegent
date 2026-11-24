"""Persistent ingest queue service and isolated page-checkpointing worker with atomic version publication."""

from __future__ import annotations

import concurrent.futures
import json
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable

import psutil
from sqlalchemy import text

from app import PIPELINE_VERSION
from app.config import settings
from app.db import DatabaseManager
from app.extractors import (
    ExtractedFieldCandidate,
    KKMemberCandidate,
    NarrativeSection,
    classify_document,
    extract_certificate_fields,
    extract_kk_members,
    extract_ktp_fields,
    extract_narrative_sections,
)
from app.ocr import OCRWord, PageInspectionResult, crop_evidence_png, inspect_pdf_page_or_ocr
from app.rag import EmbeddingEngine
from app.security import (
    EncryptedFileStore,
    enable_offline_network_guard,
    get_safe_logger,
    validate_upload_payload,
)

logger = get_safe_logger("docintel.ingest")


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
    ) -> QueuedDocumentInfo:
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
                        SET current_version_num = :vn, status = 'queued', filename = :fn, mime_type = :mt, updated_at = now()
                        WHERE id = :d
                        """
                    ),
                    {"vn": version_num, "fn": meta.filename, "mt": meta.mime_type, "d": doc_id},
                )
            else:
                doc_id = str(uuid.uuid4())
                version_num = 1
                session.execute(
                    text(
                        """
                        INSERT INTO documents (id, tenant_id, owner_id, filename, mime_type, doc_type, sensitivity, status, current_version_num)
                        VALUES (:id, :tid, :oid, :fn, :mt, 'pending', 'general', 'queued', 1)
                        """
                    ),
                    {"id": doc_id, "tid": tenant_id, "oid": owner_id, "fn": meta.filename, "mt": meta.mime_type},
                )

            version_id = str(uuid.uuid4())
            storage_key = f"{tenant_id}/{doc_id}/v{version_num}/original.enc"
            self.store.save_bytes(storage_key, raw_bytes)

            session.execute(
                text(
                    """
                    INSERT INTO document_versions
                      (id, document_id, tenant_id, version_num, pipeline_version, storage_key, sha256_hash, file_size_bytes, page_count, status)
                    VALUES
                      (:vid, :did, :tid, :vn, :pv, :skey, :sha, :fsize, :pcnt, 'queued')
                    """
                ),
                {
                    "vid": version_id,
                    "did": doc_id,
                    "tid": tenant_id,
                    "vn": version_num,
                    "pv": PIPELINE_VERSION,
                    "skey": storage_key,
                    "sha": meta.sha256_hash,
                    "fsize": meta.file_size_bytes,
                    "pcnt": meta.page_count,
                },
            )

            for pnum in range(1, meta.page_count + 1):
                session.execute(
                    text(
                        """
                        INSERT INTO document_pages (id, document_id, version_id, tenant_id, page_num, status, pipeline_version)
                        VALUES (:pid, :did, :vid, :tid, :pnum, 'pending', :pv)
                        ON CONFLICT (version_id, page_num) DO NOTHING
                        """
                    ),
                    {
                        "pid": str(uuid.uuid4()),
                        "did": doc_id,
                        "vid": version_id,
                        "tid": tenant_id,
                        "pnum": pnum,
                        "pv": PIPELINE_VERSION,
                    },
                )

            job_id = str(uuid.uuid4())
            session.execute(
                text(
                    """
                    INSERT INTO ingest_jobs (id, document_id, version_id, tenant_id, status, attempts, max_attempts)
                    VALUES (:jid, :did, :vid, :tid, 'queued', 0, 3)
                    """
                ),
                {"jid": job_id, "did": doc_id, "vid": version_id, "tid": tenant_id},
            )

        self.db.record_audit_event(
            actor_id=owner_id,
            action="document.upload",
            tenant_id=tenant_id,
            document_id=doc_id,
            metadata={"version_num": version_num, "page_count": meta.page_count, "mime_type": meta.mime_type},
        )
        return QueuedDocumentInfo(
            document_id=doc_id,
            version_id=version_id,
            job_id=job_id,
            version_num=version_num,
            status="queued",
            page_count=meta.page_count,
        )


class IngestWorker:
    """Isolated worker claiming jobs with SKIP LOCKED, enforcing page timeouts/memory bounds, and publishing atomically."""

    def __init__(
        self,
        db: DatabaseManager,
        store: EncryptedFileStore,
        worker_id: str = "worker-1",
        embedder: EmbeddingEngine | None = None,
        page_timeout_seconds: float | None = None,
        max_memory_mb: int | None = None,
        page_hook: Callable[[int], None] | None = None,
    ) -> None:
        self.db = db
        self.store = store
        self.worker_id = worker_id
        self.embedder = embedder or EmbeddingEngine.shared()
        self.page_timeout_seconds = page_timeout_seconds or float(settings.worker_page_timeout_seconds)
        self.max_memory_mb = max_memory_mb or settings.worker_max_memory_mb
        self.page_hook = page_hook

    def _check_memory_guard(self) -> None:
        rss_mb = psutil.Process().memory_info().rss / (1024 * 1024)
        if rss_mb > self.max_memory_mb * 1.5:
            raise MemoryError(f"Worker RSS ({rss_mb:.0f} MB) exceeded safety ceiling")

    def process_next_job(self) -> bool:
        with self.db.owner_session() as s:
            job = s.execute(
                text(
                    """
                    SELECT id, document_id, version_id, tenant_id, attempts, max_attempts
                    FROM ingest_jobs
                    WHERE status = 'queued'
                    ORDER BY created_at ASC
                    FOR UPDATE SKIP LOCKED
                    LIMIT 1
                    """
                )
            ).one_or_none()
            if job is None:
                return False

            attempts = int(job.attempts) + 1
            s.execute(
                text(
                    """
                    UPDATE ingest_jobs
                    SET status = 'processing', worker_id = :wid, attempts = :att, locked_at = now()
                    WHERE id = :jid
                    """
                ),
                {"wid": self.worker_id, "att": attempts, "jid": job.id},
            )
            s.execute(
                text("UPDATE documents SET status = 'processing', updated_at = now() WHERE id = :did AND status = 'queued'"),
                {"did": job.document_id},
            )
            s.execute(
                text("UPDATE document_versions SET status = 'processing' WHERE id = :vid"),
                {"vid": job.version_id},
            )

        try:
            with enable_offline_network_guard() if settings.offline_mode else _null_ctx():
                self._execute_version_pipeline(
                    document_id=job.document_id,
                    version_id=job.version_id,
                    tenant_id=job.tenant_id,
                )
            with self.db.owner_session() as s:
                s.execute(
                    text("UPDATE ingest_jobs SET status = 'completed', completed_at = now() WHERE id = :jid"),
                    {"jid": job.id},
                )
        except Exception as exc:
            logger.warning("Ingest job failed on document_id=%s attempt=%s: %s", job.document_id, attempts, type(exc).__name__)
            with self.db.owner_session() as s:
                if attempts < int(job.max_attempts):
                    s.execute(
                        text("UPDATE ingest_jobs SET status = 'queued', last_error = :err WHERE id = :jid"),
                        {"err": str(exc)[:500], "jid": job.id},
                    )
                else:
                    s.execute(
                        text("UPDATE ingest_jobs SET status = 'failed', last_error = :err WHERE id = :jid"),
                        {"err": str(exc)[:500], "jid": job.id},
                    )
                    s.execute(
                        text("UPDATE document_versions SET status = 'failed' WHERE id = :vid"),
                        {"vid": job.version_id},
                    )
                    s.execute(
                        text(
                            """
                            UPDATE documents
                            SET status = CASE WHEN active_version_id IS NULL THEN 'failed' ELSE status END,
                                error_message = :err,
                                updated_at = now()
                            WHERE id = :did
                            """
                        ),
                        {"err": str(exc)[:500], "did": job.document_id},
                    )
        return True

    def reprocess_version_idempotent(self, version_id: str) -> None:
        with self.db.owner_session() as s:
            ver = s.execute(
                text("SELECT document_id, tenant_id FROM document_versions WHERE id = :vid"),
                {"vid": version_id},
            ).one()
        with enable_offline_network_guard() if settings.offline_mode else _null_ctx():
            self._execute_version_pipeline(ver.document_id, version_id, ver.tenant_id)

    def _run_page_bounded(self, raw_bytes: bytes, page_idx: int, mime_type: str) -> PageInspectionResult:
        self._check_memory_guard()
        if self.page_hook is not None:
            self.page_hook(page_idx + 1)
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            fut = pool.submit(inspect_pdf_page_or_ocr, raw_bytes, page_idx, mime_type, True)
            return fut.result(timeout=self.page_timeout_seconds)

    def _execute_version_pipeline(self, document_id: str, version_id: str, tenant_id: str) -> None:
        with self.db.app_session(
            user_id=self.worker_id,
            tenant_id=tenant_id,
            allow_sensitive_pii=True,
            allow_confidential=True,
            is_ingest_worker=True,
        ) as s:
            doc_row = s.execute(
                text("SELECT mime_type FROM documents WHERE id = :did"),
                {"did": document_id},
            ).one()
            ver_row = s.execute(
                text("SELECT storage_key, page_count FROM document_versions WHERE id = :vid"),
                {"vid": version_id},
            ).one()
            pages = s.execute(
                text(
                    """
                    SELECT id, page_num, status, encrypted_ocr_key
                    FROM document_pages
                    WHERE version_id = :vid
                    ORDER BY page_num ASC
                    """
                ),
                {"vid": version_id},
            ).all()

        raw_bytes = self.store.read_bytes(ver_row.storage_key)
        page_payloads: list[dict[str, Any]] = []
        rendered_by_page: dict[int, Any] = {}

        for p in pages:
            pnum = int(p.page_num)
            if p.status == "completed" and p.encrypted_ocr_key and self.store.exists(p.encrypted_ocr_key):
                cached = json.loads(self.store.read_bytes(p.encrypted_ocr_key).decode("utf-8"))
                page_payloads.append(cached)
                continue

            res = self._run_page_bounded(raw_bytes, pnum - 1, doc_row.mime_type)
            rendered_by_page[pnum] = res.rendered_image
            ocr_key = f"{tenant_id}/{document_id}/{version_id}/pages/page_{pnum}.ocr.enc"
            serialized = {
                "page_num": pnum,
                "extraction_method": res.extraction_method,
                "text_quality_score": res.text_quality_score,
                "full_text": res.full_text,
                "words": [{"text": w.text, "bbox": w.bbox, "confidence": w.confidence} for w in res.words],
            }
            self.store.save_bytes(ocr_key, json.dumps(serialized).encode("utf-8"))

            with self.db.app_session(
                user_id=self.worker_id,
                tenant_id=tenant_id,
                allow_sensitive_pii=True,
                allow_confidential=True,
                is_ingest_worker=True,
            ) as s:
                s.execute(
                    text(
                        """
                        UPDATE document_pages
                        SET extraction_method = :em,
                            text_quality_score = :tqs,
                            rotation_deg = :rot,
                            skew_deg = :skew,
                            perspective_corrected = :persp,
                            encrypted_ocr_key = :okey,
                            status = 'completed',
                            attempts = attempts + 1,
                            pipeline_version = :pv,
                            processing_ms = :ms,
                            updated_at = now()
                        WHERE version_id = :vid AND page_num = :pnum
                        """
                    ),
                    {
                        "em": res.extraction_method,
                        "tqs": res.text_quality_score,
                        "rot": res.rotation_deg,
                        "skew": res.skew_deg,
                        "persp": res.perspective_corrected,
                        "okey": ocr_key,
                        "pv": PIPELINE_VERSION,
                        "ms": res.processing_ms,
                        "vid": version_id,
                        "pnum": pnum,
                    },
                )
            page_payloads.append(serialized)

        combined_text = "\n".join(p["full_text"] for p in page_payloads)
        cls_res = classify_document(combined_text)

        all_fields: dict[str, tuple[ExtractedFieldCandidate, str | None]] = {}
        all_kk_members: list[tuple[KKMemberCandidate, str | None]] = []
        approved_sections: list[NarrativeSection] = []

        for p in page_payloads:
            pnum = int(p["page_num"])
            words = [OCRWord(w["text"], w["bbox"], w["confidence"]) for w in p["words"]]
            page_cls = classify_document(p["full_text"])
            target_type = page_cls.doc_type if page_cls.doc_type != "unrecognized" else cls_res.doc_type
            bgr_img = rendered_by_page.get(pnum)

            if target_type == "ktp":
                for fc in extract_ktp_fields(words, page_num=pnum, page_image=bgr_img):
                    if fc.field_name not in all_fields or fc.status == "ditemukan":
                        crop_key = self._save_crop_if_available(tenant_id, document_id, version_id, f"field_{fc.field_name}_p{pnum}", bgr_img, fc.bbox)
                        all_fields[fc.field_name] = (fc, crop_key)
            elif target_type == "kk":
                members = extract_kk_members(words, page_num=pnum, mode="structure_grid")
                offset = len(all_kk_members)
                for m_idx, mc in enumerate(members):
                    mc.row_index = offset + m_idx + 1
                    crop_key = self._save_crop_if_available(tenant_id, document_id, version_id, f"kk_row_{mc.row_index}_p{pnum}", bgr_img, mc.bbox)
                    all_kk_members.append((mc, crop_key))
            elif target_type == "sertifikat":
                f_list, secs = extract_certificate_fields(words, p["full_text"], page_num=pnum)
                for fc in f_list:
                    if fc.field_name not in all_fields or (all_fields[fc.field_name][0].field_value is None and fc.field_value is not None):
                        crop_key = self._save_crop_if_available(tenant_id, document_id, version_id, f"cert_{fc.field_name}_p{pnum}", bgr_img, fc.bbox)
                        all_fields[fc.field_name] = (fc, crop_key)
                approved_sections.extend(secs)
            elif target_type == "dokumen_umum":
                approved_sections.extend(extract_narrative_sections(words, p["full_text"], page_num=pnum))

        # Quarantine unrecognized documents to needs_review BEFORE indexing any search chunks
        if cls_res.doc_type == "unrecognized":
            approved_sections = []

        needs_review = (
            cls_res.doc_type == "unrecognized"
            or any(fc.status == "perlu_verifikasi" for fc, _ in all_fields.values())
            or any(mc.status == "perlu_verifikasi" or not mc.row_valid for mc, _ in all_kk_members)
        )
        final_status = "needs_review" if needs_review else "ready"

        # Compute embeddings on CPU outside DB lock for approved narrative chunks only
        chunk_rows: list[dict[str, Any]] = []
        if approved_sections:
            texts = [f"{sec.section_title}: {sec.content}" for sec in approved_sections]
            vectors = self.embedder.embed_passages(texts)
            per_page_counter: dict[int, int] = {}
            for sec, vec in zip(approved_sections, vectors):
                idx_in_page = per_page_counter.get(sec.page_num, 0)
                per_page_counter[sec.page_num] = idx_in_page + 1
                chunk_rows.append(
                    {
                        "id": str(uuid.uuid4()),
                        "page_num": sec.page_num,
                        "section_title": sec.section_title,
                        "chunk_index": idx_in_page,
                        "content": f"{sec.section_title}\n{sec.content}",
                        "bbox_json": json.dumps(sec.bbox) if sec.bbox else None,
                        "embedding": "[" + ",".join(f"{v:.6f}" for v in vec) + "]",
                    }
                )

        # Atomic publication inside single serialized document lock: guarantees single active field/chunk set
        with self.db.app_session(
            user_id=self.worker_id,
            tenant_id=tenant_id,
            allow_sensitive_pii=True,
            allow_confidential=True,
            is_ingest_worker=True,
        ) as s:
            s.execute(text("SELECT id FROM documents WHERE id = :did FOR UPDATE"), {"did": document_id})

            # Wipe any partial rows for THIS version_id (idempotent retry safety), deactivate prior versions
            s.execute(text("DELETE FROM extracted_fields WHERE version_id = :vid"), {"vid": version_id})
            s.execute(text("DELETE FROM kk_members WHERE version_id = :vid"), {"vid": version_id})
            s.execute(text("DELETE FROM document_chunks WHERE version_id = :vid"), {"vid": version_id})

            s.execute(text("UPDATE extracted_fields SET is_active = false WHERE document_id = :did"), {"did": document_id})
            s.execute(text("UPDATE kk_members SET is_active = false WHERE document_id = :did"), {"did": document_id})
            s.execute(text("UPDATE document_chunks SET is_active = false WHERE document_id = :did"), {"did": document_id})
            s.execute(
                text("UPDATE document_versions SET status = 'superseded' WHERE document_id = :did AND id != :vid AND status IN ('ready', 'needs_review')"),
                {"did": document_id, "vid": version_id},
            )

            for fc, crop_key in all_fields.values():
                s.execute(
                    text(
                        """
                        INSERT INTO extracted_fields
                          (id, document_id, version_id, tenant_id, is_active, is_sensitive, field_name, field_value, status, confidence, page_num, bbox_json, crop_storage_key, evidence_snippet)
                        VALUES
                          (:id, :did, :vid, :tid, true, :sens, :fn, :fv, :st, :conf, :pnum, CAST(:bbox AS jsonb), :ckey, :snip)
                        """
                    ),
                    {
                        "id": str(uuid.uuid4()),
                        "did": document_id,
                        "vid": version_id,
                        "tid": tenant_id,
                        "sens": fc.is_sensitive,
                        "fn": fc.field_name,
                        "fv": fc.field_value,
                        "st": fc.status,
                        "conf": fc.confidence,
                        "pnum": fc.page_num,
                        "bbox": json.dumps(fc.bbox) if fc.bbox else "null",
                        "ckey": crop_key,
                        "snip": fc.evidence_snippet,
                    },
                )

            for mc, crop_key in all_kk_members:
                s.execute(
                    text(
                        """
                        INSERT INTO kk_members
                          (id, document_id, version_id, tenant_id, is_active, row_index, nama_lengkap, nik, jenis_kelamin, tempat_lahir, tanggal_lahir, agama, pendidikan, jenis_pekerjaan, status_hubungan, row_valid, status, confidence, page_num, bbox_json, crop_storage_key, validation_notes)
                        VALUES
                          (:id, :did, :vid, :tid, true, :ridx, :nama, :nik, :jk, :tl, :tgl, :agama, :pend, :pek, :hub, :rval, :st, :conf, :pnum, CAST(:bbox AS jsonb), :ckey, :notes)
                        """
                    ),
                    {
                        "id": str(uuid.uuid4()),
                        "did": document_id,
                        "vid": version_id,
                        "tid": tenant_id,
                        "ridx": mc.row_index,
                        "nama": mc.nama_lengkap,
                        "nik": mc.nik,
                        "jk": mc.jenis_kelamin,
                        "tl": mc.tempat_lahir,
                        "tgl": mc.tanggal_lahir,
                        "agama": mc.agama,
                        "pend": mc.pendidikan,
                        "pek": mc.jenis_pekerjaan,
                        "hub": mc.status_hubungan,
                        "rval": mc.row_valid,
                        "st": mc.status,
                        "conf": mc.confidence,
                        "pnum": mc.page_num,
                        "bbox": json.dumps(mc.bbox) if mc.bbox else "null",
                        "ckey": crop_key,
                        "notes": mc.validation_notes,
                    },
                )

            for ch in chunk_rows:
                s.execute(
                    text(
                        """
                        INSERT INTO document_chunks
                          (id, document_id, version_id, tenant_id, is_active, page_num, section_title, chunk_index, content, bbox_json, content_tsv, embedding)
                        VALUES
                          (:id, :did, :vid, :tid, true, :pnum, :sec, :cidx, :content, CAST(:bbox AS jsonb), to_tsvector('simple', :content), CAST(:emb AS vector))
                        """
                    ),
                    {
                        "id": ch["id"],
                        "did": document_id,
                        "vid": version_id,
                        "tid": tenant_id,
                        "pnum": ch["page_num"],
                        "sec": ch["section_title"],
                        "cidx": ch["chunk_index"],
                        "content": ch["content"],
                        "bbox": ch["bbox_json"] or "null",
                        "emb": ch["embedding"],
                    },
                )

            s.execute(
                text("UPDATE document_versions SET status = :st, published_at = now() WHERE id = :vid"),
                {"st": final_status, "vid": version_id},
            )
            s.execute(
                text(
                    """
                    UPDATE documents
                    SET doc_type = :dt,
                        sensitivity = :sens,
                        status = :st,
                        active_version_id = :vid,
                        error_message = NULL,
                        updated_at = now()
                    WHERE id = :did
                    """
                ),
                {
                    "dt": cls_res.doc_type,
                    "sens": cls_res.sensitivity,
                    "st": final_status,
                    "vid": version_id,
                    "did": document_id,
                },
            )

    def _save_crop_if_available(
        self,
        tenant_id: str,
        document_id: str,
        version_id: str,
        tag: str,
        bgr_img: Any,
        bbox: list[float] | None,
    ) -> str | None:
        png_bytes = crop_evidence_png(bgr_img, bbox)
        if not png_bytes:
            return None
        key = f"{tenant_id}/{document_id}/{version_id}/crops/{tag}.png.enc"
        return self.store.save_bytes(key, png_bytes)


class _null_ctx:
    def __enter__(self) -> None:
        return None

    def __exit__(self, *args: Any) -> None:
        return None
