"""Plan schema extraction for each page. Only the application can accept a source span."""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Callable

from app.config import Settings
from app.extractors import ExtractedFieldCandidate, classify_document
from app.ingest_pipeline import ExtractedVersion, _save_crop
from app.ocr import PageInspectionResult
from app.security import EncryptedFileStore
from app.structured.evidence import Evidence, labelled, locate
from app.structured.qwen import MODEL, output_keys, select_fields
from app.structured.v1 import COLUMNS, VERSION


@dataclass
class Plan:
    proposals: list[tuple[str, str, Evidence, str]] = field(default_factory=list, repr=False)
    calls: list[dict] = field(default_factory=list)
    rejected: int = 0
    added: int = 0

    def report(self, enabled: bool) -> dict:
        return {"version": VERSION, "model": MODEL if enabled else None, "pages": self.calls,
                "added": self.added, "discarded": self.rejected}


def plan_pages(pages: list[PageInspectionResult], config: Settings, cancelled: Callable[[], bool],
               reader: Callable | None = None) -> Plan:
    """One bounded call per eligible page, before field extraction. No model-selected tools or SQL."""
    plan = Plan()
    reader = reader or select_fields
    deadline = time.monotonic() + config.qwen_vl_timeout_seconds
    available = config.qwen_vl_enabled
    for i, page in enumerate(pages):
        if cancelled():
            break
        kind = classify_document(page.full_text).doc_type
        if kind == "unrecognized":
            kind = "dokumen_umum"
        if kind not in COLUMNS or not page.words:
            plan.calls.append({"page": page.page_num, "state": "no_evidence"})
            continue
        labels = labelled(page, kind)
        plan.proposals.extend((kind, key, ev, "label") for key, ev in labels.items())
        if not config.qwen_vl_enabled:
            continue
        entry = {"page": page.page_num, "input": "vision" if page.rendered_image is not None else "text"}
        plan.calls.append(entry)
        if not available or i >= config.qwen_vl_max_pages or time.monotonic() >= deadline:
            entry["state"] = "skipped"
            continue
        started = time.monotonic()
        try:
            suggestions = reader(page, kind, deadline)
            entry["state"] = "completed"
        except Exception as exc:
            # Never log model exceptions, which can include the submitted payload.
            entry["state"] = "timeout" if isinstance(exc, TimeoutError) else "fallback"
            available = False
            continue
        finally:
            entry["ms"] = round((time.monotonic() - started) * 1000)
        for key, value in suggestions:
            if key not in output_keys(kind) or re.search(r"[0-9]{12,}", re.sub(r"\D", "", value)):
                plan.rejected += 1
                continue
            evidence = locate(page, value)
            if not evidence:
                plan.rejected += 1
                continue
            if key in labels:
                plan.rejected += int(labels[key].value != evidence.value)
                continue
            plan.proposals.append((kind, key, evidence, "qwen-vl"))
    return plan


def _member(document: ExtractedVersion, evidence: Evidence):
    y = (evidence.box[1] + evidence.box[3]) / 2
    matches = [row for row, _ in document.members if row.page_num == evidence.page and row.bbox
               and row.bbox[1] <= y <= row.bbox[3]]
    return matches[0] if len(matches) == 1 else None


def apply_plan(plan: Plan, document: ExtractedVersion, pages: list[PageInspectionResult],
               store: EncryptedFileStore, prefix: str) -> None:
    """Fill only empty slots. Discard duplicate fields, cross-page merges and ambiguous member rows."""
    by_number = {p.page_num: p for p in pages}
    grouped: dict[tuple[str, int | None], list[tuple]] = {}
    for kind, key, evidence, origin in plan.proposals:
        if kind != document.classification.doc_type or document.page_types.get(evidence.page) != kind:
            plan.rejected += 1
            continue
        member = None
        if key.startswith("anggota."):
            member = _member(document, evidence)
            if member is None:
                plan.rejected += 1
                continue
        elif kind in ("kk", "ktp", "npwp") and evidence.page != min(document.page_types):
            plan.rejected += 1
            continue
        grouped.setdefault((key, member.row_index if member else None), []).append((member, evidence, origin))

    for (key, _), candidates in grouped.items():
        if len(candidates) != 1:
            plan.rejected += len(candidates)
            continue
        member, evidence, origin = candidates[0]
        if member is not None:
            column = key.removeprefix("anggota.")
            if getattr(member, column):
                continue
            setattr(member, column, evidence.value)
            member.status = "perlu_verifikasi"
        else:
            if key in document.fields and document.fields[key][0].field_value:
                continue
            if key == "nomor_kk" and any(row.nik == evidence.value for row, _ in document.members):
                plan.rejected += 1
                continue
            page = by_number[evidence.page]
            item = ExtractedFieldCandidate(
                field_name=key, field_value=evidence.value, status="perlu_verifikasi",
                confidence=evidence.score, page_num=evidence.page, bbox=evidence.box, is_sensitive=True,
                schema_version=VERSION, ocr_engine=origin,
            )
            crop = _save_crop(store, prefix, f"mapped_{key}_p{evidence.page}", page.rendered_image, evidence.box)
            document.fields[key] = (item, crop)
        plan.added += 1
        document.status = "needs_review"
        if document.classification.sensitivity == "general":
            document.classification.sensitivity = "confidential"
