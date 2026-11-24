"""TDD tests for PostgreSQL schema migrations, NOBYPASSRLS role, and Row-Level Security."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text

from app.db import DatabaseManager


def test_alembic_migrations_and_rls_enforce_tenant_and_sensitivity_isolation(pg_db: DatabaseManager) -> None:
    # Verify docintel_app role exists and does NOT have BYPASSRLS or SUPERUSER
    with pg_db.owner_session() as session:
        row = session.execute(
            text("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = 'docintel_app'")
        ).one()
        assert row.rolsuper is False
        assert row.rolbypassrls is False

    doc_hr_id = str(uuid.uuid4())
    ver_hr_id = str(uuid.uuid4())
    doc_general_id = str(uuid.uuid4())
    ver_general_id = str(uuid.uuid4())

    # Insert two documents inside tenant 'corp-a': one sensitive_pii (KTP), one general (sertifikat)
    # and one document in tenant 'corp-b'
    doc_other_tenant = str(uuid.uuid4())
    with pg_db.app_session(
        user_id="u-hr",
        tenant_id="corp-a",
        allow_sensitive_pii=True,
        is_ingest_worker=True,
    ) as session:
        session.execute(
            text(
                """
                INSERT INTO documents (id, tenant_id, owner_id, filename, mime_type, doc_type, sensitivity, status, active_version_id, current_version_num)
                VALUES
                  (:d1, 'corp-a', 'u-hr', 'ktp.png', 'image/png', 'ktp', 'sensitive_pii', 'ready', :v1, 1),
                  (:d2, 'corp-a', 'u-hr', 'cert.pdf', 'application/pdf', 'sertifikat', 'general', 'ready', :v2, 1)
                """
            ),
            {"d1": doc_hr_id, "v1": ver_hr_id, "d2": doc_general_id, "v2": ver_general_id},
        )
        session.execute(
            text(
                """
                INSERT INTO extracted_fields (id, document_id, version_id, tenant_id, is_active, is_sensitive, field_name, field_value, status, confidence, page_num)
                VALUES
                  (:f1, :d1, :v1, 'corp-a', true, true, 'nik', '3171011508900001', 'ditemukan', 0.98, 1),
                  (:f2, :d2, :v2, 'corp-a', true, false, 'nomor_sertifikat', 'CERT-2026-01', 'ditemukan', 0.99, 1)
                """
            ),
            {"f1": str(uuid.uuid4()), "f2": str(uuid.uuid4()), "d1": doc_hr_id, "v1": ver_hr_id, "d2": doc_general_id, "v2": ver_general_id},
        )
        session.execute(
            text(
                """
                INSERT INTO document_chunks (id, document_id, version_id, tenant_id, is_active, page_num, section_title, chunk_index, content, content_tsv)
                VALUES
                  (:c2, :d2, :v2, 'corp-a', true, 1, 'Body', 0, 'Sertifikat kompetensi cloud internal', to_tsvector('simple', 'Sertifikat kompetensi cloud internal'))
                """
            ),
            {"c2": str(uuid.uuid4()), "d2": doc_general_id, "v2": ver_general_id},
        )

    with pg_db.app_session(
        user_id="u-other",
        tenant_id="corp-b",
        allow_sensitive_pii=True,
        is_ingest_worker=True,
    ) as session:
        session.execute(
            text(
                """
                INSERT INTO documents (id, tenant_id, owner_id, filename, mime_type, doc_type, sensitivity, status, current_version_num)
                VALUES (:d3, 'corp-b', 'u-other', 'other.pdf', 'application/pdf', 'sertifikat', 'general', 'ready', 1)
                """
            ),
            {"d3": doc_other_tenant},
        )

    # Regular staff in corp-a WITHOUT sensitive PII clearance:
    # Even a raw SELECT * without WHERE clauses must ONLY see general corp-a rows due to PostgreSQL RLS!
    with pg_db.app_session(
        user_id="u-staff",
        tenant_id="corp-a",
        allow_sensitive_pii=False,
    ) as session:
        docs = session.execute(text("SELECT id FROM documents")).scalars().all()
        assert docs == [doc_general_id]

        fields = session.execute(text("SELECT field_name, field_value FROM extracted_fields")).all()
        assert fields == [("nomor_sertifikat", "CERT-2026-01")]

    # HR Reviewer in corp-a WITH sensitive PII clearance sees both corp-a docs, still NEVER corp-b!
    with pg_db.app_session(
        user_id="u-hr",
        tenant_id="corp-a",
        allow_sensitive_pii=True,
    ) as session:
        docs = set(session.execute(text("SELECT id FROM documents")).scalars().all())
        assert docs == {doc_hr_id, doc_general_id}
        assert doc_other_tenant not in docs
