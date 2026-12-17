"""Expose current, human-approved results without making extra copies of personal data."""
from alembic import op

from app.structured.v1 import COLUMNS, MEMBER_COLUMNS, MEMBER_VIEW

revision = "0013_structured_output"
down_revision = "0012_workflow"
branch_labels = None
depends_on = None

# security_invoker preserves the caller's RLS scope on PostgreSQL 15+.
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
    for name in ("golongan_darah", "tanggal_perkawinan", "no_paspor", "no_kitap", "nama_ayah", "nama_ibu"):
        op.execute(f"ALTER TABLE kk_members ADD COLUMN {name} TEXT")
    for kind, names in COLUMNS.items():
        columns = ", ".join(f"f.vals->>'{name}' AS {name}" for name in names)
        statuses = ", ".join(f"'{name}', COALESCE(f.states->>'{name}', 'tidak_ditemukan')" for name in names)
        # Only constants from the versioned contract participate in the DDL.
        keys = ", ".join(f"'{name}'" for name in names)
        op.execute(f"""
            CREATE VIEW hasil_{kind} WITH (security_invoker=true) AS
            SELECT {_KEYS}, {columns}, jsonb_build_object({statuses}) AS field_status,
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
    member_fields = ", ".join(f"NULLIF(btrim(m.{col}), '') AS {col}" for col in MEMBER_COLUMNS)
    states = ", ".join(f"'{col}', CASE WHEN NULLIF(btrim(m.{col}),'') IS NULL THEN 'tidak_ditemukan' "
                       "ELSE 'ditemukan' END" for col in MEMBER_COLUMNS)
    op.execute(f"""
        CREATE VIEW {MEMBER_VIEW} WITH (security_invoker=true) AS
        SELECT {_KEYS}, m.row_index, m.page_num, {member_fields}, jsonb_build_object({states}) AS field_status
        {_SOURCE}
        JOIN kk_members m ON (m.tenant_id,m.document_id,m.version_id)=(w.tenant_id,w.document_id,w.version_id)
        {_APPROVED} AND d.doc_type='kk' AND m.is_active AND m.row_valid AND m.status='ditemukan'
    """)
    op.execute(f"GRANT SELECT ON {MEMBER_VIEW} TO docintel_app")


def downgrade() -> None:
    raise NotImplementedError("Forward-only migration")
