"""Turning what a person shows the system into a stored lesson.

Two ways in:
- a box drawn on the page (`read_box` to preview, `record_lesson` once the person confirms);
- a typed correction, which `learn_from_correction` tries to locate on the page afterwards, in the
  background. If the corrected value appears in exactly one place, that place becomes a lesson.

Nothing here retrains a model. The lessons are rules stored in `field_regions`.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.certificate_fields import normalize_field_value
from app.certificate_schemas import SCHEMA_BY_KEY
from app.db import DatabaseManager
from app.field_regions import REGION_SCHEMA_VERSION, doc_kind_key, field_spec, save_template
from app.page_views import load_stored_page
from app.region_reading import Box, PageView, anchor_for, find_value_box, read_region
from app.security import EncryptedFileStore, Principal, get_safe_logger

log = get_safe_logger("docintel.teaching")


def document_kind(session: Session, document_id: str) -> str:
    row = session.execute(
        text(
            """
            SELECT d.doc_type,
                   (SELECT f.field_value FROM extracted_fields f
                    WHERE f.document_id = d.id AND f.is_active AND f.field_name = 'tipe_sertifikat' LIMIT 1) AS certificate_type
            FROM documents d WHERE d.id = :doc
            """
        ),
        {"doc": document_id},
    ).one()
    return doc_kind_key(row.doc_type, row.certificate_type)


def field_label(doc_kind: str, field_name: str) -> str:
    """The name people see for a field: from the certificate schema, else the field name spelled out."""
    spec = field_spec(doc_kind, field_name)
    if spec.label != field_name:
        return spec.label
    for schema in SCHEMA_BY_KEY.values():
        for candidate in schema.fields:
            if candidate.name == field_name:
                return candidate.label
    return field_name.replace("_", " ").capitalize()


def read_box(view: PageView, bbox_rel: Box, doc_kind: str, field_name: str | None) -> dict[str, Any]:
    """What the box contains, cleaned up the way the field expects. Nothing is stored."""
    read = read_region(view, bbox_rel)
    value, valid = normalize_field_value(field_spec(doc_kind, field_name or "nilai"), read.text) if read.text else ("", False)
    return {"text": read.text, "value": value, "valid": valid, "confidence": read.confidence, "source": read.source}


def insert_taught_field(
    session: Session, *, principal: Principal, document_id: str, version_id: str, field_name: str, value: str,
    page_num: int, sensitive: bool, bbox: Box,
) -> dict[str, Any]:
    """Add a value for a field the document did not have yet, already confirmed by the person who pointed at it.

    `sensitive` marks it for masking; anything added to an identity document is sensitive.
    """
    field_id = str(uuid.uuid4())
    session.execute(
        text(
            """
            INSERT INTO extracted_fields
              (id, document_id, version_id, tenant_id, is_active, is_sensitive, field_name, field_value, status, confidence,
               page_num, bbox_json, evidence_snippet, reviewed_by, reviewed_at, schema_version, ocr_engine)
            VALUES (:id, :doc, :ver, :tenant, true, :sensitive, :name, :value, 'ditemukan', 1.0,
                    :page, CAST(:bbox AS jsonb), 'Ditandai petugas di gambar halaman', :uid, now(), :schema, 'petugas')
            """
        ),
        {"id": field_id, "doc": document_id, "ver": version_id, "tenant": principal.tenant_id, "name": field_name, "value": value,
         "sensitive": sensitive, "page": page_num, "bbox": json.dumps(bbox), "uid": principal.user_id, "schema": REGION_SCHEMA_VERSION},
    )
    return {"id": field_id, "field_name": field_name, "field_value": value, "status": "ditemukan",
            "page_num": page_num, "bbox": bbox, "reviewed_by": principal.user_id}


def record_lesson(
    session: Session, *, principal: Principal, document_id: str, doc_kind: str, field_name: str, label: str,
    view: PageView, bbox_rel: Box, source: str,
) -> str:
    return save_template(
        session, tenant_id=principal.tenant_id, doc_kind=doc_kind, field_name=field_name, label=label, page_num=view.page_num,
        bbox_rel=bbox_rel, anchor_text=anchor_for(view, bbox_rel), source=source, document_id=document_id, user_id=principal.user_id,
    )


def _same(a: str, b: str) -> bool:
    return "".join(a.casefold().split()) == "".join(b.casefold().split())


def learn_from_correction(db: DatabaseManager, store: EncryptedFileStore, principal: Principal, document_id: str, field_id: str) -> str | None:
    """After a typed correction: find the corrected value on the page and remember where it was.

    Returns the lesson id, or None when nothing was learned (value not on the page, value appears
    in several places, or a person already drew a box for this field). Runs after the response has
    been sent; a failure here never affects the correction itself.
    """
    try:
        with db.principal_session(principal) as session:
            field = session.execute(
                text("SELECT field_name, field_value, page_num, ocr_engine FROM extracted_fields WHERE id = :f AND document_id = :d AND is_active"),
                {"f": field_id, "d": document_id},
            ).one_or_none()
            if field is None or not field.field_value:
                return None
            doc_kind = document_kind(session, document_id)
            if doc_kind == "dokumen_umum" and field.ocr_engine in {"label", "narrative", "qwen-vl", "conflict"}:
                # Confirming a variable-length sentence does not teach a fixed layout for unrelated files.
                return None
            drawn = session.execute(
                text("SELECT 1 FROM field_regions WHERE doc_kind = :k AND field_name = :n AND source = 'digambar'"), {"k": doc_kind, "n": field.field_name}
            ).one_or_none()
            page = load_stored_page(session, store, document_id, int(field.page_num))
            if drawn is not None or page is None:
                return None
            spec = field_spec(doc_kind, field.field_name)
            view = page.view()
            box = find_value_box(view, lambda span: _same(span, field.field_value) or _same(normalize_field_value(spec, span)[0], field.field_value))
            if box is None:
                return None
            return record_lesson(
                session, principal=principal, document_id=document_id, doc_kind=doc_kind, field_name=field.field_name,
                label=field_label(doc_kind, field.field_name), view=view, bbox_rel=box, source="koreksi",
            )
    except Exception as exc:  # noqa: BLE001 - learning is a bonus; the correction is already saved
        log.warning("learn_from_correction gagal: %s", type(exc).__name__)
        return None
