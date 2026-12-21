"""Read-only catalogues: selectable document types and the certificate schemas the extractor knows."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from app import api_reference
from app.certificate_schemas import CERTIFICATE_SCHEMA_VERSION, schema_catalog
from app.doc_catalog import catalog_payload
from app.routes.auth import CurrentPrincipal, require_perm

router = APIRouter()


@router.get("/certificate-schemas", **api_reference.CERTIFICATE_SCHEMAS)
def list_certificate_schemas(principal: CurrentPrincipal) -> dict[str, Any]:
    require_perm(principal, "doc:read")
    return {"schema_version": CERTIFICATE_SCHEMA_VERSION, "schemas": schema_catalog()}


@router.get("/document-types", **api_reference.DOCUMENT_TYPES)
def list_document_types(principal: CurrentPrincipal) -> dict[str, Any]:
    require_perm(principal, "doc:read")
    return {"types": catalog_payload()}
