"""Publish safe run summaries and protected evidence in the version transaction."""

from __future__ import annotations

from typing import TYPE_CHECKING

from pydantic import TypeAdapter
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.agentic.contracts import DocumentAgentState
from app.agentic.normalization import ProtectedCandidate
from app.agentic.observation import REQUIRED
from app.ingest_pipeline import ExtractedVersion
from app.security import EncryptedFileStore

if TYPE_CHECKING:
    from app.agentic.graph import RunResult

CANDIDATES = TypeAdapter(list[ProtectedCandidate])


def apply_decision(document: ExtractedVersion, state: DocumentAgentState) -> None:
    """Only active rules may escalate. An OCR suggestion never replaces identity data."""
    if state.mode == "shadow":
        return
    # Keep the original encrypted evidence. Letter-to-digit guesses are not extracted values.
    for item, _ in document.fields.values():
        if item.identifier_inferred or item.identifier_conflict:
            if item.identifier_inferred:
                item.field_value = None
            item.status = "perlu_verifikasi"
            document.status = "needs_review"
    for member, _ in document.members:
        if member.identifier_inferred:
            member.nik = None
            member.row_valid = False
            member.status = "perlu_verifikasi"
            document.status = "needs_review"
    if state.mode == "assisted" and state.route in {"failed", "incomplete"}:
        document.status = "needs_review"
    if state.mode != "active" or not state.decision or not state.decision.review_required:
        return
    document.status = "needs_review"
    for name in REQUIRED.get(document.classification.doc_type, ()):
        if name not in document.fields:
            continue
        item, _ = document.fields[name]
        if (not item.field_value or not item.bbox or
                name == "nik" and {"invalid_nik", "date_mismatch", "conflict", "multiple_identities"}.intersection(state.diagnoses)):
            item.status = "perlu_verifikasi"
    for member, _ in document.members:
        if not member.row_valid or "invalid_row" in state.diagnoses:
            member.status = "perlu_verifikasi"


def persist(session: Session, store: EncryptedFileStore, result: RunResult) -> None:
    state = result.state
    assert state.decision is not None and state.route not in {"adapt", "cancelled"}
    encrypted = None
    if state.mode != "shadow" and result.candidates:
        encrypted = store.seal(state.run_id.encode() + b"\n" + CANDIDATES.dump_json(result.candidates))
    session.execute(text("""
        INSERT INTO agent_runs (id, tenant_id, document_id, version_id, summary, encrypted_candidates)
        VALUES (:id, :tenant, :document, :version, CAST(:summary AS jsonb), :sealed)
    """), {
        "id": state.run_id, "tenant": state.tenant_id, "document": state.document_id, "version": state.version_id,
        "summary": state.model_dump_json(exclude={"tenant_id", "plan", "choices"}), "sealed": encrypted,
    })


def evidence(store: EncryptedFileStore, run_id: str, blob: bytes | None) -> list[ProtectedCandidate]:
    if not blob:
        return []
    scope, _, payload = store.unseal(bytes(blob)).partition(b"\n")
    if scope != run_id.encode():
        raise ValueError("Wrong evidence scope")
    return CANDIDATES.validate_json(payload)
