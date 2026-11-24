"""FastAPI dependencies backed by the application factory."""

from typing import Annotated

from fastapi import Depends, Request

from app.db import DatabaseManager
from app.ingest import IngestService
from app.rag import SearchAndRAGService
from app.security import EncryptedFileStore


def get_database(request: Request) -> DatabaseManager:
    return request.app.state.db


def get_file_store(request: Request) -> EncryptedFileStore:
    return request.app.state.store


def get_ingest_service(request: Request) -> IngestService:
    return request.app.state.ingest_service


def get_search_service(request: Request) -> SearchAndRAGService:
    return request.app.state.rag_service


Database = Annotated[DatabaseManager, Depends(get_database)]
FileStore = Annotated[EncryptedFileStore, Depends(get_file_store)]
Ingest = Annotated[IngestService, Depends(get_ingest_service)]
Search = Annotated[SearchAndRAGService, Depends(get_search_service)]
