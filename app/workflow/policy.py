"""Business policy keyed by tenant and document type. No document payloads in policies."""
from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import settings

Kind = Literal["ktp", "kk", "npwp", "akta_lahir", "invoice_kesehatan", "sertifikat", "dokumen_umum", "unrecognized"]
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=48,
                                       pattern=r"^[a-zA-Z][a-zA-Z ._()/-]*$")]


class Rule(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    queue: str = Field(default="lokal", pattern=r"^[a-z][a-z0-9_-]{0,31}$")
    team: Label | None = None
    required_labels: list[Label] = Field(default_factory=list, max_length=32)
    min_words: int = Field(default=1, ge=1, le=10000)
    min_score: float = Field(default=0, ge=0, le=1)
    manual: bool = False

    @field_validator("required_labels")
    @classmethod
    def unique_labels(cls, values: list[str]) -> list[str]:
        return list(dict.fromkeys(x.lower() for x in values))


def lookup(session: Session, kind: str) -> tuple[Rule, int]:
    row = session.execute(text("""
        SELECT policy, revision FROM workflow_rules
        WHERE tenant_id = current_setting('app.current_tenant_id') AND kind = :kind
    """), {"kind": kind}).one_or_none()
    policy = Rule.model_validate(row.policy) if row else Rule()
    if settings.review_locked:
        policy.manual = True
    return policy, row.revision if row else 0


def save(session: Session, kind: Kind, rule: Rule, actor: str, tenant: str,
         expected_revision: int | None = None) -> int | None:
    return session.scalar(text("""
        INSERT INTO workflow_rules (tenant_id, kind, policy, edited_by)
        SELECT :tenant, :kind, CAST(:policy AS jsonb), :actor
        WHERE COALESCE(CAST(:expected AS integer), 0) = 0 OR EXISTS (
            SELECT 1 FROM workflow_rules WHERE tenant_id=:tenant AND kind=:kind AND revision=:expected
        )
        ON CONFLICT (tenant_id, kind) DO UPDATE SET policy = EXCLUDED.policy, edited_by = EXCLUDED.edited_by,
            edited_at = now(), revision = workflow_rules.revision + 1
        WHERE CAST(:expected AS integer) IS NULL OR workflow_rules.revision = :expected
        RETURNING revision
    """), {"tenant": tenant, "actor": actor, "kind": kind,
           "expected": expected_revision, "policy": rule.model_dump_json()})
