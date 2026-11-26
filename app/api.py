"""FastAPI application factory and route registration."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import FastAPI, Request, Response

from app import api_reference
from app.config import settings
from app.db import DatabaseManager
from app.inference import LLMClientProtocol
from app.ingest import IngestService
from app.llama_manager import LlamaServerManager
from app.rag import SearchAndRAGService
from app.routes import auth, benchmarks, documents, eval_and_training, review, search, swagger, web_ui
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
    path = request.scope["path"].removeprefix(request.scope.get("root_path", ""))
    if path.startswith("/api/v1/"):
        response.headers["Cache-Control"] = "no-store"
    if path == "/docs" or path.startswith("/docs/") or path == "/openapi.json":
        swagger.docs_response_headers(response)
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
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        openapi_tags=api_reference.TAGS,
    )
    app.state.db = db_mgr
    app.state.store = file_store
    app.state.ingest_service = IngestService(db=db_mgr, store=file_store)
    app.state.rag_service = SearchAndRAGService(db=db_mgr, llm_client=llm_client)
    app.state.llama_manager = LlamaServerManager()
    app.middleware("http")(disable_document_response_caching)

    app.add_api_route("/health", health, methods=["GET"], **api_reference.HEALTH)
    app.include_router(swagger.router)
    app.include_router(auth.router, prefix="/api/v1")
    app.include_router(documents.router, prefix="/api/v1/documents")
    app.include_router(review.router, prefix="/api/v1/documents")
    app.include_router(search.router, prefix="/api/v1")
    app.include_router(eval_and_training.router, prefix="/api/v1")
    app.include_router(benchmarks.router, prefix="/api/v1")
    app.include_router(web_ui.router)
    return app


def health() -> dict[str, Any]:
    return {"status": "ok", "offline_mode": settings.offline_mode}
