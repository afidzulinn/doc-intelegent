"""Pointing at a value on the page: read a box, save what it holds, remember where it was."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from sqlalchemy import text
from sqlalchemy.orm import Session

from app import api_reference
from app.field_regions import ALWAYS_SENSITIVE, delete_template, list_lessons, slugify_label
from app.page_views import StoredPage, load_stored_page
from app.region_reading import absolute_box, is_usable_box
from app.region_teaching import document_kind, field_label, insert_taught_field, read_box, record_lesson
from app.routes.auth import CurrentPrincipal, require_perm
from app.routes.dependencies import Database, FileStore
from app.routes.review import apply_field_review, lock_review_version
from app.workflow.actions import hold_after_review
from app.routes.schemas import RegionReadRequest, RegionTeachRequest, ReviewPatchRequest
from app.security import EncryptedFileStore, Principal

document_router = APIRouter()
lessons_router = APIRouter()


def _page_or_error(session: Session, store: EncryptedFileStore, principal: Principal, document_id: str, page_num: int) -> StoredPage:
    page = load_stored_page(session, store, document_id, page_num)
    if page is None:
        raise HTTPException(status_code=404, detail="Halaman tidak ditemukan atau akses ditolak")
    if page.is_identity and not principal.allow_unmasked_nik:
        raise HTTPException(status_code=403, detail="Membuka halaman KTP/KK/NPWP memerlukan izin eksplisit pii:read_unmasked")
    return page


def _usable_box(bbox: list[float]) -> list[float]:
    if not is_usable_box(bbox):
        raise HTTPException(status_code=422, detail="Kotak terlalu kecil. Tarik kotak mengelilingi tulisannya.")
    return bbox


@document_router.get("/{document_id}/pages/{page_num}/reading-image", response_class=Response, **api_reference.READING_IMAGE)
def get_reading_image(db_mgr: Database, file_store: FileStore, document_id: str, page_num: int,
                      principal: CurrentPrincipal, version_id: str | None = None) -> Response:
    require_perm(principal, "doc:read")
    with db_mgr.principal_session(principal) as session:
        page = _page_or_error(session, file_store, principal, document_id, page_num)
        if version_id is not None and page.version_id != version_id:
            raise HTTPException(409, "Versi dokumen berubah. Periksa hasil pemrosesan terbaru.")
    png, size = page.reading_image()
    headers = {"Cache-Control": "no-store"}
    if size:
        headers.update({"X-Reading-Width": str(size[0]), "X-Reading-Height": str(size[1])})
    db_mgr.record_audit_event(
        actor_id=principal.user_id, action="document.reading_image", tenant_id=principal.tenant_id, document_id=document_id, metadata={"page_num": page_num}
    )
    return Response(content=png, media_type="image/png", headers=headers)


@document_router.post("/{document_id}/regions/read", **api_reference.REGION_READ)
def read_region_of_page(db_mgr: Database, file_store: FileStore, document_id: str, req: RegionReadRequest, principal: CurrentPrincipal) -> dict[str, Any]:
    require_perm(principal, "doc:review")
    bbox = _usable_box(req.bbox)
    with db_mgr.principal_session(principal) as session:
        page = _page_or_error(session, file_store, principal, document_id, req.page_num)
        doc_kind = document_kind(session, document_id)
    return read_box(page.view(), bbox, doc_kind, req.field_name)


def _existing_field(session: Session, document_id: str, req: RegionTeachRequest) -> Any | None:
    """The field being corrected: by id, or by the name a new label would get."""
    if req.field_id:
        row = session.execute(
            text("SELECT id, field_name FROM extracted_fields WHERE id = :f AND document_id = :d AND is_active"), {"f": req.field_id, "d": document_id}
        ).one_or_none()
        if row is None:
            raise HTTPException(status_code=404, detail="Field tidak ditemukan")
        return row
    if not req.label or not slugify_label(req.label):
        raise HTTPException(status_code=422, detail="Isi nama field baru, atau pilih field yang dibetulkan")
    return session.execute(
        text("SELECT id, field_name FROM extracted_fields WHERE document_id = :d AND is_active AND field_name = :n"),
        {"d": document_id, "n": slugify_label(req.label)},
    ).one_or_none()


@document_router.post("/{document_id}/regions", **api_reference.REGION_TEACH)
def teach_region(db_mgr: Database, file_store: FileStore, document_id: str, req: RegionTeachRequest, principal: CurrentPrincipal) -> dict[str, Any]:
    require_perm(principal, "doc:review")
    bbox = _usable_box(req.bbox)
    value = " ".join(req.value.split())
    with db_mgr.principal_session(principal) as session:
        page = _page_or_error(session, file_store, principal, document_id, req.page_num)
        lock_review_version(session, document_id, page.version_id)
        view = page.view()
        box = absolute_box(view, bbox, margin=0)
        doc_kind = document_kind(session, document_id)
        existing = _existing_field(session, document_id, req)
        if existing is not None:
            field_name = existing.field_name
            label = req.label or field_label(doc_kind, field_name)
            review = ReviewPatchRequest(target_type="field", target_id=existing.id, new_value=value, reason="Ditandai di gambar halaman")
            field = apply_field_review(session, document_id, review, principal, file_store,
                                       marked_source=(req.page_num, box))
        else:
            field_name, label = slugify_label(req.label or ""), (req.label or "").strip()
            field = insert_taught_field(
                session, principal=principal, document_id=document_id, version_id=page.version_id, field_name=field_name, value=value, page_num=req.page_num,
                sensitive=page.is_identity or field_name in ALWAYS_SENSITIVE, bbox=box,
            )
            hold_after_review(session, document_id)
        lesson_id = record_lesson(
            session, principal=principal, document_id=document_id, doc_kind=doc_kind, field_name=field_name, label=label,
            view=view, bbox_rel=bbox, source="digambar",
        )
    db_mgr.record_audit_event(
        actor_id=principal.user_id, action="document.teach_region", tenant_id=principal.tenant_id, document_id=document_id,
        metadata={"field_name": field_name, "page_num": req.page_num, "doc_kind": doc_kind},
    )
    return {"field": field, "lesson_id": lesson_id, "doc_kind": doc_kind}


@lessons_router.get("", **api_reference.LESSONS)
def get_lessons(db_mgr: Database, principal: CurrentPrincipal) -> dict[str, Any]:
    require_perm(principal, "doc:read")
    with db_mgr.principal_session(principal) as session:
        return {"lessons": list_lessons(session)}


@lessons_router.delete("/{lesson_id}", **api_reference.LESSON_DELETE)
def forget_lesson(db_mgr: Database, lesson_id: str, principal: CurrentPrincipal) -> dict[str, Any]:
    require_perm(principal, "doc:review")
    with db_mgr.principal_session(principal) as session:
        if not delete_template(session, lesson_id):
            raise HTTPException(status_code=404, detail="Pelajaran tidak ditemukan")
    db_mgr.record_audit_event(actor_id=principal.user_id, action="lesson.delete", tenant_id=principal.tenant_id, document_id=None, metadata={"lesson_id": lesson_id})
    return {"deleted": True}
