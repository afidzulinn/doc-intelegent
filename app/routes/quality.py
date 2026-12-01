"""Extraction quality measured on the client's own documents, from reviewer corrections."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from app import api_reference
from app.field_quality import field_quality_report
from app.routes.auth import CurrentPrincipal, require_perm
from app.routes.dependencies import Database

router = APIRouter()


@router.get("/quality/fields", **api_reference.FIELD_QUALITY)
def get_field_quality(
    db_mgr: Database,
    principal: CurrentPrincipal,
    schema_version: str | None = None,
    audit_only: bool = False,
) -> dict[str, Any]:
    require_perm(principal, "doc:read")
    return field_quality_report(db_mgr, principal, schema_version=schema_version, audit_only=audit_only)
