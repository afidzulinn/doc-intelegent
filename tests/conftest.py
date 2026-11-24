"""Shared pytest fixtures for PostgreSQL + pgvector + RLS and temporary encrypted storage."""

from __future__ import annotations

from pathlib import Path
from typing import Iterator

import pgserver
import pytest

from app.db import DatabaseManager


@pytest.fixture(scope="session")
def pg_server_uri(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    pg_dir = tmp_path_factory.mktemp("pgdata")
    srv = pgserver.get_server(str(pg_dir))
    try:
        uri = srv.get_uri()
        if uri.startswith("postgresql://"):
            uri = uri.replace("postgresql://", "postgresql+psycopg://", 1)
        yield uri
    finally:
        srv.cleanup()


@pytest.fixture()
def pg_db(pg_server_uri: str) -> DatabaseManager:
    mgr = DatabaseManager(owner_url=pg_server_uri, app_password="test_app_secret_pw")
    mgr.run_migrations_and_bootstrap()
    mgr.truncate_all_for_test()
    return mgr
