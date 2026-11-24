"""FastAPI application factory and route registration."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import FastAPI, Request, Response

from app.config import settings
from app.db import DatabaseManager
from app.inference import LLMClientProtocol
from app.ingest import IngestService
from app.rag import SearchAndRAGService
from app.routes import auth, documents, review, search
from app.routes.schemas import (
    LoginRequest as LoginRequest,
    QueryRequest as QueryRequest,
    ReviewPatchRequest as ReviewPatchRequest,
    RevokeAccessRequest as RevokeAccessRequest,
)
from app.security import EncryptedFileStore


async def disable_document_response_caching(
    request: Request,
    call_next: Callable[[Request], Awaitable[Response]],
) -> Response:
    response = await call_next(request)
    if request.url.path.startswith("/api/v1/"):
        response.headers["Cache-Control"] = "no-store"
    return response


def create_app(
    db: DatabaseManager | None = None,
    store: EncryptedFileStore | None = None,
    llm_client: LLMClientProtocol | None = None,
) -> FastAPI:
    db_mgr = db or DatabaseManager()
    file_store = store or EncryptedFileStore(settings.private_storage_dir)

    app = FastAPI(
        title="Local Document Intelligence API",
        version="0.1.0",
        description="Airgapped KTP, KK, Certificate & Corporate RAG API with PostgreSQL RLS",
    )
    app.state.db = db_mgr
    app.state.store = file_store
    app.state.ingest_service = IngestService(db=db_mgr, store=file_store)
    app.state.rag_service = SearchAndRAGService(db=db_mgr, llm_client=llm_client)
    app.middleware("http")(disable_document_response_caching)

    app.add_api_route("/health", health, methods=["GET"])
    app.include_router(auth.router, prefix="/api/v1")
    app.include_router(documents.router, prefix="/api/v1/documents")
    app.include_router(review.router, prefix="/api/v1/documents")
    app.include_router(search.router, prefix="/api/v1")
    return app


def health() -> dict[str, Any]:
    return {"status": "ok", "offline_mode": settings.offline_mode}
