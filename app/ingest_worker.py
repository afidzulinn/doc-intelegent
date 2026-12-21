"""Claim ingest jobs, checkpoint pages, and publish complete versions."""

from __future__ import annotations

import concurrent.futures
import json
from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass

import psutil
from sqlalchemy import text
from sqlalchemy.orm import Session

from app import PIPELINE_VERSION
from app.config import settings
from app.db import DatabaseManager
from app.bundle import Segment, assign_page_types, plan_segments, split_pdf
from app.document_rows import Child, insert_children
from app.ingest_pipeline import publish_split, publish_version
from app.ml_loop import record_shadow_comparison_for_document
from app.workflow.manager import orchestrate
from app.workflow.actions import dispatch
from app.ocr import OCRWord, PageInspectionResult, inspect_pdf_page_or_ocr, prepare_ocr_for_page, render_reading_image
from app.security import EncryptedFileStore, enable_offline_network_guard, get_safe_logger

logger = get_safe_logger("docintel.ingest")


class JobCancelled(Exception):
    """The queue cancelled this version before publication."""


@dataclass(frozen=True)
class ClaimedJob:
    id: str
    document_id: str
    version_id: str
    tenant_id: str
    attempts: int
    max_attempts: int


@dataclass(frozen=True)
class _Source:
    mime_type: str
    requested: tuple[str, ...]
    parent_id: str | None
    owner_id: str
    filename: str
    is_demo: bool
    storage_key: str


class IngestWorker:
    """Isolated worker claiming jobs with SKIP LOCKED, enforcing page timeouts/memory bounds, and publishing atomically."""

    def __init__(
        self,
        db: DatabaseManager,
        store: EncryptedFileStore,
        worker_id: str = "worker-1",
        page_timeout_seconds: float | None = None,
        max_memory_mb: int | None = None,
        page_hook: Callable[[int], None] | None = None,
    ) -> None:
        self.db = db
        self.store = store
        self.worker_id = worker_id
        self.page_timeout_seconds = page_timeout_seconds or float(settings.worker_page_timeout_seconds)
        self.max_memory_mb = max_memory_mb or settings.worker_max_memory_mb
        self.page_hook = page_hook
        self._page_pool: concurrent.futures.ThreadPoolExecutor | None = None

    def _check_memory_guard(self) -> None:
        rss_mb = psutil.Process().memory_info().rss / (1024 * 1024)
        if rss_mb > self.max_memory_mb * 1.5:
            raise MemoryError(f"Worker RSS ({rss_mb:.0f} MB) exceeded safety ceiling")

    def process_next_job(self) -> bool:
        job = self._claim_next_job()
        if job is None:
            return False

        try:
            with enable_offline_network_guard() if settings.offline_mode else nullcontext():
                self._execute_version_pipeline(job.document_id, job.version_id, job.tenant_id)
            with self.db.owner_session() as session:
                session.execute(
                    text("UPDATE ingest_jobs SET status = 'completed', completed_at = now() WHERE id = :jid AND status = 'processing'"),
                    {"jid": job.id},
                )
        except JobCancelled:
            return True
        except Exception as exc:
            self._record_job_failure(job, type(exc).__name__)
        return True

    def _claim_next_job(self) -> ClaimedJob | None:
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
                return None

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
            return ClaimedJob(
                id=job.id,
                document_id=job.document_id,
                version_id=job.version_id,
                tenant_id=job.tenant_id,
                attempts=attempts,
                max_attempts=int(job.max_attempts),
            )

    def _record_job_failure(self, job: ClaimedJob, error_type: str) -> None:
        logger.warning("Ingest job failed on document_id=%s attempt=%s: %s", job.document_id, job.attempts, error_type)
        with self.db.owner_session() as s:
            if s.scalar(text("SELECT status FROM ingest_jobs WHERE id = :id FOR UPDATE"), {"id": job.id}) != "processing":
                return
            if job.attempts < job.max_attempts:
                s.execute(
                    text("UPDATE ingest_jobs SET status = 'queued', last_error = :err WHERE id = :jid"),
                    {"err": error_type, "jid": job.id},
                )
            else:
                s.execute(
                    text("UPDATE ingest_jobs SET status = 'failed', last_error = :err WHERE id = :jid"),
                    {"err": error_type, "jid": job.id},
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
                    {"err": error_type, "did": job.document_id},
                )

    def reprocess_version_idempotent(self, version_id: str) -> None:
        with self.db.owner_session() as s:
            ver = s.execute(
                text("SELECT document_id, tenant_id FROM document_versions WHERE id = :vid"),
                {"vid": version_id},
            ).one()
        with enable_offline_network_guard() if settings.offline_mode else nullcontext():
            self._execute_version_pipeline(ver.document_id, version_id, ver.tenant_id)

    def _run_page_bounded(self, raw_bytes: bytes, page_idx: int, mime_type: str) -> PageInspectionResult:
        self._check_memory_guard()
        if self.page_hook is not None:
            self.page_hook(page_idx + 1)
        prepare_ocr_for_page(raw_bytes, page_idx, mime_type)
        if self._page_pool is None:
            self._page_pool = concurrent.futures.ThreadPoolExecutor(max_workers=1)
        fut = self._page_pool.submit(inspect_pdf_page_or_ocr, raw_bytes, page_idx, mime_type, True)
        try:
            return fut.result(timeout=self.page_timeout_seconds)
        except concurrent.futures.TimeoutError:
            self._page_pool.shutdown(wait=False, cancel_futures=True)
            self._page_pool = None
            raise

    def _session(self, tenant_id: str) -> AbstractContextManager[Session]:
        return self.db.app_session(
            user_id=self.worker_id,
            tenant_id=tenant_id,
            allow_sensitive_pii=True,
            allow_confidential=True,
            is_ingest_worker=True,
        )

    def _cancelled(self, tenant_id: str, version_id: str) -> bool:
        with self._session(tenant_id) as session:
            return bool(session.scalar(text("""
                SELECT EXISTS (SELECT 1 FROM ingest_jobs
                    WHERE version_id = :vid AND tenant_id = :tid AND status = 'cancelled')
            """), {"vid": version_id, "tid": tenant_id}))

    def _execute_version_pipeline(self, document_id: str, version_id: str, tenant_id: str) -> None:
        enabled = settings.agent_mode != "off" or settings.workflow_enabled
        if enabled:
            with self._session(tenant_id) as session:
                if session.scalar(text("SELECT published_at FROM document_versions WHERE id = :vid"), {"vid": version_id}):
                    return
        source = self._source(document_id, version_id, tenant_id)
        pages = self._load_version_pages(document_id, version_id, tenant_id)
        # A PDF holding several documents becomes one child per document. Without a selection the
        # detected page types decide; a selection only narrows them. A child is never split again.
        if source.parent_id is None and source.mime_type == "application/pdf":
            page_types = assign_page_types(pages, source.requested)
            segments = plan_segments(pages, page_types)
            if len(segments) > 1:
                self._split(document_id, version_id, tenant_id, source, page_types, segments)
                return
        outcome = orchestrate(
            db=self.db, store=self.store, tenant_id=tenant_id, document_id=document_id,
            version_id=version_id, session_factory=lambda: self._session(tenant_id),
            load_pages=lambda: pages,
            cancelled=lambda: self._cancelled(tenant_id, version_id),
            requested_types=source.requested,
        )
        result = outcome.refinement
        if result is not None:
            from app.agentic.persistence import persist
            if result.state.route == "cancelled":
                raise JobCancelled

        # Take the document lock only after OCR and extraction have finished.
        with self._session(tenant_id) as session:
            if enabled:
                job_statuses = session.scalars(text("""
                    SELECT status FROM ingest_jobs WHERE version_id = :vid AND tenant_id = :tid FOR UPDATE
                """), {"vid": version_id, "tid": tenant_id}).all()
                if "cancelled" in job_statuses:
                    raise JobCancelled
                version = session.execute(text("""
                    SELECT v.published_at, v.version_num, d.current_version_num
                    FROM document_versions v JOIN documents d ON v.document_id = d.id
                    WHERE v.id = :vid AND d.id = :did FOR UPDATE OF d, v
                """), {"vid": version_id, "did": document_id}).one()
                if version.published_at or version.version_num != version.current_version_num:
                    return
            publish_version(session, document_id, version_id, tenant_id, outcome.document)
            dispatch(session, tenant_id, document_id, version_id, outcome)
            if result is not None and result.state.mode == "shadow":
                try:
                    with session.begin_nested():
                        persist(session, self.store, result)
                except Exception as exc:
                    logger.warning("Shadow summary unavailable: %s", type(exc).__name__)
            elif result is not None:
                persist(session, self.store, result)

        record_shadow_comparison_for_document(
            self.db,
            tenant_id=tenant_id,
            document_id=document_id,
            live_ms=outcome.page_ms,
        )

    def _source(self, document_id: str, version_id: str, tenant_id: str) -> _Source:
        with self._session(tenant_id) as s:
            row = s.execute(text("""
                SELECT d.mime_type, d.requested_types, d.parent_id, d.owner_id, d.filename, d.is_demo_data, v.storage_key
                FROM documents d JOIN document_versions v ON v.document_id = d.id
                WHERE d.id = :did AND v.id = :vid
            """), {"did": document_id, "vid": version_id}).one()
        return _Source(row.mime_type, tuple(row.requested_types or ()), row.parent_id, row.owner_id,
                       row.filename, bool(row.is_demo_data), row.storage_key)

    def _split(self, document_id: str, version_id: str, tenant_id: str, source: _Source,
               page_types: dict[int, str], segments: list[Segment]) -> None:
        """Turn each document of a mixed PDF into a child that goes through the normal pipeline.

        ponytail: a child reads its pages again (OCR runs twice on a split scan). Copy the parent's
        encrypted page checkpoints into the child versions if that time matters.
        """
        raw = self.store.read_bytes(source.storage_key)
        children = [Child(seg.kind, seg.pages, split_pdf(raw, seg.pages)) for seg in segments]
        with self._session(tenant_id) as session:
            if self._cancelled(tenant_id, version_id):
                raise JobCancelled
            if session.scalar(text("SELECT published_at FROM document_versions WHERE id = :vid FOR UPDATE"),
                              {"vid": version_id}):
                return
            insert_children(session, self.store, parent_id=document_id, parent_version_id=version_id,
                            tenant_id=tenant_id, owner_id=source.owner_id, filename=source.filename,
                            is_demo=source.is_demo, children=children)
            publish_split(session, document_id, version_id, page_types, [seg.kind for seg in segments])
        self.db.record_audit_event(
            actor_id=self.worker_id, action="document.split", tenant_id=tenant_id, document_id=document_id,
            metadata={"children": len(children), "kinds": [seg.kind for seg in segments]},
        )

    def _load_version_pages(self, document_id: str, version_id: str, tenant_id: str) -> list[PageInspectionResult]:
        with self._session(tenant_id) as s:
            doc_row = s.execute(
                text("SELECT mime_type FROM documents WHERE id = :did"),
                {"did": document_id},
            ).one()
            ver_row = s.execute(
                text("SELECT storage_key FROM document_versions WHERE id = :vid"),
                {"vid": version_id},
            ).one()
            pages = s.execute(
                text(
                    """
                    SELECT page_num, status, encrypted_ocr_key
                    FROM document_pages
                    WHERE version_id = :vid
                    ORDER BY page_num ASC
                    """
                ),
                {"vid": version_id},
            ).all()

        raw_bytes = self.store.read_bytes(ver_row.storage_key)
        inspected: list[PageInspectionResult] = []

        for p in pages:
            if settings.agent_mode != "off" and self._cancelled(tenant_id, version_id):
                raise JobCancelled
            pnum = int(p.page_num)
            if p.status == "completed" and p.encrypted_ocr_key and self.store.exists(p.encrypted_ocr_key):
                cached = json.loads(self.store.read_bytes(p.encrypted_ocr_key).decode("utf-8"))
                inspected.append(PageInspectionResult(
                    page_num=int(cached["page_num"]),
                    extraction_method=cached["extraction_method"],
                    text_quality_score=cached["text_quality_score"],
                    words=[OCRWord(word["text"], word["bbox"], word["confidence"]) for word in cached["words"]],
                    full_text=cached["full_text"],
                    low_resolution=bool(cached.get("low_resolution", False)),
                    page_size=tuple(cached["page_size"]) if cached.get("page_size") else None,
                    rotation_deg=cached.get("rotation_deg", 0),
                    skew_deg=cached.get("skew_deg", 0.0),
                    perspective_corrected=cached.get("perspective_corrected", False),
                    processing_ms=cached.get("processing_ms", 0.0),
                    quality_metrics=cached.get("quality_metrics"),
                    applied_preprocess=tuple(cached.get("applied_preprocess", ())),
                    transform_matrix=cached.get("transform_matrix"),
                ))
                if (settings.qwen_vl_enabled or settings.agent_mode in ("assisted", "active")) and cached.get("transform_matrix") is not None:
                    image = render_reading_image(raw_bytes, pnum - 1, doc_row.mime_type, inspected[-1].rotation_deg)
                    if inspected[-1].page_size == (image.shape[1], image.shape[0]):
                        inspected[-1].rendered_image = image
                continue

            try:
                res = self._run_page_bounded(raw_bytes, pnum - 1, doc_row.mime_type)
            except FileNotFoundError:
                if settings.agent_mode not in ("active", "assisted"):
                    raise
                # A missing local model yields no guessed text or reusable success checkpoint.
                with self._session(tenant_id) as s:
                    s.execute(text("""
                        UPDATE document_pages SET status = 'failed', attempts = attempts + 1, updated_at = now()
                        WHERE version_id = :vid AND page_num = :pn
                    """), {"vid": version_id, "pn": pnum})
                inspected.append(PageInspectionResult(pnum, "unavailable", 0.0))
                continue
            ocr_key = f"{tenant_id}/{document_id}/{version_id}/pages/page_{pnum}.ocr.enc"
            serialized = {
                "page_num": pnum,
                "extraction_method": res.extraction_method,
                "text_quality_score": res.text_quality_score,
                "full_text": res.full_text,
                "low_resolution": res.low_resolution,
                "page_size": list(res.page_size) if res.page_size else None,
                "rotation_deg": res.rotation_deg,
                "skew_deg": res.skew_deg,
                "perspective_corrected": res.perspective_corrected,
                "processing_ms": res.processing_ms,
                "quality_metrics": res.quality_metrics,
                "applied_preprocess": res.applied_preprocess,
                "transform_matrix": res.transform_matrix,
                "words": [{"text": w.text, "bbox": w.bbox, "confidence": w.confidence} for w in res.words],
            }
            self.store.save_bytes(ocr_key, json.dumps(serialized).encode("utf-8"))

            with self._session(tenant_id) as s:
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
            inspected.append(res)
        return inspected
