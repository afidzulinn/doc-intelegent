"""Coordinate the existing page reader, specialists and final handoff per version."""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Callable

from app.config import settings
from app.db import DatabaseManager
from app.field_regions import load_templates
from app.ingest_pipeline import ExtractedVersion, extract_version
from app.ml_loop import get_active_live_threshold
from app.ocr import PageInspectionResult
from app.readers.dynamic import read_dynamic
from app.security import EncryptedFileStore, get_safe_logger
from app.workflow.agents import enrich, extract_layout, validate
from app.workflow.policy import lookup

if TYPE_CHECKING:
    from app.agentic.graph import RunResult

logger = get_safe_logger("docintel.workflow")


@dataclass
class Outcome:
    document: ExtractedVersion
    refinement: RunResult | None
    summary: dict | None
    page_ms: float | None


def orchestrate(*, db: DatabaseManager, store: EncryptedFileStore, tenant_id: str,
                document_id: str, version_id: str, session_factory: Callable,
                load_pages: Callable[[], list[PageInspectionResult]], cancelled: Callable[[], bool],
                requested_types: tuple[str, ...] = ()) -> Outcome:
    # The existing reader scores each PDF layer before rasterization and reuses encrypted checkpoints.
    pages = load_pages()
    plan = None
    threshold = get_active_live_threshold(db)

    def taught(kind: str):
        with session_factory() as session:
            return load_templates(session, kind)

    document = extract_version(pages, store, f"{tenant_id}/{document_id}/{version_id}",
                               taught_templates=taught, review_threshold=threshold,
                               requested_types=requested_types)
    if settings.workflow_enabled and settings.review_locked:
        from app.structured.general import short_financial_form
        from app.structured.planner import apply_plan, plan_pages
        if (document.classification.doc_type == "unrecognized" and len(pages) == 1
                and document.page_types.get(pages[0].page_num) == "unrecognized"
                and document.classification.sensitivity != "sensitive_pii" and short_financial_form(pages[0])):
            document.classification.doc_type = "dokumen_umum"
            document.page_types[pages[0].page_num] = "dokumen_umum"
        plan = plan_pages(pages, settings, cancelled, document=document)
        apply_plan(plan, document, pages, store, f"{tenant_id}/{document_id}/{version_id}")
    open_reader = None
    if settings.workflow_enabled and settings.qwen_vl_enabled:
        import time

        from app.structured.qwen import read_open

        def open_reader(page, rows, kind):  # each page gets its own budget; qwen_vl_max_pages bounds the total
            lines = [" ".join(w.text for w in row) for row in rows]
            return read_open(page, lines, kind, time.monotonic() + settings.qwen_vl_timeout_seconds)
    coverage = read_dynamic(document, pages, review_threshold=threshold, target=settings.reading_coverage_target,
                            open_reader=open_reader, max_model_pages=settings.qwen_vl_max_pages, cancelled=cancelled)
    reading = extract_layout(pages, document) if settings.workflow_enabled else None
    result = None
    if settings.agent_mode != "off":
        from app.agentic.graph import failed_run, run_agent
        from app.agentic.persistence import apply_decision
        try:
            result = run_agent(document, pages, tenant_id=tenant_id, document_id=document_id,
                               version_id=version_id, config=settings, cancelled=cancelled,
                               initial_candidates=plan.conflicts if plan else ())
        except Exception as exc:
            logger.warning("OCR refinement failed: %s", type(exc).__name__)
            result = failed_run(document, tenant_id, document_id, version_id, settings)
        if result.state.route != "cancelled":
            apply_decision(document, result.state)

    summary = None
    if reading is not None:
        with session_factory() as session:
            policy, revision = lookup(session, document.classification.doc_type)
        reasons = validate(document, reading, policy)
        summary = enrich(document, reading, policy, revision)
        if plan is not None:
            summary["structured"] = plan.report(settings.qwen_vl_enabled)
        summary["coverage"] = coverage
        summary.update(reasons=reasons, mode=settings.agent_mode, policy=policy.model_dump(),
                       attempts=len(result.state.history) if result else 0,
                       refinement=result.state.route if result else None)
        if reasons:
            document.status = "needs_review"
    return Outcome(document, result, summary, round(sum(p.processing_ms or 0 for p in pages), 2) or None)
