"""FastAPI application factory and route registration."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import FastAPI, Request, Response

from app import api_reference
from app.config import settings
from app.db import DatabaseManager
from app.ingest import IngestService
from app.routes import agentic, auth, catalog, documents, flow, ml, quality, regions, review, swagger, system, web_ui, workflow
from app.routes.schemas import (
    LoginRequest as LoginRequest,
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
    if path in {"/", "/dokumen", "/alur"}:
        response.headers["Content-Security-Policy"] = "frame-ancestors 'none'"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Cache-Control"] = "no-store"
    if path.startswith("/api/v1/"):
        response.headers["Cache-Control"] = "no-store"
    if path == "/docs" or path.startswith("/docs/") or path == "/openapi.json":
        swagger.docs_response_headers(response)
    return response


def create_app(db: DatabaseManager | None = None, store: EncryptedFileStore | None = None) -> FastAPI:
    db_mgr = db or DatabaseManager()
    file_store = store or EncryptedFileStore(settings.private_storage_dir)

    app = FastAPI(
        title="Local Document Processing API",
        version="0.2.0",
        description="Offline extraction of data from scanned and digital documents (KTP, KK, certificates, unknown documents) with PostgreSQL RLS and human review",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        openapi_tags=api_reference.TAGS,
    )
    app.state.db = db_mgr
    app.state.store = file_store
    app.state.ingest_service = IngestService(db=db_mgr, store=file_store)
    app.middleware("http")(disable_document_response_caching)

    app.add_api_route("/health", health, methods=["GET"], **api_reference.HEALTH)
    app.include_router(swagger.router)
    app.include_router(auth.router, prefix="/api/v1")
    app.include_router(documents.router, prefix="/api/v1/documents")
    app.include_router(review.router, prefix="/api/v1/documents")
    app.include_router(flow.router, prefix="/api/v1/documents")
    app.include_router(regions.document_router, prefix="/api/v1/documents")
    app.include_router(regions.lessons_router, prefix="/api/v1/lessons")
    app.include_router(catalog.router, prefix="/api/v1")
    app.include_router(quality.router, prefix="/api/v1")
    app.include_router(ml.router, prefix="/api/v1")
    app.include_router(agentic.router, prefix="/api/v1")
    app.include_router(system.router, prefix="/api/v1")
    app.include_router(workflow.router, prefix="/api/v1")
    app.include_router(web_ui.router)
    return app


def health() -> dict[str, Any]:
    return {"status": "ok", "offline_mode": settings.offline_mode}
