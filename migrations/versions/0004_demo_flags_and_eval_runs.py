"""Demo fixture flag on documents and RLS-protected evaluation runs table.

Revision ID: 0004_demo_eval_runs
Revises: 0003_feedback_curation
Create Date: 2026-11-26
"""

from __future__ import annotations

from alembic import op

revision = "0004_demo_eval_runs"
down_revision = "0003_feedback_curation"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE documents ADD COLUMN is_demo_data BOOLEAN NOT NULL DEFAULT false")

    op.execute(
        """
        CREATE TABLE eval_runs (
            id TEXT PRIMARY KEY,
            tenant_id TEXT NOT NULL,
            created_by TEXT NOT NULL,
            configuration_id TEXT NOT NULL,
            eval_mode TEXT NOT NULL CHECK (eval_mode IN ('isolated_model', 'end_to_end')),
            preset_suite TEXT NOT NULL,
            summary_json JSONB NOT NULL DEFAULT '{}'::jsonb,
            items_json JSONB NOT NULL DEFAULT '[]'::jsonb,
            swap_events_json JSONB NOT NULL DEFAULT '[]'::jsonb,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )
    op.execute("CREATE INDEX ix_eval_runs_tenant_created ON eval_runs (tenant_id, created_at DESC)")
    op.execute("ALTER TABLE eval_runs ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE eval_runs FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY rls_eval_runs_isolation ON eval_runs
        USING (tenant_id = current_setting('app.current_tenant_id', true))
        WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true))
        """
    )
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON eval_runs TO docintel_app")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS eval_runs")
    op.execute("ALTER TABLE documents DROP COLUMN IF EXISTS is_demo_data")
