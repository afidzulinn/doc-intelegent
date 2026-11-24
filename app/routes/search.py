"""HTTP query endpoint and the permission check after inference."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException

from app.routes.auth import CurrentPrincipal, current_permissions, require_perm
from app.routes.dependencies import Database, Search
from app.routes.schemas import QueryRequest

router = APIRouter()


@router.post("/query")
def query_documents(
    db_mgr: Database,
    rag_service: Search,
    req: QueryRequest,
    principal: CurrentPrincipal,
) -> dict[str, Any]:
    require_perm(principal, "search:query")
    result = rag_service.answer_question(
        principal=principal,
        question=req.question,
        document_id=req.document_id,
        top_k=req.top_k,
        retrieval_mode=req.retrieval_mode,
        context_reduction=req.context_reduction,
    )
    if current_permissions(db_mgr, principal).permissions != principal.permissions:
        raise HTTPException(status_code=403, detail="Izin berubah selama pencarian")
    return result
