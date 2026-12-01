"""Remember where a person pointed to a value, so the next file of the same kind is read there too.

One row per workspace, document kind and field: the box (as fractions of the page), the label text
found next to it when it was taught, and where the lesson came from (a box drawn on the page, or a
typed correction the system located on the page by itself). A newer lesson for the same field
replaces the older one.

Revision ID: 0008_field_regions
Revises: 0007_artifact_version_lineage
Create Date: 2026-11-27
"""

from __future__ import annotations

from alembic import op

revision = "0008_field_regions"
down_revision = "0007_artifact_version_lineage"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE field_regions (
            id TEXT PRIMARY KEY,
            tenant_id TEXT NOT NULL,
            doc_kind TEXT NOT NULL,
            field_name TEXT NOT NULL,
            label TEXT NOT NULL,
            page_num INTEGER NOT NULL DEFAULT 1,
            bbox_rel JSONB NOT NULL,
            anchor_text TEXT NOT NULL DEFAULT '',
            source TEXT NOT NULL CHECK (source IN ('digambar', 'koreksi')),
            source_document_id TEXT,
            created_by TEXT NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            UNIQUE (tenant_id, doc_kind, field_name)
        )
        """
    )
    op.execute("ALTER TABLE field_regions ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE field_regions FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY rls_field_regions_isolation ON field_regions
        USING (tenant_id = current_setting('app.current_tenant_id', true))
        WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true))
        """
    )
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON field_regions TO docintel_app")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS field_regions")
