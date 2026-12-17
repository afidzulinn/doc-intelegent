"""Bounded document specialists. Raw text, word geometry and candidates stay in memory."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.canonical.tables import extract_tables_from_words
from app.document_reading import extract_generic_pairs
from app.ingest_pipeline import ExtractedVersion
from app.ocr import PageInspectionResult
from app.ocr_engines import active_engine
from app.workflow.policy import Rule


@dataclass
class Reading:
    pages: list[dict] = field(default_factory=list)
    labels: set[str] = field(default_factory=set)
    total_words: int = 0


def extract_layout(pages: list[PageInspectionResult], document: ExtractedVersion) -> Reading:
    """Layout is additive. Text and raster pages can both contain tables."""
    reading = Reading()
    for page in pages:
        pairs = extract_generic_pairs(page.full_text, page_num=page.page_num)
        tables = extract_tables_from_words(page.words, page_num=page.page_num)
        reading.labels.update(p["label"].casefold() for p in pairs)
        reading.total_words += len(page.words)
        markers = page.applied_preprocess
        hybrid = "hybrid_pdf" in markers or "hybrid_unread" in markers
        unavailable = page.extraction_method == "unavailable" or "ocr_unavailable" in markers
        lane = "text" if page.extraction_method == "digital_text" else "ocr"
        reading.pages.append({
            "number": page.page_num, "kind": document.page_types.get(page.page_num, "unrecognized"),
            "lane": "hybrid" if hybrid else lane,
            "engine": active_engine().key if lane == "ocr" and not unavailable else None,
            "unread_image": "hybrid_unread" in markers, "ocr_unavailable": unavailable,
            "layout": bool(page.words), "words": len(page.words),
            "pairs": len(pairs), "tables": len(tables),
        })
    for key, (item, _) in document.fields.items():
        if item.field_value:
            reading.labels.update((key.casefold(), key.replace("_", " ").casefold()))
    return reading


def validate(document: ExtractedVersion, reading: Reading, policy: Rule) -> list[str]:
    reasons = []
    if document.status != "ready":
        reasons.append("baseline_review")
    if not reading.pages or any(p["words"] == 0 for p in reading.pages):
        reasons.append("empty_page")
    if any(p.get("ocr_unavailable") for p in reading.pages):
        reasons.append("ocr_unavailable")
    if any(p.get("unread_image") for p in reading.pages):
        reasons.append("unread_image")
    elif any(p.get("lane") == "hybrid" for p in reading.pages):
        # The visual router has no operational calibration yet.
        reasons.append("hybrid_check")
    if reading.total_words < policy.min_words:
        reasons.append("word_count")
    if len({p["kind"] for p in reading.pages if p["kind"] != "unrecognized"}) > 1:
        reasons.append("mixed_documents")
    if any(label not in reading.labels for label in policy.required_labels):
        reasons.append("required_labels")
    if policy.min_score:
        scores = [item.confidence for item, _ in document.fields.values() if item.field_value]
        scores.extend(member.confidence for member, _ in document.members)
        if not scores or any(score is None or score < policy.min_score for score in scores):
            reasons.append("score")
    if policy.manual:
        reasons.append("manual")
    return reasons


def enrich(document: ExtractedVersion, reading: Reading, policy: Rule, revision: int) -> dict[str, Any]:
    """Business context is separate from source values. No guessing or overwriting."""
    return {
        "kind": document.classification.doc_type, "team": policy.team,
        "team_status": "configured" if policy.team else "not_configured",
        "rule_revision": revision, "queue": policy.queue,
        "pages": reading.pages, "words": reading.total_words,
        "fields": len(document.fields), "members": len(document.members),
        "tables": sum(p["tables"] for p in reading.pages),
        "pairs": sum(p["pairs"] for p in reading.pages),
    }
