"""Extract document fields and atomically publish a version."""

from __future__ import annotations

import json
from collections.abc import Callable
import re
import uuid
from dataclasses import dataclass, field

import numpy as np
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.certificate_schemas import CERTIFICATE_SCHEMA_VERSION
from app.extractors import (
    EXTRACTOR_SCHEMA_VERSION,
    ClassificationResult,
    ExtractedFieldCandidate,
    KKMemberCandidate,
    classify_document,
    extract_certificate_fields,
    extract_kk_members,
    extract_kk_members_by_nik_anchor,
    extract_ktp_fields,
)
from app.field_regions import RegionTemplate, apply_templates, doc_kind_key
from app.ocr_cascade import SECOND_ENGINE, SecondReader, combine_fields, combine_members, route_page, text_to_words
from app.ocr_engines import active_engine
from app.region_reading import view_of
from app.ocr import OCRWord, PageInspectionResult, crop_evidence_png
from app.security import EncryptedFileStore


IDENTITY_PAGE_MAX_WORDS = 150
# An upload that matches no known type is still kept as a general document once it carries this
# many real words. Below that (blank or garbled scans) it stays quarantined for a reviewer.
GENERIC_DOCUMENT_MIN_WORDS = 8


_AMBIGUOUS_DIGITS = str.maketrans({"O": "0", "o": "0", "I": "1", "l": "1", "|": "1", "B": "8", "S": "5"})


def _has_sixteen_digit_number(page_text: str) -> bool:
    """True when the page shows something shaped like a NIK or KK number.

    OCR sometimes reads a digit as a letter, so a 16-character token counts when at least 12 of its
    characters are real digits and the rest are letters commonly confused with digits.
    """
    if re.search(r"(?<!\d)\d{16}(?!\d)", page_text):
        return True
    for token in re.findall(r"[0-9OoIlBS|]{16}", page_text):
        if sum(ch.isdigit() for ch in token) >= 12 and token.translate(_AMBIGUOUS_DIGITS).isdigit():
            return True
    return False


@dataclass
class ExtractedVersion:
    classification: ClassificationResult
    fields: dict[str, tuple[ExtractedFieldCandidate, str | None]]
    members: list[tuple[KKMemberCandidate, str | None]]
    status: str
    page_types: dict[int, str] = field(default_factory=dict)
    # Scanned pages the cascade router sent (or would send) to the second reader, with its reasons.
    routed_pages: dict[int, tuple[str, ...]] = field(default_factory=dict)


TaughtLookup = Callable[[str], list[RegionTemplate]]
READ_TYPES = ("ktp", "kk", "sertifikat")


def _read_page(
    page_type: str, words: list[OCRWord], full_text: str, page_num: int, image: np.ndarray | None, engine: str
) -> tuple[list[ExtractedFieldCandidate], list[KKMemberCandidate]]:
    """Run the extractor for one page type, stamped with the schema version and the reader."""
    fields: list[ExtractedFieldCandidate] = []
    members: list[KKMemberCandidate] = []
    if page_type == "ktp":
        fields = extract_ktp_fields(words, page_num=page_num, page_image=image)
    elif page_type == "kk":
        members = extract_kk_members(words, page_num=page_num, mode="structure_grid") or extract_kk_members_by_nik_anchor(
            words, page_num=page_num
        )
    elif page_type == "sertifikat":
        fields = extract_certificate_fields(words, full_text, page_num=page_num, page_image=image)
    version = CERTIFICATE_SCHEMA_VERSION if page_type == "sertifikat" else EXTRACTOR_SCHEMA_VERSION
    for item in (*fields, *members):
        item.schema_version = version
        item.ocr_engine = engine
    return fields, members


def _page_ocr_engine(page: PageInspectionResult) -> str:
    return active_engine().key if page.extraction_method == "paddleocr_ppocrv5" else "pdf_text_layer"


def _apply_taught_regions(
    lookup: TaughtLookup,
    doc_type: str,
    pages: list[PageInspectionResult],
    fields: dict[str, tuple[ExtractedFieldCandidate, str | None]],
    store: EncryptedFileStore,
    version_prefix: str,
) -> None:
    """Add or replace values using the boxes people taught for this kind of document."""
    certificate_type = fields["tipe_sertifikat"][0].field_value if "tipe_sertifikat" in fields else None
    templates = lookup(doc_kind_key(doc_type, certificate_type))
    if not templates:
        return
    by_num = {page.page_num: page for page in pages}
    views = {view.page_num: view for view in map(view_of, pages) if view is not None}
    for fc in apply_templates(templates, views, {name: pair[0] for name, pair in fields.items()}):
        page = by_num[fc.page_num]
        fc.ocr_engine = _page_ocr_engine(page)
        crop_key = _save_crop(store, version_prefix, f"taught_{fc.field_name}_p{fc.page_num}", page.rendered_image, fc.bbox)
        fields[fc.field_name] = (fc, crop_key)


def extract_version(
    pages: list[PageInspectionResult],
    store: EncryptedFileStore,
    version_prefix: str,
    taught_templates: TaughtLookup | None = None,
    second_reader: SecondReader | None = None,
) -> ExtractedVersion:
    combined_text = "\n".join(page.full_text for page in pages)
    classification = classify_document(combined_text)
    if classification.doc_type == "unrecognized":
        readable_words = sum(1 for tok in combined_text.split() if sum(ch.isalpha() for ch in tok) >= 2)
        if readable_words >= GENERIC_DOCUMENT_MIN_WORDS:
            # Clients upload whatever they have. Keep the default-deny sensitivity and treat it as a general document.
            classification = ClassificationResult("dokumen_umum", classification.sensitivity, 0.5)

    fields: dict[str, tuple[ExtractedFieldCandidate, str | None]] = {}
    members_by_row: list[tuple[KKMemberCandidate, str | None]] = []

    page_types: dict[int, str] = {}
    routed_pages: dict[int, tuple[str, ...]] = {}
    # Identity pages that produced nothing usable. One such page sends the whole file to review,
    # even when another page of the same bundle was read cleanly.
    incomplete_pages: list[int] = []
    for page in pages:
        page_num = page.page_num
        page_classification = classify_document(page.full_text)
        target_type = page_classification.doc_type
        if target_type == "unrecognized":
            # A page that is not itself an identity card must not be parsed as one just because the
            # file is. An NPWP or cover letter inside a KTP/KK bundle is kept as readable text.
            if classification.doc_type in ("ktp", "kk"):
                readable = sum(1 for tok in page.full_text.split() if sum(ch.isalpha() for ch in tok) >= 2)
                target_type = "dokumen_umum" if readable >= GENERIC_DOCUMENT_MIN_WORDS else "unrecognized"
            else:
                target_type = classification.doc_type
        elif (
            classification.doc_type == "dokumen_umum"
            and target_type in ("ktp", "kk")
            and (len(page.words) > IDENTITY_PAGE_MAX_WORDS or not _has_sixteen_digit_number(page.full_text))
        ):
            # A narrative page that merely mentions NIK or Kartu Keluarga is not an identity card:
            # it is long, or it carries no 16-digit number at all (a requirements list, for example).
            target_type = "dokumen_umum"
        page_types[page_num] = target_type
        page_fields, page_members = _read_page(
            target_type, page.words, page.full_text, page_num, page.rendered_image, _page_ocr_engine(page)
        )

        reasons = route_page(page, target_type, page_fields, page_members)
        if reasons:
            routed_pages[page_num] = reasons
            second_text = second_reader(page.rendered_image, target_type) if second_reader is not None else None
            # A page the first reader could not place may still be recognised from the second reading.
            second_type = target_type if target_type in READ_TYPES else classify_document(second_text or "").doc_type
            if second_text and second_type in READ_TYPES:
                second_fields, second_members = _read_page(
                    second_type, text_to_words(second_text), second_text, page_num, None, SECOND_ENGINE
                )
                page_fields = combine_fields(page_fields, second_fields)
                page_members = combine_members(page_members, second_members)
                target_type = page_types[page_num] = second_type

        if target_type == "ktp":
            for fc in page_fields:
                if page.low_resolution and fc.status == "ditemukan":
                    fc.status = "perlu_verifikasi"
                if fc.field_name == "nik" and not fc.field_value:
                    incomplete_pages.append(page_num)
                if fc.field_name not in fields or fc.status == "ditemukan":
                    crop_key = _save_crop(store, version_prefix, f"field_{fc.field_name}_p{page_num}", page.rendered_image, fc.bbox)
                    fields[fc.field_name] = (fc, crop_key)
        elif target_type == "kk":
            if not page_members:
                incomplete_pages.append(page_num)
            offset = len(members_by_row)
            for m_idx, mc in enumerate(page_members):
                mc.row_index = offset + m_idx + 1
                crop_key = _save_crop(store, version_prefix, f"kk_row_{mc.row_index}_p{page_num}", page.rendered_image, mc.bbox)
                members_by_row.append((mc, crop_key))
        elif target_type == "sertifikat":
            for fc in page_fields:
                if fc.field_name not in fields or (fields[fc.field_name][0].field_value is None and fc.field_value is not None):
                    crop_key = _save_crop(store, version_prefix, f"cert_{fc.field_name}_p{page_num}", page.rendered_image, fc.bbox)
                    fields[fc.field_name] = (fc, crop_key)

    # A mixed bundle is named after its most common page type (ties: the earliest page), not after
    # whichever keyword rule happened to fire first on the concatenated text.
    recognized = [t for _, t in sorted(page_types.items()) if t != "unrecognized"]
    if len(set(recognized)) > 1:
        dominant = max(dict.fromkeys(recognized), key=recognized.count)
        classification = ClassificationResult(dominant, classification.sensitivity, classification.confidence)

    if taught_templates is not None and classification.doc_type != "unrecognized":
        _apply_taught_regions(taught_templates, classification.doc_type, pages, fields, store, version_prefix)

    required_field = {"ktp": "nik", "sertifikat": "nomor_sertifikat"}.get(classification.doc_type)
    missing_required = required_field is not None and (
        required_field not in fields or not fields[required_field][0].field_value
    )
    needs_review = (
        classification.doc_type == "unrecognized"
        or missing_required
        or bool(incomplete_pages)
        or (classification.doc_type == "kk" and not members_by_row)
        or any(fc.status == "perlu_verifikasi" for fc, _ in fields.values())
        or any(mc.status == "perlu_verifikasi" or not mc.row_valid for mc, _ in members_by_row)
    )
    final_status = "needs_review" if needs_review else "ready"

    # A bundle inherits the strictest page or extracted PII field: KTP/KK/NIK/NPWP -> sensitive_pii,
    # and any populated sensitive field (such as insured party or land-title holder) -> at least confidential.
    has_id_pii = any(t in ("ktp", "kk") for t in page_types.values()) or any(
        fc.field_name in ("nik", "npwp") and bool(fc.field_value) for fc, _ in fields.values()
    )
    if classification.sensitivity != "sensitive_pii" and has_id_pii:
        classification = ClassificationResult(classification.doc_type, "sensitive_pii", classification.confidence)
    elif classification.sensitivity == "general" and any(fc.is_sensitive and bool(fc.field_value) for fc, _ in fields.values()):
        classification = ClassificationResult(classification.doc_type, "confidential", classification.confidence)
    return ExtractedVersion(classification, fields, members_by_row, final_status, page_types, routed_pages)


def _save_crop(
    store: EncryptedFileStore,
    version_prefix: str,
    tag: str,
    image: np.ndarray | None,
    bbox: list[float] | None,
) -> str | None:
    png = crop_evidence_png(image, bbox)
    return store.save_bytes(f"{version_prefix}/crops/{tag}.png.enc", png) if png else None


def publish_version(
    s: Session,
    document_id: str,
    version_id: str,
    tenant_id: str,
    document: ExtractedVersion,
) -> None:
    """Publish the extracted data in one document transaction."""
    s.execute(text("SELECT id FROM documents WHERE id = :did FOR UPDATE"), {"did": document_id})

    # Wipe any partial rows for THIS version_id (idempotent retry safety), deactivate prior versions
    s.execute(text("DELETE FROM extracted_fields WHERE version_id = :vid"), {"vid": version_id})
    s.execute(text("DELETE FROM kk_members WHERE version_id = :vid"), {"vid": version_id})

    s.execute(text("UPDATE extracted_fields SET is_active = false WHERE document_id = :did"), {"did": document_id})
    s.execute(text("UPDATE kk_members SET is_active = false WHERE document_id = :did"), {"did": document_id})
    s.execute(
        text("UPDATE document_versions SET status = 'superseded' WHERE document_id = :did AND id != :vid AND status IN ('ready', 'needs_review')"),
        {"did": document_id, "vid": version_id},
    )

    for fc, crop_key in document.fields.values():
        s.execute(
            text(
                """
                INSERT INTO extracted_fields
                  (id, document_id, version_id, tenant_id, is_active, is_sensitive, field_name, field_value, status, confidence, page_num, bbox_json, crop_storage_key, evidence_snippet, schema_version, ocr_engine)
                VALUES
                  (:id, :did, :vid, :tid, true, :sens, :fn, :fv, :st, :conf, :pnum, CAST(:bbox AS jsonb), :ckey, :snip, :sver, :oeng)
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
                "sver": fc.schema_version,
                "oeng": fc.ocr_engine,
            },
        )

    for mc, crop_key in document.members:
        s.execute(
            text(
                """
                INSERT INTO kk_members
                  (id, document_id, version_id, tenant_id, is_active, row_index, nama_lengkap, nik, jenis_kelamin, tempat_lahir, tanggal_lahir, agama, pendidikan, jenis_pekerjaan, status_hubungan, row_valid, status, confidence, page_num, bbox_json, crop_storage_key, validation_notes, schema_version, ocr_engine)
                VALUES
                  (:id, :did, :vid, :tid, true, :ridx, :nama, :nik, :jk, :tl, :tgl, :agama, :pend, :pek, :hub, :rval, :st, :conf, :pnum, CAST(:bbox AS jsonb), :ckey, :notes, :sver, :oeng)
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
                "sver": mc.schema_version,
                "oeng": mc.ocr_engine,
            },
        )

    for page_num, page_type in document.page_types.items():
        s.execute(
            text("UPDATE document_pages SET page_doc_type = :pt WHERE version_id = :vid AND page_num = :pn"),
            {"pt": page_type, "vid": version_id, "pn": page_num},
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
