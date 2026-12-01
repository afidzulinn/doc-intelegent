"""The path a document took through the pipeline, for the Alur page."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException

from app import api_reference
from app.document_flow import document_flow
from app.routes.auth import CurrentPrincipal, require_perm
from app.routes.dependencies import Database

router = APIRouter()


@router.get("/{document_id}/flow", **api_reference.DOCUMENT_FLOW)
def get_document_flow(db_mgr: Database, document_id: str, principal: CurrentPrincipal) -> dict[str, Any]:
    require_perm(principal, "doc:read")
    flow = document_flow(db_mgr, principal, document_id)
    if flow is None:
        raise HTTPException(status_code=404, detail="Dokumen tidak ditemukan atau akses ditolak")
    return flow
