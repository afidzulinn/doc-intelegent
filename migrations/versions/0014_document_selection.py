"""Selected document types, child documents of a split file, and views for the structured-2 types.

All new columns are nullable: NULL keeps the earlier behaviour (automatic types, no parent).
"""
from alembic import op

from app.structured.v2 import COLUMNS

revision = "0014_document_selection"
down_revision = "0013_structured_output"
branch_labels = None
depends_on = None

# Same source and approval rules as 0013, copied so this migration stays as it was applied.
_SOURCE = """
    FROM workflow_runs w
    JOIN documents d ON (d.tenant_id, d.id, d.active_version_id) = (w.tenant_id, w.document_id, w.version_id)
    JOIN document_versions v ON v.id=w.version_id AND v.version_num=d.current_version_num
"""
_APPROVED = """
    WHERE w.tenant_id=current_setting('app.current_tenant_id', true)
      AND current_setting('app.allow_unmasked', true)='true'
      AND current_setting('app.allow_sensitive_pii', true)='true'
      AND current_setting('app.allow_confidential', true)='true'
      AND w.resolution='reviewed' AND w.reviewed_by IS NOT NULL AND w.dispatched_at IS NOT NULL
      AND d.status='ready' AND v.status='ready' AND d.doc_type=w.summary->>'kind'
"""
_KEYS = "w.tenant_id, w.document_id, w.version_id, w.dispatched_at AS approved_at"


def upgrade() -> None:
    op.execute("""
        ALTER TABLE documents
            ADD COLUMN requested_types JSONB,
            ADD COLUMN parent_id TEXT REFERENCES documents(id) ON DELETE CASCADE,
            ADD COLUMN parent_version_id TEXT,
            ADD COLUMN source_pages INTEGER[]
    """)
    op.execute("CREATE INDEX ix_documents_parent ON documents (parent_id) WHERE parent_id IS NOT NULL")
    for kind, names in COLUMNS.items():
        columns = ", ".join(f"f.vals->>'{name}' AS {name}" for name in names)
        statuses = ", ".join(f"'{name}', COALESCE(f.states->>'{name}', 'tidak_ditemukan')" for name in names)
        keys = ", ".join(f"'{name}'" for name in names)
        op.execute(f"""
            CREATE VIEW hasil_{kind} WITH (security_invoker=true) AS
            SELECT {_KEYS}, d.parent_id, d.source_pages, {columns}, jsonb_build_object({statuses}) AS field_status,
                   COALESCE(f.vals - ARRAY[{keys}], '{{}}'::jsonb) AS tambahan
            {_SOURCE}
            LEFT JOIN LATERAL (
                SELECT jsonb_object_agg(field_name, field_value)
                    FILTER (WHERE status='ditemukan' AND NULLIF(btrim(field_value),'') IS NOT NULL) AS vals,
                    jsonb_object_agg(field_name, CASE WHEN NULLIF(btrim(field_value),'') IS NULL
                                               THEN 'tidak_ditemukan' ELSE status END) AS states
                FROM extracted_fields e
                WHERE (e.tenant_id,e.document_id,e.version_id)=(w.tenant_id,w.document_id,w.version_id) AND e.is_active
            ) f ON true
            {_APPROVED} AND d.doc_type='{kind}'
        """)
        op.execute(f"GRANT SELECT ON hasil_{kind} TO docintel_app")


def downgrade() -> None:
    raise NotImplementedError("Forward-only migration")
