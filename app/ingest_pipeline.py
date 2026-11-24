"""Extract document fields, prepare embeddings, and atomically publish a version."""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from typing import TypedDict

import numpy as np
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.embeddings import EmbeddingEngine, format_pgvector
from app.extractors import (
    ClassificationResult,
    ExtractedFieldCandidate,
    KKMemberCandidate,
    NarrativeSection,
    classify_document,
    extract_certificate_fields,
    extract_kk_members,
    extract_ktp_fields,
    extract_narrative_sections,
)
from app.ocr import PageInspectionResult, crop_evidence_png
from app.security import EncryptedFileStore


@dataclass
class ExtractedVersion:
    classification: ClassificationResult
    fields: dict[str, tuple[ExtractedFieldCandidate, str | None]]
    members: list[tuple[KKMemberCandidate, str | None]]
    sections: list[NarrativeSection]
    status: str


class IndexedChunk(TypedDict):
    id: str
    page_num: int
    section_title: str
    chunk_index: int
    content: str
    bbox_json: str | None
    embedding: str


def extract_version(
    pages: list[PageInspectionResult],
    store: EncryptedFileStore,
    version_prefix: str,
) -> ExtractedVersion:
    combined_text = "\n".join(page.full_text for page in pages)
    classification = classify_document(combined_text)

    fields: dict[str, tuple[ExtractedFieldCandidate, str | None]] = {}
    members_by_row: list[tuple[KKMemberCandidate, str | None]] = []
    sections: list[NarrativeSection] = []

    for page in pages:
        page_num = page.page_num
        page_classification = classify_document(page.full_text)
        target_type = page_classification.doc_type
        if target_type == "unrecognized":
            target_type = classification.doc_type

        if target_type == "ktp":
            for fc in extract_ktp_fields(page.words, page_num=page_num, page_image=page.rendered_image):
                if fc.field_name not in fields or fc.status == "ditemukan":
                    crop_key = _save_crop(store, version_prefix, f"field_{fc.field_name}_p{page_num}", page.rendered_image, fc.bbox)
                    fields[fc.field_name] = (fc, crop_key)
        elif target_type == "kk":
            members = extract_kk_members(page.words, page_num=page_num, mode="structure_grid")
            offset = len(members_by_row)
            for m_idx, mc in enumerate(members):
                mc.row_index = offset + m_idx + 1
                crop_key = _save_crop(store, version_prefix, f"kk_row_{mc.row_index}_p{page_num}", page.rendered_image, mc.bbox)
                members_by_row.append((mc, crop_key))
        elif target_type == "sertifikat":
            f_list, secs = extract_certificate_fields(page.words, page.full_text, page_num=page_num, page_image=page.rendered_image)
            for fc in f_list:
                if fc.field_name not in fields or (fields[fc.field_name][0].field_value is None and fc.field_value is not None):
                    crop_key = _save_crop(store, version_prefix, f"cert_{fc.field_name}_p{page_num}", page.rendered_image, fc.bbox)
                    fields[fc.field_name] = (fc, crop_key)
            sections.extend(secs)
        elif target_type == "dokumen_umum":
            sections.extend(extract_narrative_sections(page.words, page.full_text, page_num=page_num))

    # Quarantine unrecognized documents to needs_review BEFORE indexing any search chunks
    if classification.doc_type == "unrecognized":
        sections = []

    required_field = {"ktp": "nik", "sertifikat": "nomor_sertifikat"}.get(classification.doc_type)
    missing_required = required_field is not None and (
        required_field not in fields or not fields[required_field][0].field_value
    )
    needs_review = (
        classification.doc_type == "unrecognized"
        or missing_required
        or (classification.doc_type == "kk" and not members_by_row)
        or any(fc.status == "perlu_verifikasi" for fc, _ in fields.values())
        or any(mc.status == "perlu_verifikasi" or not mc.row_valid for mc, _ in members_by_row)
    )
    final_status = "needs_review" if needs_review else "ready"
    return ExtractedVersion(classification, fields, members_by_row, sections, final_status)


def _save_crop(
    store: EncryptedFileStore,
    version_prefix: str,
    tag: str,
    image: np.ndarray | None,
    bbox: list[float] | None,
) -> str | None:
    png = crop_evidence_png(image, bbox)
    return store.save_bytes(f"{version_prefix}/crops/{tag}.png.enc", png) if png else None


def index_sections(sections: list[NarrativeSection], embedder: EmbeddingEngine) -> list[IndexedChunk]:
    # Compute embeddings on CPU outside DB lock for approved narrative chunks only
    chunk_rows: list[IndexedChunk] = []
    if sections:
        texts = [f"{sec.section_title}: {sec.content}" for sec in sections]
        vectors = embedder.embed_passages(texts)
        per_page_counter: dict[int, int] = {}
        for sec, vec in zip(sections, vectors):
            idx_in_page = per_page_counter.get(sec.page_num, 0)
            per_page_counter[sec.page_num] = idx_in_page + 1
            chunk_rows.append(
                {
                    "id": str(uuid.uuid4()),
                    "page_num": sec.page_num,
                    "section_title": sec.section_title,
                    "chunk_index": idx_in_page,
                    "content": f"{sec.section_title}\n{sec.content}",
                    "bbox_json": json.dumps(sec.bbox) if sec.bbox else None,
                    "embedding": format_pgvector(vec),
                }
            )
    return chunk_rows


def publish_version(
    s: Session,
    document_id: str,
    version_id: str,
    tenant_id: str,
    document: ExtractedVersion,
    chunk_rows: list[IndexedChunk],
) -> None:
    """Publish the extracted data and search index in one document transaction."""
    s.execute(text("SELECT id FROM documents WHERE id = :did FOR UPDATE"), {"did": document_id})

    # Wipe any partial rows for THIS version_id (idempotent retry safety), deactivate prior versions
    s.execute(text("DELETE FROM extracted_fields WHERE version_id = :vid"), {"vid": version_id})
    s.execute(text("DELETE FROM kk_members WHERE version_id = :vid"), {"vid": version_id})
    s.execute(text("DELETE FROM document_chunks WHERE version_id = :vid"), {"vid": version_id})

    s.execute(text("UPDATE extracted_fields SET is_active = false WHERE document_id = :did"), {"did": document_id})
    s.execute(text("UPDATE kk_members SET is_active = false WHERE document_id = :did"), {"did": document_id})
    s.execute(text("UPDATE document_chunks SET is_active = false WHERE document_id = :did"), {"did": document_id})
    s.execute(
        text("UPDATE document_versions SET status = 'superseded' WHERE document_id = :did AND id != :vid AND status IN ('ready', 'needs_review')"),
        {"did": document_id, "vid": version_id},
    )

    for fc, crop_key in document.fields.values():
        s.execute(
            text(
                """
                INSERT INTO extracted_fields
                  (id, document_id, version_id, tenant_id, is_active, is_sensitive, field_name, field_value, status, confidence, page_num, bbox_json, crop_storage_key, evidence_snippet)
                VALUES
                  (:id, :did, :vid, :tid, true, :sens, :fn, :fv, :st, :conf, :pnum, CAST(:bbox AS jsonb), :ckey, :snip)
                """
            ),
            {
                "id": str(uuid.uuid4()),
                "did": document_id,
                "vid": version_id,
                "tid": tenant_id,
                "sens": fc.is_sensitive,
                "fn": fc.field_name,
                "fv": fc.field_value,
                "st": fc.status,
                "conf": fc.confidence,
                "pnum": fc.page_num,
                "bbox": json.dumps(fc.bbox) if fc.bbox else "null",
                "ckey": crop_key,
                "snip": fc.evidence_snippet,
            },
        )

    for mc, crop_key in document.members:
        s.execute(
            text(
                """
                INSERT INTO kk_members
                  (id, document_id, version_id, tenant_id, is_active, row_index, nama_lengkap, nik, jenis_kelamin, tempat_lahir, tanggal_lahir, agama, pendidikan, jenis_pekerjaan, status_hubungan, row_valid, status, confidence, page_num, bbox_json, crop_storage_key, validation_notes)
                VALUES
                  (:id, :did, :vid, :tid, true, :ridx, :nama, :nik, :jk, :tl, :tgl, :agama, :pend, :pek, :hub, :rval, :st, :conf, :pnum, CAST(:bbox AS jsonb), :ckey, :notes)
                """
            ),
            {
                "id": str(uuid.uuid4()),
                "did": document_id,
                "vid": version_id,
                "tid": tenant_id,
                "ridx": mc.row_index,
                "nama": mc.nama_lengkap,
                "nik": mc.nik,
                "jk": mc.jenis_kelamin,
                "tl": mc.tempat_lahir,
                "tgl": mc.tanggal_lahir,
                "agama": mc.agama,
                "pend": mc.pendidikan,
                "pek": mc.jenis_pekerjaan,
                "hub": mc.status_hubungan,
                "rval": mc.row_valid,
                "st": mc.status,
                "conf": mc.confidence,
                "pnum": mc.page_num,
                "bbox": json.dumps(mc.bbox) if mc.bbox else "null",
                "ckey": crop_key,
                "notes": mc.validation_notes,
            },
        )

    for ch in chunk_rows:
        s.execute(
            text(
                """
                INSERT INTO document_chunks
                  (id, document_id, version_id, tenant_id, is_active, page_num, section_title, chunk_index, content, bbox_json, content_tsv, embedding)
                VALUES
                  (:id, :did, :vid, :tid, true, :pnum, :sec, :cidx, :content, CAST(:bbox AS jsonb), to_tsvector('simple', :content), CAST(:emb AS vector))
                """
            ),
            {
                "id": ch["id"],
                "did": document_id,
                "vid": version_id,
                "tid": tenant_id,
                "pnum": ch["page_num"],
                "sec": ch["section_title"],
                "cidx": ch["chunk_index"],
                "content": ch["content"],
                "bbox": ch["bbox_json"] or "null",
                "emb": ch["embedding"],
            },
        )

    s.execute(
        text("UPDATE document_versions SET status = :st, published_at = now() WHERE id = :vid"),
        {"st": document.status, "vid": version_id},
    )
    s.execute(
        text(
            """
            UPDATE documents
            SET doc_type = :dt,
                sensitivity = :sens,
                status = :st,
                active_version_id = :vid,
                error_message = NULL,
                updated_at = now()
            WHERE id = :did
            """
        ),
        {
            "dt": document.classification.doc_type,
            "sens": document.classification.sensitivity,
            "st": document.status,
            "vid": version_id,
            "did": document_id,
        },
    )
