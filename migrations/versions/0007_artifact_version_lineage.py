"""Record schema, OCR, chunker, and embedding lineage plus randomized audit-sample flags.

Accuracy numbers only remain comparable across rule or model updates when each extracted value,
search chunk, and review event records which version produced it. Expand-only nullable/defaulted
columns keep existing rows valid without table rewrites.

Revision ID: 0007_artifact_version_lineage
Revises: 0006_review_outcome
Create Date: 2026-11-26
"""

from __future__ import annotations

from alembic import op

revision = "0007_artifact_version_lineage"
down_revision = "0006_review_outcome"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE extracted_fields
          ADD COLUMN schema_version TEXT,
          ADD COLUMN ocr_engine TEXT
        """
    )
    op.execute(
        """
        ALTER TABLE kk_members
          ADD COLUMN schema_version TEXT,
          ADD COLUMN ocr_engine TEXT
        """
    )
    op.execute(
        """
        ALTER TABLE document_chunks
          ADD COLUMN embedding_model TEXT,
          ADD COLUMN chunker_version TEXT
        """
    )
    op.execute(
        """
        ALTER TABLE review_history
          ADD COLUMN document_type_snapshot TEXT,
          ADD COLUMN schema_version TEXT,
          ADD COLUMN ocr_engine TEXT,
          ADD COLUMN is_audit_sample BOOLEAN NOT NULL DEFAULT false
        """
    )


def downgrade() -> None:
    op.execute(
        """
        ALTER TABLE review_history
          DROP COLUMN IF EXISTS is_audit_sample,
          DROP COLUMN IF EXISTS ocr_engine,
          DROP COLUMN IF EXISTS schema_version,
          DROP COLUMN IF EXISTS document_type_snapshot
        """
    )
    op.execute(
        """
        ALTER TABLE document_chunks
          DROP COLUMN IF EXISTS chunker_version,
          DROP COLUMN IF EXISTS embedding_model
        """
    )
    op.execute(
        """
        ALTER TABLE kk_members
          DROP COLUMN IF EXISTS ocr_engine,
          DROP COLUMN IF EXISTS schema_version
        """
    )
    op.execute(
        """
        ALTER TABLE extracted_fields
          DROP COLUMN IF EXISTS ocr_engine,
          DROP COLUMN IF EXISTS schema_version
        """
    )
