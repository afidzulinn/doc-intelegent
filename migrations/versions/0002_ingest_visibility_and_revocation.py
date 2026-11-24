"""Restrict access to unclassified uploads and persist tenant-scoped revocation."""

from alembic import op

revision = "0002_ingest_access"
down_revision = "0001_initial_schema_and_rls"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE POLICY rls_documents_classified ON documents AS RESTRICTIVE
        USING (
            (active_version_id IS NOT NULL AND doc_type <> 'unrecognized')
            OR owner_id = current_setting('app.current_user_id', true)
            OR current_setting('app.is_ingest_worker', true) = 'true'
        )
    """)
    op.execute("""
        CREATE TABLE access_revocations (
            tenant_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            permission TEXT NOT NULL,
            PRIMARY KEY (tenant_id, user_id, permission)
        )
    """)
    op.execute("ALTER TABLE access_revocations ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE access_revocations FORCE ROW LEVEL SECURITY")
    op.execute("""
        CREATE POLICY rls_access_revocations ON access_revocations
        USING (tenant_id = current_setting('app.current_tenant_id', true))
    """)
    op.execute("GRANT SELECT, INSERT ON access_revocations TO docintel_app")


def downgrade() -> None:
    op.execute("DROP TABLE access_revocations")
    op.execute("DROP POLICY rls_documents_classified ON documents")
