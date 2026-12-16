"""Tenant business rules and one local delivery per document version."""
from alembic import op

revision = "0012_workflow"
down_revision = "0011_agent_runs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE workflow_rules (
            tenant_id TEXT NOT NULL, kind TEXT NOT NULL,
            revision INTEGER NOT NULL DEFAULT 1, policy JSONB NOT NULL,
            edited_by TEXT NOT NULL, edited_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (tenant_id, kind)
        )
    """)
    op.execute("""
        CREATE TABLE workflow_runs (
            tenant_id TEXT NOT NULL, document_id TEXT NOT NULL, version_id TEXT PRIMARY KEY,
            summary JSONB NOT NULL, queue TEXT NOT NULL,
            resolution TEXT NOT NULL CHECK (resolution IN ('pending', 'automatic', 'reviewed')),
            reviewed_by TEXT, dispatched_at TIMESTAMPTZ, created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CHECK ((resolution = 'pending') = (dispatched_at IS NULL)),
            FOREIGN KEY (tenant_id, document_id, version_id)
              REFERENCES document_versions (tenant_id, document_id, id) ON DELETE CASCADE
        )
    """)
    op.execute("CREATE INDEX ix_workflow_queue ON workflow_runs(tenant_id, queue, dispatched_at DESC)")
    for table in ("workflow_rules", "workflow_runs"):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(f"GRANT SELECT, INSERT, UPDATE ON {table} TO docintel_app")
    op.execute("""
        CREATE POLICY workspace_rule ON workflow_rules
        USING (tenant_id = current_setting('app.current_tenant_id', true))
        WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true))
    """)
    op.execute("""
        CREATE POLICY workspace_run ON workflow_runs
        USING (
            tenant_id = current_setting('app.current_tenant_id', true)
            AND EXISTS (SELECT 1 FROM documents d WHERE d.id = workflow_runs.document_id
                AND d.active_version_id = workflow_runs.version_id)
        )
        WITH CHECK (
            tenant_id = current_setting('app.current_tenant_id', true)
            AND EXISTS (SELECT 1 FROM documents d WHERE d.id = workflow_runs.document_id
                AND d.active_version_id = workflow_runs.version_id)
        )
    """)


def downgrade() -> None:
    raise NotImplementedError("Forward-only migration")
