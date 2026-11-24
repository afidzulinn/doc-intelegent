"""Initial schema, pgvector extension, non-owner NOBYPASSRLS role, and Row-Level Security policies.

Revision ID: 0001_initial_schema_and_rls
Revises: None
Create Date: 2026-11-24
"""

from __future__ import annotations

from alembic import op

revision = "0001_initial_schema_and_rls"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    # Non-owner application role without BYPASSRLS
    op.execute(
        """
        DO $$
        BEGIN
          IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'docintel_app') THEN
            CREATE ROLE docintel_app LOGIN PASSWORD 'docintel_local_secret'
              NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
          END IF;
        END
        $$;
        """
    )

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id TEXT PRIMARY KEY,
            username TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            tenant_id TEXT NOT NULL,
            role TEXT NOT NULL,
            permissions JSONB NOT NULL DEFAULT '[]'::jsonb,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS documents (
            id TEXT PRIMARY KEY,
            tenant_id TEXT NOT NULL,
            owner_id TEXT NOT NULL,
            filename TEXT NOT NULL,
            mime_type TEXT NOT NULL,
            doc_type TEXT NOT NULL DEFAULT 'pending',
            sensitivity TEXT NOT NULL DEFAULT 'general',
            status TEXT NOT NULL DEFAULT 'queued',
            active_version_id TEXT,
            current_version_num INTEGER NOT NULL DEFAULT 1,
            error_message TEXT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_documents_tenant_status ON documents (tenant_id, status)")

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS document_versions (
            id TEXT PRIMARY KEY,
            document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
            tenant_id TEXT NOT NULL,
            version_num INTEGER NOT NULL,
            pipeline_version TEXT NOT NULL,
            storage_key TEXT NOT NULL,
            sha256_hash TEXT NOT NULL,
            file_size_bytes BIGINT NOT NULL,
            page_count INTEGER NOT NULL,
            status TEXT NOT NULL DEFAULT 'queued',
            published_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            UNIQUE (document_id, version_num)
        )
        """
    )

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS ingest_jobs (
            id TEXT PRIMARY KEY,
            document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
            version_id TEXT NOT NULL REFERENCES document_versions(id) ON DELETE CASCADE,
            tenant_id TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'queued',
            worker_id TEXT,
            attempts INTEGER NOT NULL DEFAULT 0,
            max_attempts INTEGER NOT NULL DEFAULT 3,
            locked_at TIMESTAMPTZ,
            last_error TEXT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            completed_at TIMESTAMPTZ
        )
        """
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_ingest_jobs_status_created ON ingest_jobs (status, created_at)")

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS document_pages (
            id TEXT PRIMARY KEY,
            document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
            version_id TEXT NOT NULL REFERENCES document_versions(id) ON DELETE CASCADE,
            tenant_id TEXT NOT NULL,
            page_num INTEGER NOT NULL,
            extraction_method TEXT,
            text_quality_score DOUBLE PRECISION,
            rotation_deg INTEGER NOT NULL DEFAULT 0,
            skew_deg DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            perspective_corrected BOOLEAN NOT NULL DEFAULT false,
            encrypted_ocr_key TEXT,
            status TEXT NOT NULL DEFAULT 'pending',
            attempts INTEGER NOT NULL DEFAULT 0,
            pipeline_version TEXT NOT NULL,
            processing_ms DOUBLE PRECISION DEFAULT 0.0,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            UNIQUE (version_id, page_num)
        )
        """
    )

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS extracted_fields (
            id TEXT PRIMARY KEY,
            document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
            version_id TEXT NOT NULL,
            tenant_id TEXT NOT NULL,
            is_active BOOLEAN NOT NULL DEFAULT false,
            is_sensitive BOOLEAN NOT NULL DEFAULT false,
            field_name TEXT NOT NULL,
            field_value TEXT,
            status TEXT NOT NULL,
            confidence DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            page_num INTEGER NOT NULL DEFAULT 1,
            bbox_json JSONB,
            crop_storage_key TEXT,
            evidence_snippet TEXT,
            reviewed_by TEXT,
            reviewed_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            UNIQUE (version_id, field_name)
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_extracted_fields_lookup ON extracted_fields (tenant_id, is_active, field_name)"
    )

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS kk_members (
            id TEXT PRIMARY KEY,
            document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
            version_id TEXT NOT NULL,
            tenant_id TEXT NOT NULL,
            is_active BOOLEAN NOT NULL DEFAULT false,
            row_index INTEGER NOT NULL,
            nama_lengkap TEXT,
            nik TEXT,
            jenis_kelamin TEXT,
            tempat_lahir TEXT,
            tanggal_lahir TEXT,
            agama TEXT,
            pendidikan TEXT,
            jenis_pekerjaan TEXT,
            status_perkawinan TEXT,
            status_hubungan TEXT,
            kewarganegaraan TEXT,
            row_valid BOOLEAN NOT NULL DEFAULT true,
            status TEXT NOT NULL DEFAULT 'ditemukan',
            confidence DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            page_num INTEGER NOT NULL DEFAULT 1,
            bbox_json JSONB,
            crop_storage_key TEXT,
            validation_notes TEXT,
            reviewed_by TEXT,
            reviewed_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            UNIQUE (version_id, row_index)
        )
        """
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_kk_members_active ON kk_members (tenant_id, is_active, document_id)")

    # Exact vector search baseline (no HNSW index created until measurement justifies it)
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS document_chunks (
            id TEXT PRIMARY KEY,
            document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
            version_id TEXT NOT NULL,
            tenant_id TEXT NOT NULL,
            is_active BOOLEAN NOT NULL DEFAULT false,
            page_num INTEGER NOT NULL,
            section_title TEXT,
            chunk_index INTEGER NOT NULL,
            content TEXT NOT NULL,
            bbox_json JSONB,
            content_tsv TSVECTOR,
            embedding vector(384),
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            UNIQUE (version_id, page_num, chunk_index)
        )
        """
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_chunks_tsv ON document_chunks USING GIN (content_tsv)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_chunks_active_doc ON document_chunks (tenant_id, is_active, document_id)")

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS review_history (
            id TEXT PRIMARY KEY,
            document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
            version_id TEXT NOT NULL,
            tenant_id TEXT NOT NULL,
            target_type TEXT NOT NULL,
            target_id TEXT NOT NULL,
            field_name TEXT NOT NULL,
            old_value TEXT,
            new_value TEXT,
            reviewer_id TEXT NOT NULL,
            reason TEXT,
            page_num INTEGER,
            bbox_json JSONB,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS audit_events (
            id TEXT PRIMARY KEY,
            actor_id TEXT NOT NULL,
            action TEXT NOT NULL,
            document_id TEXT,
            tenant_id TEXT NOT NULL,
            metadata_safe_json JSONB NOT NULL DEFAULT '{}'::jsonb,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_audit_events_tenant_ts ON audit_events (tenant_id, created_at DESC)")

    # Enable & Force Row-Level Security across all document, field, family, and chunk tables
    rls_tables = [
        "documents",
        "document_versions",
        "document_pages",
        "extracted_fields",
        "kk_members",
        "document_chunks",
        "review_history",
        "audit_events",
    ]
    for tbl in rls_tables:
        op.execute(f"ALTER TABLE {tbl} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {tbl} FORCE ROW LEVEL SECURITY")
        op.execute(f"DROP POLICY IF EXISTS rls_{tbl}_isolation ON {tbl}")

    # Documents policy: enforces tenant isolation + sensitivity clearance (general, sensitive_pii, confidential)
    op.execute(
        """
        CREATE POLICY rls_documents_isolation ON documents
        USING (
            tenant_id = current_setting('app.current_tenant_id', true)
            AND (
                current_setting('app.is_ingest_worker', true) = 'true'
                OR sensitivity = 'general'
                OR (sensitivity = 'sensitive_pii' AND current_setting('app.allow_sensitive_pii', true) = 'true')
                OR (sensitivity = 'confidential' AND current_setting('app.allow_confidential', true) = 'true')
            )
        )
        WITH CHECK (
            tenant_id = current_setting('app.current_tenant_id', true)
        )
        """
    )

    # Child tables inherit tenant + parent document visibility via RLS-checked EXISTS on documents
    for child_tbl in ("document_versions", "document_pages", "document_chunks", "review_history"):
        op.execute(
            f"""
            CREATE POLICY rls_{child_tbl}_isolation ON {child_tbl}
            USING (
                tenant_id = current_setting('app.current_tenant_id', true)
                AND EXISTS (SELECT 1 FROM documents d WHERE d.id = {child_tbl}.document_id)
            )
            WITH CHECK (
                tenant_id = current_setting('app.current_tenant_id', true)
            )
            """
        )

    # Extracted fields add field-level PII protection on top of document-level RLS
    op.execute(
        """
        CREATE POLICY rls_extracted_fields_isolation ON extracted_fields
        USING (
            tenant_id = current_setting('app.current_tenant_id', true)
            AND (
                NOT is_sensitive
                OR current_setting('app.allow_sensitive_pii', true) = 'true'
                OR current_setting('app.is_ingest_worker', true) = 'true'
            )
            AND EXISTS (SELECT 1 FROM documents d WHERE d.id = extracted_fields.document_id)
        )
        WITH CHECK (
            tenant_id = current_setting('app.current_tenant_id', true)
        )
        """
    )

    # KK family member rows are always PII-protected
    op.execute(
        """
        CREATE POLICY rls_kk_members_isolation ON kk_members
        USING (
            tenant_id = current_setting('app.current_tenant_id', true)
            AND (
                current_setting('app.allow_sensitive_pii', true) = 'true'
                OR current_setting('app.is_ingest_worker', true) = 'true'
            )
            AND EXISTS (SELECT 1 FROM documents d WHERE d.id = kk_members.document_id)
        )
        WITH CHECK (
            tenant_id = current_setting('app.current_tenant_id', true)
        )
        """
    )

    op.execute(
        """
        CREATE POLICY rls_audit_events_isolation ON audit_events
        USING (tenant_id = current_setting('app.current_tenant_id', true))
        WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true))
        """
    )

    op.execute("GRANT USAGE ON SCHEMA public TO docintel_app")
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO docintel_app")


def downgrade() -> None:
    for tbl in (
        "audit_events",
        "review_history",
        "document_chunks",
        "kk_members",
        "extracted_fields",
        "document_pages",
        "ingest_jobs",
        "document_versions",
        "documents",
        "users",
    ):
        op.execute(f"DROP TABLE IF EXISTS {tbl} CASCADE")
