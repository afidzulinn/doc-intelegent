"""Version-bound, tenant-protected OCR decisions and encrypted reviewer evidence."""

from alembic import op

revision = "0011_agent_runs"
down_revision = "0010_automl_model_registry"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE UNIQUE INDEX ux_agent_version_scope
        ON document_versions (tenant_id, document_id, id)
    """)
    op.execute("""
        CREATE TABLE agent_runs (
            id TEXT PRIMARY KEY,
            tenant_id TEXT NOT NULL,
            document_id TEXT NOT NULL,
            version_id TEXT NOT NULL UNIQUE,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            summary JSONB NOT NULL CHECK (jsonb_typeof(summary) = 'object'),
            encrypted_candidates BYTEA,
            FOREIGN KEY (tenant_id, document_id, version_id)
                REFERENCES document_versions (tenant_id, document_id, id) ON DELETE CASCADE
        )
    """)
    op.execute("CREATE INDEX ix_agent_recent ON agent_runs (tenant_id, created_at DESC)")
    op.execute("ALTER TABLE agent_runs ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE agent_runs FORCE ROW LEVEL SECURITY")
    op.execute("""
        CREATE POLICY agent_visible ON agent_runs FOR SELECT USING (
            tenant_id = current_setting('app.current_tenant_id', true)
            AND EXISTS (SELECT 1 FROM documents d WHERE d.id = agent_runs.document_id
                        AND d.active_version_id = agent_runs.version_id)
        )
    """)
    op.execute("""
        CREATE POLICY agent_writer ON agent_runs FOR INSERT WITH CHECK (
            tenant_id = current_setting('app.current_tenant_id', true)
            AND current_setting('app.is_ingest_worker', true) = 'true'
            AND EXISTS (SELECT 1 FROM documents d WHERE d.id = agent_runs.document_id
                        AND d.active_version_id = agent_runs.version_id)
        )
    """)
    op.execute("GRANT SELECT, INSERT ON agent_runs TO docintel_app")


def downgrade() -> None:
    raise NotImplementedError("Forward-only migration")
