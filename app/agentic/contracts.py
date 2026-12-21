"""Allow-listed metadata only. Never attach OCR text, user field labels, images or tracebacks."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal, get_args

from pydantic import BaseModel, ConfigDict, Field

from app import PIPELINE_VERSION
from app.agentic.language import ALIAS_VERSION, Language

GRAPH = "ocr-graph-1"
POLICY = "rules-2"
RetryField = Literal["nik", "tanggal_lahir", "tanggal_terbit", "tanggal_terdaftar", "nomor_npwp",
                     "nomor_sertifikat", "nomor_dokumen", "tanggal_dokumen", "total", "jatuh_tempo", "tenor"]
Action = Literal["region_pad", "region_contrast", "page_alternative", "local_visual"]
Route = Literal["adapt", "accept", "human_review", "incomplete", "failed", "cancelled"]
DocType = Literal["ktp", "kk", "npwp", "akta_lahir", "invoice_kesehatan", "sertifikat", "dokumen_umum",
                  "unrecognized", "dilewati"]
Mode = Literal["shadow", "assisted", "active"]
Code = Literal[
    "invalid_nik", "date_mismatch", "missing_evidence", "invalid_row", "required_missing",
    "unsupported_schema", "baseline_review", "low_contrast", "low_resolution", "blank",
    "model_missing", "no_region", "digital_page", "missing_image", "disabled", "language_unknown",
    "incompatible", "memory_limit", "previous_attempt", "no_feasible_action", "conflict",
    "unverified_candidate", "ambiguous_value", "budget", "timeout", "cancelled", "stagnation",
    "validated", "tool_error", "graph_error", "transient_error", "no_gain", "recovered",
    "policy_unapproved", "multiple_identities", "no_pages", "invalid_value", "unsupported_charset", "confirmed",
    "oversized_region", "small_region", "low_score", "new_strategy", "retry_transient",
]
Engine = Literal["ppocrv5_mobile", "ppocrv6_small", "ppocrv6_medium", "ocria_nano", "pdf_text_layer", "paddleocr_vl_1_6", "unavailable"]


def now() -> datetime:
    return datetime.now(timezone.utc)


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False, hide_input_in_errors=True)


class PageObservation(Contract):
    page: int = Field(ge=1)
    page_type: Literal["digital", "scan", "unreadable"]
    engine: Engine
    document_type: DocType
    language: Language
    width: float | None
    height: float | None
    native_quality: float
    contrast: float | None
    blur: float | None
    ink_ratio: float | None
    skew: float
    orientation: int
    perspective_corrected: bool
    tables: int
    words: int
    processing_ms: float
    baseline_region_reads: int = 0
    problems: tuple[Code, ...]


class Capability(Contract):
    action: Action
    engine: Engine
    available: bool
    reason: Code | None = None
    device: Literal["cpu", "gpu", "loopback"]
    languages: tuple[Language, ...] = ()
    target: Literal["nik"] = "nik"
    targets: tuple[RetryField, ...] = get_args(RetryField)


class ActionPlan(Contract):
    action: Action
    page: int
    field: RetryField = "nik"
    fingerprint: str = Field(pattern="^[0-9a-f]{64}$")
    reasons: tuple[Code, ...]
    area_ratio: float | None = Field(None, gt=0, le=1)


class ReflectionRecord(Contract):
    iteration: int
    plan: ActionPlan
    outcome: Code
    previous_quality: int
    resulting_quality: int
    duration_ms: float


class FinalDecision(Contract):
    status: Route
    reason: Code
    review_required: bool
    resolved: int
    unresolved: int
    recovered: int
    duration_ms: float | None
    failures: tuple[Code, ...]


class DocumentAgentState(Contract):
    run_id: str
    tenant_id: str
    document_id: str
    version_id: str
    mode: Mode
    pipeline_version: str = PIPELINE_VERSION
    graph_version: str = GRAPH
    policy_version: str = POLICY
    alias_version: str = ALIAS_VERSION
    document_type: DocType
    language: Language = "unknown"
    pages: tuple[PageObservation, ...] = ()
    capabilities: tuple[Capability, ...] = ()
    diagnoses: tuple[Code, ...] = ()
    excluded: tuple[Code, ...] = ()
    choices: tuple[ActionPlan, ...] = ()
    plan: ActionPlan | None = None
    history: tuple[ReflectionRecord, ...] = ()
    remaining_actions: int = 0
    stop: Code | None = None
    route: Route = "adapt"
    decision: FinalDecision | None = None
    started_at: datetime = Field(default_factory=now)
    updated_at: datetime = Field(default_factory=now)
