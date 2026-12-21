"""Plan schema extraction for each page. Only the application can accept a source span."""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Callable

from app.config import Settings
from app.agentic.normalization import ProtectedCandidate
from app.extractors import ExtractedFieldCandidate, classify_document
from app.ingest_pipeline import ExtractedVersion, _save_crop
from app.ktp_row import normalized_gender
from app.ocr import PageInspectionResult
from app.security import EncryptedFileStore
from app.structured.evidence import Evidence, labelled, locate
from app.structured.general import read_general
from app.structured.qwen import MODEL, output_keys, select_fields
from app.structured.v1 import COLUMNS, VERSION


@dataclass
class Plan:
    proposals: list[tuple[str, str, Evidence, str]] = field(default_factory=list, repr=False)
    calls: list[dict] = field(default_factory=list)
    rejected: int = 0
    added: int = 0
    qwen_added: int = 0
    conflicts: list[ProtectedCandidate] = field(default_factory=list, repr=False)
    unreadable_totals: list[Evidence] = field(default_factory=list, repr=False)

    def report(self, enabled: bool) -> dict:
        return {"version": VERSION, "model": MODEL if enabled else None, "pages": self.calls,
                "added": self.added, "qwen_added": self.qwen_added, "discarded": self.rejected,
                "conflicts": len({c.field_name for c in self.conflicts})}


def _check_distinct_sources(plan: Plan, start: int) -> None:
    """One source span cannot represent both a purpose and country, or both date roles."""
    competing = {"tujuan": "negara_tujuan", "negara_tujuan": "tujuan",
                 "tanggal_dokumen": "jatuh_tempo", "jatuh_tempo": "tanggal_dokumen"}
    proposals = plan.proposals[start:]
    # locate() already requires a unique occurrence on this page. Keep a local reading
    # over the competing model suggestion. With two model-only roles, drop both.
    spans = {(key, ev.value) for _, key, ev, _ in proposals}
    kept = []
    for candidate in proposals:
        _, key, ev, origin = candidate
        if origin == "qwen-vl" and (competing.get(key), ev.value) in spans:
            plan.rejected += 1
        else:
            kept.append(candidate)
    plan.proposals[start:] = kept


def plan_pages(pages: list[PageInspectionResult], config: Settings, cancelled: Callable[[], bool],
               reader: Callable | None = None, *, document: ExtractedVersion | None = None) -> Plan:
    """Use page classifications from the baseline and spend the VLM budget only on actual calls."""
    plan = Plan()
    reader = reader or select_fields
    deadline = time.monotonic() + config.qwen_vl_timeout_seconds
    available = config.qwen_vl_enabled
    calls = 0
    for page in pages:
        if cancelled():
            break
        kind = (document.page_types.get(page.page_num) if document is not None
                else classify_document(page.full_text).doc_type)
        if document is None and kind == "unrecognized":
            kind = "dokumen_umum"
        if not page.words:
            plan.calls.append({"page": page.page_num, "state": "no_evidence"})
            continue
        # ponytail: structured-2 kinds (akta_lahir, invoice_kesehatan) use their own readers only;
        # add them here after their Qwen prompts are checked on labelled samples.
        if kind not in COLUMNS or (document and document.classification.doc_type != kind):
            plan.calls.append({"page": page.page_num, "state": "unmapped"})
            continue
        start = len(plan.proposals)
        labels = labelled(page, kind)
        plan.proposals.extend((kind, key, ev, "label") for key, ev in labels.items())
        entry = {"page": page.page_num, "state": "local", "labels": len(labels), "narrative": 0}
        if document is not None and kind == "dokumen_umum":
            local = read_general(page)
            for key, ev, origin in local.matches:
                plan.proposals.append((kind, key, ev, origin))
                entry["labels" if origin == "label" else "narrative"] += 1
            plan.rejected += local.rejected
            plan.unreadable_totals.extend(local.unreadable_totals)
            entry["unreadable_totals"] = len(local.unreadable_totals)
            entry["limited"] = local.limited
        plan.calls.append(entry)
        if not config.qwen_vl_enabled:
            continue
        if not available or calls >= config.qwen_vl_max_pages or time.monotonic() >= deadline:
            entry["state"] = "skipped"
            continue
        entry["input"] = "vision" if page.rendered_image is not None else "text"
        calls += 1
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
            if key not in output_keys(kind) or len(re.sub(r"\D", "", value)) >= 12:
                plan.rejected += 1
                continue
            # A single letter elsewhere on the card cannot fill an empty blood group.
            if kind == "ktp" and ((key == "golongan_darah" and key not in labels)
                                  or (key == "jenis_kelamin" and not normalized_gender(value))):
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
        if kind == "dokumen_umum":
            _check_distinct_sources(plan, start)
    return plan


def _member(document: ExtractedVersion, evidence: Evidence):
    y = (evidence.box[1] + evidence.box[3]) / 2
    matches = [row for row, _ in document.members if row.page_num == evidence.page and row.bbox
               and row.bbox[1] <= y <= row.bbox[3]]
    return matches[0] if len(matches) == 1 else None


def _general_value(plan: Plan, key: str, candidates: list[tuple]) -> tuple | None:
    """Consolidate repeated readings, retaining contradictory evidence only in the sealed store."""
    unique = {}
    for candidate in candidates:
        _, ev, origin = candidate
        value = ev.value.casefold()
        if key == "mata_uang" and value in ("rp", "rp.", "idr"):
            value = "idr"
        if value not in unique or (origin != "qwen-vl" and unique[value][2] == "qwen-vl"):
            unique[value] = candidate
    if len(unique) == 1:
        return next(iter(unique.values()))
    for _, ev, _ in unique.values():
        plan.conflicts.append(ProtectedCandidate(
            field_name=key, label=key.replace("_", " "), raw=ev.value, normalized=ev.value,
            language="unknown", page=ev.page, bbox=ev.box, score=ev.score, status="conflicting", source="structured",
        ))
    return None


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

    if (document.classification.doc_type == "dokumen_umum" and "total" not in document.fields
            and ("total", None) not in grouped and len(plan.unreadable_totals) == 1):
        anchor = plan.unreadable_totals[0]
        crop = _save_crop(store, prefix, f"unread_total_p{anchor.page}", by_number[anchor.page].rendered_image, anchor.box)
        document.fields["total"] = (ExtractedFieldCandidate(
            "total", None, "perlu_verifikasi", anchor.score, anchor.page, bbox=anchor.box,
            is_sensitive=True, schema_version=VERSION, ocr_engine="label",
        ), crop)
        document.status = "needs_review"
        if document.classification.sensitivity == "general":
            document.classification.sensitivity = "confidential"

    for (key, _), candidates in grouped.items():
        if document.classification.doc_type == "dokumen_umum":
            if key in document.fields and document.fields[key][0].field_value:
                continue
            result = _general_value(plan, key, candidates)
            if result is None:
                # No selected value or single evidence box until a reviewer resolves the conflict.
                document.fields[key] = (ExtractedFieldCandidate(
                    key, None, "perlu_verifikasi", 0., candidates[0][1].page,
                    is_sensitive=True, schema_version=VERSION, ocr_engine="conflict",
                ), None)
                document.status = "needs_review"
                if document.classification.sensitivity == "general":
                    document.classification.sensitivity = "confidential"
                continue
            member, evidence, origin = result
        elif len(candidates) != 1:
            plan.rejected += len(candidates)
            continue
        else:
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
        if origin == "qwen-vl":
            plan.qwen_added += 1
        document.status = "needs_review"
        if document.classification.sensitivity == "general":
            document.classification.sensitivity = "confidential"
