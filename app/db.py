"""PostgreSQL database manager with Alembic migrations and NOBYPASSRLS Row-Level Security."""

from __future__ import annotations

import contextlib
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterator
from urllib.parse import urlparse, urlunparse

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.config import REPO_ROOT, settings

if TYPE_CHECKING:
    from app.security import Principal


def _build_app_url_from_owner(owner_url: str, app_user: str, app_password: str) -> str:
    parsed = urlparse(owner_url)
    host = parsed.hostname or "127.0.0.1"
    port = f":{parsed.port}" if parsed.port else ""
    netloc = f"{app_user}:{app_password}@{host}{port}"
    return urlunparse((parsed.scheme, netloc, parsed.path, parsed.params, parsed.query, parsed.fragment))


class DatabaseManager:
    """Manages owner engine (migrations only) and non-owner NOBYPASSRLS app engine (runtime queries)."""

    def __init__(
        self,
        owner_url: str | None = None,
        app_url: str | None = None,
        app_password: str | None = None,
    ) -> None:
        self.owner_url = owner_url or settings.database_owner_url
        self.app_password = app_password or settings.database_app_password
        self.app_url = app_url or _build_app_url_from_owner(self.owner_url, "docintel_app", self.app_password)

        self.owner_engine: Engine = create_engine(self.owner_url, pool_pre_ping=True)
        self._owner_session_factory = sessionmaker(bind=self.owner_engine, expire_on_commit=False)

        self.app_engine: Engine | None = None
        self._app_session_factory: sessionmaker[Session] | None = None
        self._bootstrapped = False

    def _init_app_engine(self) -> None:
        if self.app_engine is not None:
            return
        self.app_engine = create_engine(self.app_url, pool_pre_ping=True)
        self._app_session_factory = sessionmaker(bind=self.app_engine, expire_on_commit=False)

    def run_migrations_and_bootstrap(self) -> None:
        alembic_cfg = Config(str(REPO_ROOT / "alembic.ini"))
        alembic_cfg.set_main_option("script_location", str(REPO_ROOT / "migrations"))
        alembic_cfg.set_main_option("sqlalchemy.url", self.owner_url)
        command.upgrade(alembic_cfg, "head")

        # Synchronize docintel_app password and enforce NOBYPASSRLS
        escaped_pw = self.app_password.replace("'", "''")
        with self.owner_engine.begin() as conn:
            conn.execute(
                text(
                    f"""
                    DO $$
                    BEGIN
                      IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'docintel_app') THEN
                        CREATE ROLE docintel_app LOGIN PASSWORD '{escaped_pw}' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
                      ELSE
                        ALTER ROLE docintel_app WITH LOGIN PASSWORD '{escaped_pw}' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
                      END IF;
                    END
                    $$;
                    """
                )
            )
            conn.execute(text("GRANT USAGE ON SCHEMA public TO docintel_app"))
            conn.execute(
                text("GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO docintel_app")
            )
            conn.execute(text("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO docintel_app"))

        self._init_app_engine()
        self._bootstrapped = True

    @contextlib.contextmanager
    def owner_session(self) -> Iterator[Session]:
        """Administrative session for migrations, worker queue claim, and test verification ONLY."""
        session = self._owner_session_factory()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    @contextlib.contextmanager
    def app_session(
        self,
        user_id: str,
        tenant_id: str,
        allow_sensitive_pii: bool = False,
        allow_confidential: bool = False,
        is_ingest_worker: bool = False,
        allow_unmasked: bool = False,
    ) -> Iterator[Session]:
        """Transaction-scoped session running as docintel_app (NOBYPASSRLS) with PostgreSQL RLS active."""
        if not self._bootstrapped or self._app_session_factory is None:
            self._init_app_engine()
        assert self._app_session_factory is not None
        session = self._app_session_factory()
        try:
            session.execute(
                text(
                    """
                    SELECT
                      set_config('app.current_user_id', :uid, true),
                      set_config('app.current_tenant_id', :tid, true),
                      set_config('app.allow_sensitive_pii', :pii, true),
                      set_config('app.allow_confidential', :conf, true),
                      set_config('app.allow_unmasked', :unmasked, true),
                      set_config('app.is_ingest_worker', :wrk, true)
                    """
                ),
                {
                    "uid": str(user_id),
                    "tid": str(tenant_id),
                    "pii": "true" if allow_sensitive_pii else "false",
                    "conf": "true" if allow_confidential else "false",
                    "unmasked": "true" if allow_unmasked else "false",
                    "wrk": "true" if is_ingest_worker else "false",
                },
            )
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def principal_session(self, principal: Principal) -> contextlib.AbstractContextManager[Session]:
        """Open an RLS session using the authenticated principal's permissions."""
        return self.app_session(
            user_id=principal.user_id,
            tenant_id=principal.tenant_id,
            allow_sensitive_pii=principal.allow_sensitive_pii,
            allow_confidential=principal.allow_confidential,
            allow_unmasked=principal.allow_unmasked_nik,
        )

    def record_audit_event(
        self,
        actor_id: str,
        action: str,
        tenant_id: str,
        document_id: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        safe_meta = {}
        for k, v in (metadata or {}).items():
            if k in {"ocr_text", "prompt", "nik", "image_bytes", "raw_bytes"}:
                continue
            safe_meta[k] = v
        with self.app_session(
            user_id=actor_id,
            tenant_id=tenant_id,
            allow_sensitive_pii=True,
            allow_confidential=True,
            is_ingest_worker=True,
        ) as s:
            s.execute(
                text(
                    """
                    INSERT INTO audit_events (id, actor_id, action, document_id, tenant_id, metadata_safe_json, created_at)
                    VALUES (:id, :actor, :action, :doc_id, :tid, CAST(:meta AS jsonb), :ts)
                    """
                ),
                {
                    "id": str(uuid.uuid4()),
                    "actor": actor_id,
                    "action": action,
                    "doc_id": document_id,
                    "tid": tenant_id,
                    "meta": json.dumps(safe_meta),
                    "ts": datetime.now(timezone.utc),
                },
            )

    def truncate_all_for_test(self) -> None:
        with self.owner_engine.begin() as conn:
            conn.execute(
                text(
                    """
                    TRUNCATE TABLE
                      workflow_rules,
                      workflow_runs,
                      shadow_comparisons,
                      automl_runs,
                      model_versions,
                      training_labels,
                      field_regions,
                      review_history,
                      kk_members,
                      extracted_fields,
                      document_pages,
                      ingest_jobs,
                      document_versions,
                      documents,
                      audit_events,
                      access_revocations,
                      users
                    RESTART IDENTITY CASCADE
                    """
                )
            )
