"""What people have taught the reader: where a value sits on a kind of document.

A lesson is a box on a page plus the label found next to it. It is stored per workspace and
document kind ("ktp", "sertifikat:polis_penjaminan", ...) and applied to later documents of that
kind. Nothing is retrained: a lesson is a rule a person can read, check and delete.

Applying a lesson never weakens a check that already exists:
- a value the normal reading already found is kept when the lesson agrees with it;
- a value read from a taught box is accepted without review only when its format is valid, the
  same label sits next to the box (so the page really has the layout the lesson came from), and
  the words were already on the page rather than read again from a cut-out of the picture;
- everything else is filled in but marked for a person to check.
"""

from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.certificate_fields import normalize_field_value
from app.certificate_schemas import SCHEMA_BY_KEY, FieldSpec
from app.extractors import ExtractedFieldCandidate
from app.region_reading import Box, PageView, anchor_matches, read_region

REGION_SCHEMA_VERSION = "taught-region-v1"
TAUGHT_CONFIDENCE = 0.9
UNSURE_CONFIDENCE = 0.5
ALWAYS_SENSITIVE = frozenset({"nik", "npwp", "nomor_kk"})
_SLUG_RE = re.compile(r"[^a-z0-9]+")


@dataclass(frozen=True)
class RegionTemplate:
    id: str
    doc_kind: str
    field_name: str
    label: str
    page_num: int
    bbox_rel: Box
    anchor_text: str
    source: str


def doc_kind_key(doc_type: str, certificate_type: str | None) -> str:
    """The same key review history uses: certificates are split by their recognised type."""
    return f"sertifikat:{certificate_type or 'umum'}" if doc_type == "sertifikat" else doc_type


def slugify_label(label: str) -> str:
    return _SLUG_RE.sub("_", label.strip().casefold()).strip("_")[:40]


def field_spec(doc_kind: str, field_name: str, label: str = "") -> FieldSpec:
    """The schema's own definition of a field, or a plain text field for one a person invented."""
    schema = SCHEMA_BY_KEY.get(doc_kind.partition(":")[2])
    for spec in schema.fields if schema else ():
        if spec.name == field_name:
            return spec
    return FieldSpec(name=field_name, label=label or field_name, aliases=())


def _row_to_template(row: Any) -> RegionTemplate:
    bbox = row.bbox_rel if not isinstance(row.bbox_rel, str) else json.loads(row.bbox_rel)
    return RegionTemplate(row.id, row.doc_kind, row.field_name, row.label, int(row.page_num), [float(v) for v in bbox], row.anchor_text or "", row.source)


def load_templates(session: Session, doc_kind: str) -> list[RegionTemplate]:
    rows = session.execute(
        text("SELECT id, doc_kind, field_name, label, page_num, bbox_rel, anchor_text, source FROM field_regions WHERE doc_kind = :k ORDER BY field_name"),
        {"k": doc_kind},
    ).all()
    return [_row_to_template(row) for row in rows]


def list_lessons(session: Session) -> list[dict[str, Any]]:
    """Every lesson in the caller's workspace, with how many values it has produced so far."""
    rows = session.execute(
        text(
            """
            SELECT r.id, r.doc_kind, r.field_name, r.label, r.page_num, r.source, r.anchor_text, r.updated_at,
                   (SELECT count(*) FROM extracted_fields f
                    WHERE f.is_active AND f.field_name = r.field_name AND f.schema_version = :ver AND f.ocr_engine <> 'petugas') AS used
            FROM field_regions r ORDER BY r.doc_kind, r.label
            """
        ),
        {"ver": REGION_SCHEMA_VERSION},
    ).all()
    return [
        {"id": r.id, "doc_kind": r.doc_kind, "field_name": r.field_name, "label": r.label, "page_num": r.page_num, "source": r.source,
         "has_anchor": bool(r.anchor_text), "used": int(r.used), "updated_at": r.updated_at.isoformat()}
        for r in rows
    ]


def save_template(
    session: Session, *, tenant_id: str, doc_kind: str, field_name: str, label: str, page_num: int, bbox_rel: Box,
    anchor_text: str, source: str, document_id: str, user_id: str,
) -> str:
    """Store a lesson. A newer lesson for the same field of the same document kind replaces the older one."""
    return str(
        session.execute(
            text(
                """
                INSERT INTO field_regions (id, tenant_id, doc_kind, field_name, label, page_num, bbox_rel, anchor_text, source, source_document_id, created_by)
                VALUES (:id, :tenant, :kind, :field, :label, :page, CAST(:bbox AS jsonb), :anchor, :source, :doc, :uid)
                ON CONFLICT (tenant_id, doc_kind, field_name) DO UPDATE
                SET label = EXCLUDED.label, page_num = EXCLUDED.page_num, bbox_rel = EXCLUDED.bbox_rel, anchor_text = EXCLUDED.anchor_text,
                    source = EXCLUDED.source, source_document_id = EXCLUDED.source_document_id, created_by = EXCLUDED.created_by, updated_at = now()
                RETURNING id
                """
            ),
            {"id": str(uuid.uuid4()), "tenant": tenant_id, "kind": doc_kind, "field": field_name, "label": label, "page": page_num,
             "bbox": json.dumps([round(v, 5) for v in bbox_rel]), "anchor": anchor_text, "source": source, "doc": document_id, "uid": user_id},
        ).scalar_one()
    )


def delete_template(session: Session, template_id: str) -> bool:
    return session.execute(text("DELETE FROM field_regions WHERE id = :i RETURNING id"), {"i": template_id}).one_or_none() is not None


def _same_value(a: str | None, b: str | None) -> bool:
    return "".join((a or "").casefold().split()) == "".join((b or "").casefold().split())


def _proposal(template: RegionTemplate, view: PageView, current: ExtractedFieldCandidate | None) -> ExtractedFieldCandidate | None:
    read = read_region(view, template.bbox_rel)
    if not read.text:
        return None
    spec = field_spec(template.doc_kind, template.field_name, template.label)
    value, valid = normalize_field_value(spec, read.text)
    same_layout = anchor_matches(view, template.bbox_rel, template.anchor_text)
    has_value = current is not None and bool(current.field_value)

    if has_value and _same_value(current.field_value, value):
        return None  # both ways of reading agree; the existing value and its status stand
    if has_value and current.status == "ditemukan" and not same_layout:
        return None  # a confident reading is not overruled by a box from a different layout
    # A part of the picture read again can lose a thin letter at its edge ("ID001" read as "D001"
    # on a blurred test scan), so only words the page already had are accepted without a person.
    reread = read.source == "baca_ulang"
    trusted = valid and same_layout and not has_value and not reread
    note = "Dibaca dari area yang pernah ditandai petugas"
    if reread:
        note += "; potongan gambarnya dibaca ulang"
    elif has_value:
        note += "; berbeda dari hasil baca biasa"
    elif not same_layout:
        note += "; tata letak halaman ini berbeda"
    elif not valid:
        note += "; formatnya tidak sesuai"
    return ExtractedFieldCandidate(
        field_name=template.field_name,
        field_value=value,
        status="ditemukan" if trusted else "perlu_verifikasi",
        confidence=round(min(read.confidence, TAUGHT_CONFIDENCE), 4) if trusted else UNSURE_CONFIDENCE,
        page_num=view.page_num,
        bbox=read.bbox if view.image is not None else None,
        evidence_snippet=note,
        # A lesson never makes a value less protected than the field already was
        is_sensitive=spec.sensitive or template.field_name in ALWAYS_SENSITIVE or (current is not None and current.is_sensitive),
        schema_version=REGION_SCHEMA_VERSION,
    )


def apply_templates(
    templates: list[RegionTemplate], views: dict[int, PageView], current: dict[str, ExtractedFieldCandidate]
) -> list[ExtractedFieldCandidate]:
    """Values the lessons add or change for one document. `current` is what normal reading produced."""
    proposals = []
    for template in templates:
        view = views.get(template.page_num)
        if view is None:
            continue
        proposal = _proposal(template, view, current.get(template.field_name))
        if proposal is not None:
            proposals.append(proposal)
    return proposals
