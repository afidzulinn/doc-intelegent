"""RAG answer feedback with sensitivity-inherited RLS and UU PDP cascade erasure.

Revision ID: 0003_feedback_curation
Revises: 0002_ingest_access
Create Date: 2026-11-25
"""

from __future__ import annotations

from alembic import op

revision = "0003_feedback_curation"
down_revision = "0002_ingest_access"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE rag_feedback (
            id TEXT PRIMARY KEY,
            tenant_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            sensitivity TEXT NOT NULL CHECK (sensitivity IN ('general', 'confidential', 'sensitive_pii')),
            question TEXT NOT NULL,
            system_answer TEXT,
            verdict TEXT NOT NULL CHECK (verdict IN ('approved', 'corrected', 'rejected')),
            corrected_answer TEXT,
            verified_passages_json JSONB NOT NULL DEFAULT '[]'::jsonb,
            rejected_passages_json JSONB NOT NULL DEFAULT '[]'::jsonb,
            notes TEXT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )
    op.execute("CREATE INDEX ix_rag_feedback_tenant_verdict ON rag_feedback (tenant_id, verdict, created_at)")

    op.execute(
        """
        CREATE TABLE rag_feedback_documents (
            feedback_id TEXT NOT NULL REFERENCES rag_feedback(id) ON DELETE CASCADE,
            document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
            tenant_id TEXT NOT NULL,
            PRIMARY KEY (feedback_id, document_id)
        )
        """
    )
    op.execute("CREATE INDEX ix_rag_feedback_documents_doc ON rag_feedback_documents (document_id)")

    for tbl in ("rag_feedback", "rag_feedback_documents"):
        op.execute(f"ALTER TABLE {tbl} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {tbl} FORCE ROW LEVEL SECURITY")

    # Link rows are tenant-scoped only. They must NOT reference rag_feedback, otherwise the
    # rag_feedback policy below would recurse.
    op.execute(
        """
        CREATE POLICY rls_rag_feedback_documents_isolation ON rag_feedback_documents
        USING (tenant_id = current_setting('app.current_tenant_id', true))
        WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true))
        """
    )

    # Feedback inherits the highest source sensitivity, and is hidden whenever any linked
    # document is no longer visible to the caller (documents RLS applies inside the subquery).
    op.execute(
        """
        CREATE POLICY rls_rag_feedback_isolation ON rag_feedback
        USING (
            tenant_id = current_setting('app.current_tenant_id', true)
            AND (
                sensitivity = 'general'
                OR (sensitivity = 'sensitive_pii' AND current_setting('app.allow_sensitive_pii', true) = 'true')
                OR (sensitivity = 'confidential' AND current_setting('app.allow_confidential', true) = 'true')
            )
            AND NOT EXISTS (
                SELECT 1 FROM rag_feedback_documents fd
                WHERE fd.feedback_id = rag_feedback.id
                  AND NOT EXISTS (SELECT 1 FROM documents d WHERE d.id = fd.document_id)
            )
        )
        WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true))
        """
    )

    # Right to Erasure: deleting any referenced document removes the whole feedback row,
    # so no answer/passages snapshot from an erased document survives.
    op.execute(
        """
        CREATE OR REPLACE FUNCTION rag_feedback_purge_on_document_delete() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
          DELETE FROM rag_feedback WHERE id = OLD.feedback_id;
          RETURN OLD;
        END
        $$
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_rag_feedback_purge
        AFTER DELETE ON rag_feedback_documents
        FOR EACH ROW EXECUTE FUNCTION rag_feedback_purge_on_document_delete()
        """
    )

    op.execute("GRANT SELECT, INSERT, DELETE ON rag_feedback, rag_feedback_documents TO docintel_app")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS rag_feedback_documents")
    op.execute("DROP TABLE IF EXISTS rag_feedback")
    op.execute("DROP FUNCTION IF EXISTS rag_feedback_purge_on_document_delete()")
