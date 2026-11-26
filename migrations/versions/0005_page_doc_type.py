"""Per-page document type so bundled scans (KTP + KK + deed in one PDF) show their segments.

Revision ID: 0005_page_doc_type
Revises: 0004_demo_eval_runs
Create Date: 2026-11-26
"""

from __future__ import annotations

from alembic import op

revision = "0005_page_doc_type"
down_revision = "0004_demo_eval_runs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE document_pages ADD COLUMN page_doc_type TEXT")


def downgrade() -> None:
    op.execute("ALTER TABLE document_pages DROP COLUMN IF EXISTS page_doc_type")
