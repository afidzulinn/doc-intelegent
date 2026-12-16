"""Versioned, value-free supervision for offline evaluation."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Literal

from sqlalchemy import text
from sqlalchemy.orm import Session

FEATURE_VERSION = "verified-1"
Split = Literal["train", "validation", "test"]


def group_split(tenant: str, source_group: str) -> Split:
    if not tenant or not source_group.strip():
        raise ValueError("Missing tenant or source group")
    key = hashlib.sha256(f"{tenant}\0{source_group}".encode()).digest()
    bucket = int.from_bytes(key[:4], "big") % 10
    return "train" if bucket < 6 else "validation" if bucket < 8 else "test"


@dataclass(frozen=True, repr=False)
class VerifiedField:
    tenant: str
    source_group: str
    engine: str
    score: float
    correct: bool
    audit: bool

    @property
    def split(self) -> Split:
        return group_split(self.tenant, self.source_group)


def verified_fields(session: Session, groups: dict[str, str]) -> list[VerifiedField]:
    """Require explicit original-document grouping. First review only, never use corrected confidence."""
    if not groups:
        return []
    # Keep the existing golden set out of development, even if a variant or earlier
    # version of a source document has a different document-level allocation.
    frozen = {
        (row.tenant_id, groups[row.document_id])
        for row in session.execute(text("""
            SELECT DISTINCT t.tenant_id, t.document_id FROM training_labels t
            JOIN documents d ON d.id = t.document_id AND d.tenant_id = t.tenant_id
            WHERE t.split = 'golden_holdout'
        """))
        if groups.get(row.document_id)
    }
    rows = session.execute(text("""
        SELECT t.tenant_id, t.document_id, f.ocr_engine, t.old_confidence,
               t.value_changed, t.source
        FROM training_labels t JOIN extracted_fields f
          ON f.id = t.target_id AND f.version_id = t.version_id AND f.document_id = t.document_id
          AND f.tenant_id = t.tenant_id
        JOIN documents d ON d.id = t.document_id AND d.active_version_id = t.version_id
        WHERE t.label_version = 1 AND t.target_type = 'field' AND t.split = 'train'
          AND t.source IN ('officer_review', 'spot_check')
          AND t.old_confidence BETWEEN 0 AND 1 AND t.old_status <> 'tidak_ditemukan'
          AND f.ocr_engine IN ('ppocrv5_mobile','ppocrv6_small','ppocrv6_medium')
          AND f.reviewed_at IS NOT NULL AND f.field_name <> 'tipe_sertifikat'
    """))
    return [VerifiedField(row.tenant_id, groups[row.document_id], row.ocr_engine, row.old_confidence,
                          not row.value_changed, row.source == "spot_check")
            for row in rows if groups.get(row.document_id) and (row.tenant_id, groups[row.document_id]) not in frozen]


def coverage(session: Session) -> dict:
    row = session.execute(text("""
        SELECT count(*) AS reviewed,
               count(*) FILTER (WHERE source = 'spot_check' AND old_status = 'ditemukan') AS audited,
               count(*) FILTER (WHERE source = 'spot_check' AND old_status = 'ditemukan' AND value_changed) AS errors
        FROM training_labels t JOIN documents d ON d.id = t.document_id AND d.active_version_id = t.version_id
        WHERE t.label_version = 1 AND t.tenant_id = d.tenant_id
    """)).one()
    return {"feature_version": FEATURE_VERSION, "status": "no_approved_calibrator",
            "reviewed": row.reviewed, "audited": row.audited, "changed": row.errors,
            "audited_error_rate": row.errors / row.audited if row.audited else None}
