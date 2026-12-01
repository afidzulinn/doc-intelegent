"""Remove what only served question answering: search chunks, answer feedback, evaluation runs, pgvector.

The project is document processing only (docs/architecture-decisions/0001-ruang-lingkup-idp.md).
Migration 0001 still creates the `vector` extension and `document_chunks` on a fresh database, so a
database server with pgvector is needed to replay history; this migration then removes both.

Revision ID: 0009_drop_rag_objects
Revises: 0008_field_regions
"""

from __future__ import annotations

from alembic import op

revision = "0009_drop_rag_objects"
down_revision = "0008_field_regions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # The two feedback tables depend on each other (a foreign key one way, an RLS policy the other),
    # so the policy goes first, then the link table with its purge trigger, then the feedback table.
    op.execute("DROP POLICY IF EXISTS rls_rag_feedback_isolation ON rag_feedback")
    op.execute("DROP TABLE IF EXISTS rag_feedback_documents")
    op.execute("DROP TABLE IF EXISTS rag_feedback")
    op.execute("DROP FUNCTION IF EXISTS rag_feedback_purge_on_document_delete()")
    op.execute("DROP TABLE IF EXISTS eval_runs")
    op.execute("DROP TABLE IF EXISTS document_chunks")
    op.execute("DROP EXTENSION IF EXISTS vector")


def downgrade() -> None:
    raise NotImplementedError("Question-answering tables are not restored; recover them from a backup taken before 0009 if needed.")
