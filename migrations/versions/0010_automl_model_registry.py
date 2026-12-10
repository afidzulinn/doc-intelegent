"""Add training label store, model registry, AutoML runs, and shadow comparison tables.

Supports the continuous Read -> Learn -> Release loop with deterministic train vs golden holdout
splits, Gate 1 frozen golden evaluation, Gate 2 non-destructive shadow runs, and one-step rollback.

Revision ID: 0010_automl_model_registry
Revises: 0009_drop_rag_objects
Create Date: 2026-12-10
"""

from __future__ import annotations

from alembic import op

revision = "0010_automl_model_registry"
down_revision = "0009_drop_rag_objects"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE training_labels (
            id TEXT PRIMARY KEY,
            tenant_id TEXT NOT NULL,
            document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
            version_id TEXT NOT NULL,
            target_type TEXT NOT NULL CHECK (target_type IN ('field', 'kk_member')),
            target_id TEXT NOT NULL,
            doc_type TEXT NOT NULL,
            field_name TEXT NOT NULL,
            masked_old_value TEXT,
            masked_new_value TEXT,
            value_changed BOOLEAN NOT NULL DEFAULT false,
            old_confidence DOUBLE PRECISION,
            old_status TEXT,
            source TEXT NOT NULL CHECK (source IN ('officer_review', 'spot_check')),
            split TEXT NOT NULL CHECK (split IN ('train', 'golden_holdout')),
            label_version INTEGER NOT NULL DEFAULT 1,
            created_by TEXT NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        "CREATE INDEX ix_training_labels_tenant_split ON training_labels (tenant_id, split, created_at DESC)"
    )
    op.execute(
        "CREATE INDEX ix_training_labels_doc ON training_labels (document_id, target_id)"
    )
    op.execute("ALTER TABLE training_labels ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE training_labels FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY rls_training_labels_isolation ON training_labels
        USING (tenant_id = current_setting('app.current_tenant_id', true))
        WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true))
        """
    )
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON training_labels TO docintel_app")

    op.execute(
        """
        CREATE TABLE model_versions (
            id TEXT PRIMARY KEY,
            version_tag TEXT NOT NULL UNIQUE,
            ocr_engine TEXT NOT NULL,
            precision TEXT NOT NULL DEFAULT 'fp16',
            review_threshold DOUBLE PRECISION NOT NULL DEFAULT 0.82,
            cascade_enabled BOOLEAN NOT NULL DEFAULT true,
            status TEXT NOT NULL CHECK (status IN ('live', 'shadow', 'candidate', 'archived', 'rolled_back')),
            checksum_sha256 TEXT,
            parent_version_id TEXT,
            training_label_count INTEGER NOT NULL DEFAULT 0,
            golden_eval_json JSONB,
            shadow_metrics_json JSONB,
            notes TEXT,
            created_by TEXT NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            deployed_at TIMESTAMPTZ,
            deployed_by TEXT
        )
        """
    )
    op.execute("CREATE INDEX ix_model_versions_status ON model_versions (status, created_at DESC)")
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON model_versions TO docintel_app")

    op.execute(
        """
        CREATE TABLE automl_runs (
            id TEXT PRIMARY KEY,
            tenant_id TEXT NOT NULL,
            trigger_reason TEXT NOT NULL,
            status TEXT NOT NULL,
            candidate_version_id TEXT REFERENCES model_versions(id) ON DELETE SET NULL,
            metrics_json JSONB,
            safeguard_passed BOOLEAN NOT NULL DEFAULT false,
            safeguard_notes TEXT,
            started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            completed_at TIMESTAMPTZ,
            triggered_by TEXT NOT NULL
        )
        """
    )
    op.execute("CREATE INDEX ix_automl_runs_tenant_ts ON automl_runs (tenant_id, started_at DESC)")
    op.execute("ALTER TABLE automl_runs ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE automl_runs FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY rls_automl_runs_isolation ON automl_runs
        USING (tenant_id = current_setting('app.current_tenant_id', true))
        WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true))
        """
    )
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON automl_runs TO docintel_app")

    op.execute(
        """
        CREATE TABLE shadow_comparisons (
            id TEXT PRIMARY KEY,
            tenant_id TEXT NOT NULL,
            document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
            live_version_id TEXT NOT NULL REFERENCES model_versions(id) ON DELETE CASCADE,
            shadow_version_id TEXT NOT NULL REFERENCES model_versions(id) ON DELETE CASCADE,
            live_status TEXT NOT NULL,
            shadow_status TEXT NOT NULL,
            live_flagged_count INTEGER NOT NULL DEFAULT 0,
            shadow_flagged_count INTEGER NOT NULL DEFAULT 0,
            agreement_rate DOUBLE PRECISION NOT NULL DEFAULT 1.0,
            live_ms DOUBLE PRECISION,
            shadow_ms DOUBLE PRECISION,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        "CREATE INDEX ix_shadow_comparisons_shadow_ts ON shadow_comparisons (tenant_id, shadow_version_id, created_at DESC)"
    )
    op.execute("ALTER TABLE shadow_comparisons ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE shadow_comparisons FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY rls_shadow_comparisons_isolation ON shadow_comparisons
        USING (tenant_id = current_setting('app.current_tenant_id', true))
        WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true))
        """
    )
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON shadow_comparisons TO docintel_app")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS shadow_comparisons")
    op.execute("DROP TABLE IF EXISTS automl_runs")
    op.execute("DROP TABLE IF EXISTS model_versions")
    op.execute("DROP TABLE IF EXISTS training_labels")
