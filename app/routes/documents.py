"""Document uploads, details, evidence, downloads, and deletion."""

from __future__ import annotations

import base64
import io
import json
import re
from pathlib import Path
from typing import Any

import fitz
from fastapi import APIRouter, File, Form, HTTPException, Query, Response, UploadFile, status
from sqlalchemy import text

from app import api_reference
from app.config import settings
from app.doc_catalog import parse_selection
from app.document_reading import load_pages_reading_content
from app.ocr import reader_configuration
from app.ocr_engines import active_engine
from app.workflow.actions import find as find_workflow
from app.routes.auth import CurrentPrincipal, require_perm
from app.raster_pages import read_rgb_page
from app.routes.dependencies import Database, FileStore, Ingest
from app.security import ValidationError, mask_nik, mask_sensitive_field
from app.structured.spreadsheet import XLSX_TYPE, csv_bytes, xlsx_bytes
from app.structured.v1 import MEMBER_COLUMNS

router = APIRouter()


def _describe_stage(status_val: str, processed_pages: int, page_count: int, error_message: str | None = None) -> str:
    if status_val == "queued":
        return "Menunggu antrean"
    if status_val == "processing":
        return f"Memproses halaman {processed_pages} dari {max(page_count, 1)}"
    if status_val == "needs_review":
        return "Perlu review field"
    if status_val == "ready":
        return "Selesai dibaca"
    if status_val == "failed":
        return error_message or "Gagal diproses"
    if status_val == "split":
        return "Dipecah menjadi beberapa dokumen"
    if status_val == "superseded":
        return "Diganti oleh versi berkas yang lebih baru"
    return status_val


@router.post("/batch", status_code=status.HTTP_202_ACCEPTED, **api_reference.UPLOAD_BATCH)
async def upload_batch(
    ingest_service: Ingest,
    principal: CurrentPrincipal,
    files: list[UploadFile] = File(..., description="Satu field multipart files untuk setiap PDF, gambar, DOCX atau XLSX."),
    is_demo_data: bool = Form(default=False),
    doc_types: list[str] = Form(default=[], description="Jenis dokumen yang diekstrak (lihat /api/v1/document-types). Kosong berarti otomatis."),
) -> dict[str, Any]:
    require_perm(principal, "doc:upload")
    if not files:
        raise HTTPException(status_code=400, detail="Minimal satu file diperlukan")
    try:
        requested = parse_selection(doc_types)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc

    results = []
    for uf in files:
        raw = await uf.read()
        try:
            queued = ingest_service.enqueue_upload(
                filename=uf.filename or "upload.bin",
                raw_bytes=raw,
                tenant_id=principal.tenant_id,
                owner_id=principal.user_id,
                is_demo_data=is_demo_data,
                requested_types=requested,
            )
        except ValidationError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc

        results.append(
            {
                "document_id": queued.document_id,
                "version_id": queued.version_id,
                "job_id": queued.job_id,
                "filename": uf.filename,
                "status": queued.status,
                "page_count": queued.page_count,
            }
        )
    return {"documents": results}

@router.post("/{document_id}/versions", status_code=status.HTTP_202_ACCEPTED, **api_reference.UPLOAD_VERSION)
async def replace_document_version(
    ingest_service: Ingest,
    document_id: str,
    principal: CurrentPrincipal,
    file: UploadFile = File(..., description="Satu PDF, gambar, DOCX atau XLSX untuk versi pengganti."),
) -> dict[str, Any]:
    require_perm(principal, "doc:upload")
    raw = await file.read()
    try:
        queued = ingest_service.enqueue_upload(
            filename=file.filename or "replacement.bin",
            raw_bytes=raw,
            tenant_id=principal.tenant_id,
            owner_id=principal.user_id,
            replace_document_id=document_id,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    return {
        "document_id": queued.document_id,
        "version_id": queued.version_id,
        "version_num": queued.version_num,
        "status": queued.status,
    }


@router.get("", **api_reference.LIST_DOCUMENTS)
def list_documents(principal: CurrentPrincipal, db_mgr: Database) -> dict[str, Any]:
    require_perm(principal, "doc:read")
    with db_mgr.principal_session(principal) as s:
        rows = s.execute(
            text(
                """
                SELECT
                  d.id,
                  d.filename,
                  d.mime_type,
                  d.doc_type,
                  d.sensitivity,
                  d.status,
                  d.current_version_num,
                  d.is_demo_data,
                  d.error_message,
                  d.created_at,
                  d.updated_at,
                  d.parent_id,
                  d.source_pages,
                  COALESCE(
                    (SELECT v.page_count FROM document_versions v
                     WHERE v.id = COALESCE(d.active_version_id,
                       (SELECT v2.id FROM document_versions v2 WHERE v2.document_id = d.id ORDER BY v2.version_num DESC LIMIT 1))),
                    1
                  ) AS page_count,
                  (SELECT count(*) FROM document_pages p
                   WHERE p.version_id = COALESCE(d.active_version_id,
                     (SELECT v2.id FROM document_versions v2 WHERE v2.document_id = d.id ORDER BY v2.version_num DESC LIMIT 1))
                     AND p.extraction_method = 'paddleocr_ppocrv5') AS ocr_pages_count,
                  (SELECT count(*) FROM document_pages p
                   WHERE p.version_id = COALESCE(d.active_version_id,
                     (SELECT v2.id FROM document_versions v2 WHERE v2.document_id = d.id ORDER BY v2.version_num DESC LIMIT 1))
                     AND p.status IN ('completed', 'done')) AS processed_pages_count,
                  (SELECT COALESCE(sum(p.processing_ms), 0) FROM document_pages p
                   WHERE p.version_id = COALESCE(d.active_version_id,
                     (SELECT v2.id FROM document_versions v2 WHERE v2.document_id = d.id ORDER BY v2.version_num DESC LIMIT 1))
                  ) AS processing_ms
                FROM documents d
                ORDER BY d.created_at DESC
                """
            )
        ).all()
    return {
        "documents": [
            {
                "document_id": r.id,
                "filename": r.filename,
                "created_at": r.created_at,
                "mime_type": r.mime_type,
                "doc_type": r.doc_type,
                "sensitivity": r.sensitivity,
                "status": r.status,
                "version": r.current_version_num,
                "is_demo_data": bool(r.is_demo_data),
                "parent_id": r.parent_id,
                "source_pages": list(r.source_pages or []),
                "page_count": int(r.page_count or 1),
                "ocr_pages_count": int(r.ocr_pages_count or 0),
                "processed_pages_count": int(r.processed_pages_count or 0),
                "processing_ms": round(float(r.processing_ms or 0)),
                "current_stage": _describe_stage(
                    r.status,
                    int(r.processed_pages_count or 0),
                    int(r.page_count or 1),
                    r.error_message,
                ),
            }
            for r in rows
        ]
    }

def _load_document_detail(
    db_mgr: Database,
    file_store: FileStore,
    document_id: str,
    principal: CurrentPrincipal,
    *,
    audit_action: str,
    audit_metadata: dict[str, Any] | None = None,
    expected_version: str | None = None,
) -> dict[str, Any]:
    with db_mgr.principal_session(principal) as s:
        doc = s.execute(
            text(
                """
                SELECT d.id, filename, mime_type, doc_type, sensitivity, d.status, active_version_id,
                       current_version_num, is_demo_data, error_message, requested_types, parent_id, source_pages,
                       (SELECT j.worker_id FROM ingest_jobs j
                        WHERE j.document_id = d.id AND j.version_id = d.active_version_id
                        ORDER BY j.created_at DESC LIMIT 1) AS worker_id
                FROM documents d
                WHERE d.id = :did
                """ + (" FOR SHARE" if audit_action == "document.export" else "")
            ),
            {"did": document_id},
        ).one_or_none()
        if doc is None:
            raise HTTPException(status_code=404, detail="Dokumen tidak ditemukan atau tidak diizinkan")

        if expected_version is not None and doc.active_version_id != expected_version:
            raise HTTPException(409, "Versi keluaran sudah berubah.")
        if settings.workflow_enabled and audit_action == "document.export" and doc.status != "ready":
            raise HTTPException(409, "Ekspor menunggu persetujuan versi aktif.")
        workflow = find_workflow(s, document_id)
        handoff = None
        if workflow:
            if audit_action == "document.export" and (
                doc.status != "ready" or workflow.resolution == "pending"
                or workflow.version_num != doc.current_version_num or workflow.version_id != doc.active_version_id
            ):
                raise HTTPException(409, "Ekspor ditahan sampai versi aktif disetujui.")
            handoff = {"version_id": workflow.version_id, "queue": workflow.queue,
                       "team": workflow.summary["team"], "resolution": workflow.resolution,
                       "rule_revision": workflow.summary["rule_revision"]}

        fields = s.execute(
            text(
                """
                SELECT id, field_name, field_value, is_sensitive, status, confidence, page_num, bbox_json, reviewed_by, schema_version, ocr_engine
                FROM extracted_fields
                WHERE document_id = :did AND is_active = true
                ORDER BY field_name ASC
                """
            ),
            {"did": document_id},
        ).all()

        kk_rows = s.execute(
            text(
                """
                SELECT id, row_index, nama_lengkap, nik, jenis_kelamin, tempat_lahir, tanggal_lahir, agama, jenis_pekerjaan, row_valid, status, confidence, page_num, bbox_json,
                       pendidikan, status_hubungan, golongan_darah, status_perkawinan, tanggal_perkawinan,
                       kewarganegaraan, no_paspor, no_kitap, nama_ayah, nama_ibu
                FROM kk_members
                WHERE document_id = :did AND is_active = true
                ORDER BY row_index ASC
                """
            ),
            {"did": document_id},
        ).all()

        pages = s.execute(
            text(
                """
                SELECT page_num, extraction_method, page_doc_type, status, attempts, processing_ms, encrypted_ocr_key
                FROM document_pages
                WHERE version_id = COALESCE(:vid, (SELECT id FROM document_versions WHERE document_id = :did ORDER BY version_num DESC LIMIT 1))
                ORDER BY page_num ASC
                """
            ),
            {"vid": doc.active_version_id, "did": document_id},
        ).all()

        # Only the documents this person may open are listed (row-level security applies).
        children = s.execute(text("""
            SELECT id, filename, doc_type, status, source_pages FROM documents
            WHERE parent_id = :did ORDER BY source_pages[1], id
        """), {"did": document_id}).all()
        parent = s.execute(text("SELECT id, filename FROM documents WHERE id = :pid"),
                           {"pid": doc.parent_id}).one_or_none() if doc.parent_id else None

    db_mgr.record_audit_event(
        actor_id=principal.user_id,
        action=audit_action,
        tenant_id=principal.tenant_id,
        document_id=document_id,
        metadata=audit_metadata,
    )

    page_count = max(len(pages), 1)
    ocr_pages_count = sum(1 for p in pages if p.extraction_method == "paddleocr_ppocrv5")
    processed_pages_count = sum(1 for p in pages if p.status in ("completed", "done"))
    total_processing_ms = round(sum(float(p.processing_ms or 0.0) for p in pages), 2)
    is_pii_doc = doc.sensitivity == "sensitive_pii" or doc.doc_type in {"ktp", "kk", "npwp"}
    allow_raw_text = (not is_pii_doc) or principal.allow_unmasked_nik

    enriched_pages, detected_tables, generic_pairs, total_words = load_pages_reading_content(
        pages, file_store, allow_raw_text=allow_raw_text
    )
    origins = {"label", "narrative", "conflict", "qwen-vl"}
    field_engine = next((f.ocr_engine for f in fields if f.ocr_engine and f.ocr_engine not in origins), None)
    engine_label = field_engine or (active_engine().key if ocr_pages_count > 0 else "pdf_text_layer")
    device_label = reader_configuration(doc.worker_id)[0] if ocr_pages_count > 0 else "digital"

    return {
        "document_id": doc.id,
        "filename": doc.filename,
        "mime_type": doc.mime_type,
        "doc_type": doc.doc_type,
        "sensitivity": doc.sensitivity,
        "status": doc.status,
        "requested_types": list(doc.requested_types or []),
        "source_pages": list(doc.source_pages or []),
        "parent": {"document_id": parent.id, "filename": parent.filename} if parent else None,
        "children": [{"document_id": c.id, "filename": c.filename, "doc_type": c.doc_type, "status": c.status,
                      "source_pages": list(c.source_pages or [])} for c in children],
        "active_version_id": doc.active_version_id,
        "version": doc.current_version_num,
        "is_demo_data": bool(doc.is_demo_data),
        "page_count": page_count,
        "ocr_pages_count": ocr_pages_count,
        "processed_pages_count": processed_pages_count,
        "workflow": handoff,
        "processing_ms": total_processing_ms,
        "word_count": total_words,
        "ocr_engine": engine_label,
        "ocr_device": device_label,
        "current_stage": _describe_stage(doc.status, processed_pages_count, page_count, doc.error_message),
        "error_message": doc.error_message,
        "pages": enriched_pages,
        "detected_tables": detected_tables,
        "generic_pairs": generic_pairs,
        "fields": [
            {
                "id": f.id,
                "field_name": f.field_name,
                "field_value": mask_sensitive_field(
                    f.field_name,
                    f.field_value,
                    is_sensitive=bool(f.is_sensitive),
                    allow_unmasked=principal.allow_unmasked_nik,
                ),
                "status": f.status,
                "confidence": f.confidence,
                "page_num": f.page_num,
                "bbox": f.bbox_json,
                "reviewed_by": f.reviewed_by,
                "schema_version": f.schema_version,
                "ocr_engine": f.ocr_engine,
            }
            for f in fields
        ],
        "kk_members": [
            {
                "id": m.id,
                "row_index": m.row_index,
                "nama_lengkap": m.nama_lengkap,
                "nik": mask_nik(m.nik, allow_unmasked=principal.allow_unmasked_nik),
                "jenis_kelamin": m.jenis_kelamin,
                "tempat_lahir": m.tempat_lahir,
                "tanggal_lahir": m.tanggal_lahir,
                "agama": m.agama,
                "jenis_pekerjaan": m.jenis_pekerjaan,
                "member_fields": {k: m._mapping[k] for k in MEMBER_COLUMNS if k != "nik"}
                                 if principal.allow_unmasked_nik else None,
                "row_valid": m.row_valid,
                "status": m.status,
                "confidence": m.confidence,
                "page_num": m.page_num,
                "bbox": m.bbox_json,
            }
            for m in kk_rows
        ],
    }


def _safe_filename_stem(filename: str) -> str:
    stem = Path(filename or "dokumen").stem
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("._-")
    return cleaned or "dokumen"


@router.get("/{document_id}", **api_reference.DETAIL_DOCUMENT)
def get_document_detail(
    db_mgr: Database,
    file_store: FileStore,
    document_id: str,
    principal: CurrentPrincipal,
) -> dict[str, Any]:
    require_perm(principal, "doc:read")
    return _load_document_detail(
        db_mgr, file_store, document_id, principal, audit_action="document.read"
    )


@router.get("/{document_id}/export", response_class=Response, **api_reference.EXPORT_DOCUMENT)
def export_document_extraction(
    db_mgr: Database,
    file_store: FileStore,
    document_id: str,
    principal: CurrentPrincipal,
    format: str = Query(default="json", pattern="^(json|csv|xlsx)$"),
    version_id: str | None = Query(default=None, description="Versi yang diharapkan dari antrean keluaran."),
) -> Response:
    require_perm(principal, "doc:read")
    detail = _load_document_detail(
        db_mgr,
        file_store,
        document_id,
        principal,
        audit_action="document.export",
        expected_version=version_id,
        audit_metadata={"format": format},
    )
    safe_stem = _safe_filename_stem(detail["filename"])

    if format == "json":
        payload = {
            "document_id": detail["document_id"],
            "filename": detail["filename"],
            "mime_type": detail["mime_type"],
            "doc_type": detail["doc_type"],
            "sensitivity": detail["sensitivity"],
            "status": detail["status"],
            "version": detail["version"],
            "page_count": detail["page_count"],
            "processing_ms": detail["processing_ms"],
            "ocr_engine": detail["ocr_engine"],
            "ocr_device": detail["ocr_device"],
            "fields": detail["fields"],
            "kk_members": detail["kk_members"],
            "workflow": detail["workflow"],
            "detected_tables": detail["detected_tables"],
            "generic_pairs": detail["generic_pairs"],
        }
        return Response(
            content=json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8"),
            media_type="application/json",
            headers={"Content-Disposition": f'attachment; filename="{safe_stem}-ekstraksi.json"', "Cache-Control": "no-store"},
        )

    try:
        content = xlsx_bytes(detail) if format == "xlsx" else csv_bytes(detail)
    except ValueError as exc:
        if str(exc) != "xlsx_limit":
            raise
        raise HTTPException(422, "Hasil melebihi batas ukuran Excel. Gunakan JSON atau CSV.") from None
    return Response(
        content=content,
        media_type=XLSX_TYPE if format == "xlsx" else "text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{safe_stem}-ekstraksi.{format}"',
                 "Cache-Control": "no-store"},
    )


@router.get("/{document_id}/evidence/{target_id}", **api_reference.EVIDENCE)
def get_source_evidence(
    db_mgr: Database,
    file_store: FileStore,
    document_id: str,
    target_id: str,
    principal: CurrentPrincipal,
) -> dict[str, Any]:
    require_perm(principal, "doc:read")
    with db_mgr.principal_session(principal) as s:
        field_row = s.execute(
            text(
                """
                SELECT ef.id, ef.field_name, ef.field_value, ef.is_sensitive, ef.page_num, ef.bbox_json,
                       ef.crop_storage_key, d.sensitivity
                FROM extracted_fields ef
                JOIN documents d ON d.id = ef.document_id
                WHERE ef.id = :tid AND ef.document_id = :did AND ef.is_active = true
                """
            ),
            {"tid": target_id, "did": document_id},
        ).one_or_none()

        member_row = None
        if field_row is None:
            member_row = s.execute(
                text(
                    """
                    SELECT km.id, km.row_index, km.nama_lengkap, km.nik, km.page_num, km.bbox_json,
                           km.crop_storage_key, d.sensitivity
                    FROM kk_members km
                    JOIN documents d ON d.id = km.document_id
                    WHERE km.id = :tid AND km.document_id = :did AND km.is_active = true
                    """
                ),
                {"tid": target_id, "did": document_id},
            ).one_or_none()

    if field_row is None and member_row is None:
        raise HTTPException(status_code=404, detail="Bukti sumber tidak ditemukan atau akses ditolak")

    db_mgr.record_audit_event(
        actor_id=principal.user_id,
        action="document.open_evidence",
        tenant_id=principal.tenant_id,
        document_id=document_id,
        metadata={"target_id": target_id},
    )

    if field_row is not None:
        crop_b64 = None
        may_view_crop = (field_row.sensitivity != "sensitive_pii" and not bool(field_row.is_sensitive)) or principal.allow_unmasked_nik
        if may_view_crop and field_row.crop_storage_key and file_store.exists(field_row.crop_storage_key):
            crop_b64 = base64.b64encode(file_store.read_bytes(field_row.crop_storage_key)).decode("ascii")
        val = mask_sensitive_field(
            field_row.field_name,
            field_row.field_value,
            is_sensitive=bool(field_row.is_sensitive),
            allow_unmasked=principal.allow_unmasked_nik,
        )
        return {
            "type": "field",
            "evidence_id": field_row.id,
            "document_id": document_id,
            "field_name": field_row.field_name,
            "field_value": val,
            "page_num": field_row.page_num,
            "bbox": field_row.bbox_json,
            "crop_png_base64": crop_b64,
        }

    assert member_row is not None
    crop_b64 = None
    if principal.allow_unmasked_nik and member_row.crop_storage_key and file_store.exists(member_row.crop_storage_key):
        crop_b64 = base64.b64encode(file_store.read_bytes(member_row.crop_storage_key)).decode("ascii")
    return {
        "type": "kk_member",
        "evidence_id": member_row.id,
        "document_id": document_id,
        "field_name": f"kk_baris_{member_row.row_index}",
        "field_value": mask_nik(member_row.nik, allow_unmasked=principal.allow_unmasked_nik),
        "page_num": member_row.page_num,
        "bbox": member_row.bbox_json,
        "crop_png_base64": crop_b64,
    }


@router.get("/{document_id}/file", response_class=Response, **api_reference.DOWNLOAD)
def download_original_file(
    db_mgr: Database,
    file_store: FileStore,
    document_id: str,
    principal: CurrentPrincipal,
) -> Response:
    require_perm(principal, "doc:read")
    with db_mgr.principal_session(principal) as s:
        row = s.execute(
            text(
                """
                SELECT d.filename, d.mime_type, d.doc_type, d.sensitivity, v.storage_key
                FROM documents d
                JOIN document_versions v ON v.id = d.active_version_id
                WHERE d.id = :did AND d.status IN ('ready', 'needs_review')
                  AND (d.doc_type <> 'unrecognized' OR d.owner_id = :uid)
                """
            ),
            {"did": document_id, "uid": principal.user_id},
        ).one_or_none()

    if row is None:
        raise HTTPException(status_code=404, detail="File tidak ditemukan atau akses ditolak")
    if (row.sensitivity == "sensitive_pii" or row.doc_type in {"ktp", "kk", "npwp"}) and not principal.allow_unmasked_nik:
        raise HTTPException(
            status_code=403,
            detail="Membuka file asli KTP/KK/NPWP memerlukan izin eksplisit pii:read_unmasked",
        )

    raw = file_store.read_bytes(row.storage_key)
    db_mgr.record_audit_event(
        actor_id=principal.user_id,
        action="document.download_file",
        tenant_id=principal.tenant_id,
        document_id=document_id,
    )
    return Response(
        content=raw,
        media_type=row.mime_type,
        headers={"Content-Disposition": f'inline; filename="{row.filename}"'},
    )


@router.get("/{document_id}/pages/{page_num}/preview", response_class=Response, **api_reference.PREVIEW_PAGE)
def preview_document_page(
    db_mgr: Database,
    file_store: FileStore,
    document_id: str,
    page_num: int,
    principal: CurrentPrincipal,
    version_id: str | None = None,
) -> Response:
    require_perm(principal, "doc:read")
    if page_num < 1:
        raise HTTPException(status_code=404, detail="Nomor halaman tidak valid")
    with db_mgr.principal_session(principal) as s:
        row = s.execute(
            text(
                """
                SELECT d.mime_type, d.doc_type, d.sensitivity, v.id AS version_id, v.storage_key, v.page_count
                FROM documents d
                JOIN document_versions v ON v.id = d.active_version_id
                WHERE d.id = :did AND d.status IN ('ready', 'needs_review')
                  AND (d.doc_type <> 'unrecognized' OR d.owner_id = :uid)
                """
            ),
            {"did": document_id, "uid": principal.user_id},
        ).one_or_none()

    if row is None:
        raise HTTPException(status_code=404, detail="Dokumen tidak ditemukan atau akses ditolak")
    if (row.sensitivity == "sensitive_pii" or row.doc_type in {"ktp", "kk", "npwp"}) and not principal.allow_unmasked_nik:
        raise HTTPException(
            status_code=403,
            detail="Membuka pratinjau halaman KTP/KK/NPWP memerlukan izin eksplisit pii:read_unmasked",
        )
    if version_id is not None and row.version_id != version_id:
        raise HTTPException(status_code=409, detail="Versi dokumen berubah. Periksa hasil pemrosesan terbaru.")
    if page_num > row.page_count:
        raise HTTPException(status_code=404, detail="Nomor halaman melebihi jumlah halaman dokumen")

    raw = file_store.read_bytes(row.storage_key)
    if row.mime_type == "application/pdf" or raw.startswith(b"%PDF-"):
        with fitz.open(stream=raw, filetype="pdf") as pdf:
            if page_num > pdf.page_count:
                raise HTTPException(status_code=404, detail="Nomor halaman melebihi jumlah halaman dokumen")
            png_bytes = pdf[page_num - 1].get_pixmap(dpi=150, alpha=False).tobytes("png")
    else:
        try:
            with read_rgb_page(raw, page_num - 1) as img:
                out = io.BytesIO()
                img.save(out, format="PNG")
                png_bytes = out.getvalue()
        except IndexError as exc:
            raise HTTPException(status_code=404, detail="Nomor halaman melebihi jumlah halaman dokumen") from exc

    db_mgr.record_audit_event(
        actor_id=principal.user_id,
        action="document.preview_page",
        tenant_id=principal.tenant_id,
        document_id=document_id,
        metadata={"page_num": page_num},
    )
    return Response(content=png_bytes, media_type="image/png")


@router.delete("/{document_id}", **api_reference.DELETE)
def delete_document_permanently(
    db_mgr: Database,
    file_store: FileStore,
    document_id: str,
    principal: CurrentPrincipal,
) -> dict[str, Any]:
    require_perm(principal, "doc:delete")
    with db_mgr.app_session(
        user_id=principal.user_id,
        tenant_id=principal.tenant_id,
        allow_sensitive_pii=True,
        allow_confidential=True,
    ) as s:
        doc = s.execute(
            text("SELECT id FROM documents WHERE id = :did"),
            {"did": document_id},
        ).one_or_none()
        if doc is None:
            raise HTTPException(status_code=404, detail="Dokumen tidak ditemukan")

        s.execute(text("DELETE FROM documents WHERE id = :did"), {"did": document_id})

    wiped_files = file_store.delete_prefix(f"{principal.tenant_id}/{document_id}")
    db_mgr.record_audit_event(
        actor_id=principal.user_id,
        action="document.delete",
        tenant_id=principal.tenant_id,
        document_id=document_id,
        metadata={"wiped_encrypted_blobs": wiped_files, "backup_retention_days": settings.backup_retention_days},
    )
    return {
        "status": "deleted",
        "document_id": document_id,
        "wiped_encrypted_blobs": wiped_files,
        "backup_retention_days": settings.backup_retention_days,
    }
