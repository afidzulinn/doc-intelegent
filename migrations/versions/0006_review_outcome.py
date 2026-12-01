"""Record what a reviewer found, so accuracy can be measured on a client's own documents.

Before this, review_history kept the old and new value but not the status the system had given the
field, and NIK values are stored masked, so a corrected middle digit looked unchanged. Three columns
fix that: the status and confidence before review, and whether the reviewer changed the value
(computed from the unmasked values at review time).

Revision ID: 0006_review_outcome
Revises: 0005_page_doc_type
Create Date: 2026-11-26
"""

from __future__ import annotations

from alembic import op

revision = "0006_review_outcome"
down_revision = "0005_page_doc_type"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE review_history
          ADD COLUMN old_status TEXT,
          ADD COLUMN old_confidence REAL,
          ADD COLUMN value_changed BOOLEAN
        """
    )


def downgrade() -> None:
    op.execute(
        """
        ALTER TABLE review_history
          DROP COLUMN IF EXISTS old_status,
          DROP COLUMN IF EXISTS old_confidence,
          DROP COLUMN IF EXISTS value_changed
        """
    )
