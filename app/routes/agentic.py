"""Observation and authorized review of local OCR refinement."""

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.agentic import reporting
from app.agentic.contracts import GRAPH, POLICY
from app.agentic.tools import capabilities
from app.api_reference import operation
from app.config import settings
from app.learning.feedback import coverage
from app.routes.auth import CurrentPrincipal, require_perm
from app.routes.dependencies import Database, FileStore

router = APIRouter()


@router.get("/documents/{document_id}/agent-runs", **operation(
    "Dokumen", "Riwayat OCR adaptif", "Keputusan, metrik, dan langkah aman untuk versi aktif.",
    permission="doc:read", errors=(404,)))
def runs(document_id: str, db: Database, principal: CurrentPrincipal) -> dict:
    require_perm(principal, "doc:read")
    with db.principal_session(principal) as session:
        return reporting.document_run(session, document_id)


_review = operation("Review", "Kandidat dengan bukti", "Nilai asli dan normalisasi untuk petugas berizin penuh.",
                    permission="doc:review", errors=(404,))
_CANDIDATE_PERMISSIONS = ["doc:read", "doc:review", "pii:read_sensitive", "pii:read_unmasked", "confidential:read"]
_review["openapi_extra"]["x-required-permissions"] = _CANDIDATE_PERMISSIONS


@router.get("/agent-runs/{run_id}/candidates", **_review)
def get_candidates(run_id: str, db: Database, store: FileStore, principal: CurrentPrincipal) -> dict:
    for permission in _CANDIDATE_PERMISSIONS:
        require_perm(principal, permission)
    with db.principal_session(principal) as session:
        document_id, fields = reporting.candidates(session, store, run_id)
    db.record_audit_event(principal.user_id, "agent.candidates.read", principal.tenant_id, document_id,
                          {"run_id": run_id})
    return {"candidates": fields}


class ReviewAction(BaseModel):
    action: reporting.Disposition


@router.post("/agent-runs/{run_id}/review", **operation(
    "Review", "Tandai hasil pemrosesan", "Tolak hasil, tandai tidak terbaca, atau minta salinan baru.",
    permission="doc:review", errors=(404, 409, 422)))
def review(run_id: str, req: ReviewAction, db: Database, principal: CurrentPrincipal) -> dict:
    require_perm(principal, "doc:review")
    with db.principal_session(principal) as session:
        return reporting.review_run(session, principal, run_id, req.action)


@router.get("/agent-capabilities", **operation(
    "Operasional", "Ketersediaan alat lokal", "Mode, kebijakan dan prasyarat alat tanpa memuat model.",
    permission="doc:read"))
def catalog(principal: CurrentPrincipal) -> dict:
    require_perm(principal, "doc:read")
    return {"mode": settings.agent_mode, "graph": GRAPH, "policy": POLICY, "capabilities": capabilities(settings),
            "learned_policy": "pending_approval" if settings.agent_learned_policy_enabled else "disabled"}


@router.get("/learning/strategy-performance", **operation(
    "AutoML", "Kinerja strategi OCR", "Percobaan dan kandidat yang lolos pemeriksaan format, dipisah menurut mode.",
    permission="doc:review"))
def performance(db: Database, principal: CurrentPrincipal) -> dict:
    require_perm(principal, "doc:review")
    with db.principal_session(principal) as session:
        return reporting.performance(session)


@router.get("/learning/calibration", **operation(
    "AutoML", "Cakupan tinjauan", "Status kalibrasi dan koreksi sampel audit untuk versi aktif.",
    permission="doc:review"))
def calibration(db: Database, principal: CurrentPrincipal) -> dict:
    require_perm(principal, "doc:review")
    with db.principal_session(principal) as session:
        return coverage(session)


@router.post("/jobs/{job_id}/cancel", **operation(
    "Dokumen", "Batalkan pekerjaan unggahan", "Pemilik dapat membatalkan sebelum publikasi pada mode adaptif.",
    permission="doc:upload", errors=(404, 409)))
def cancel(job_id: str, db: Database, principal: CurrentPrincipal) -> dict:
    require_perm(principal, "doc:upload")
    if settings.agent_mode == "off":
        raise HTTPException(409, "Pemrosesan adaptif tidak aktif")
    with db.principal_session(principal) as session:
        result = reporting.cancel_job(session, principal, job_id)
    db.record_audit_event(principal.user_id, "job.cancel", principal.tenant_id, metadata={"job_id": job_id})
    return result
