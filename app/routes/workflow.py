"""Workflow rules, version-scoped human decisions and local system handoff."""
from fastapi import APIRouter, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from app.api_reference import operation
from app.config import settings
from app.routes.auth import CurrentPrincipal, require_perm
from app.routes.dependencies import Database
from app.workflow import actions
from app.workflow.policy import Kind, Rule, lookup, save
from app.structured.general import EXTRA_FIELDS
from app.structured.qwen import runtime_status
from app.structured.v1 import MEMBER_COLUMNS
from app.structured.v2 import mapping
from app.structured.results import approved, correct_member
from app.worker_status import worker_status

router = APIRouter()


@router.get("/workflow/rules/{kind}", **operation(
    "Operasional", "Konfigurasi alur", "Aturan jenis dokumen dan konteks internal untuk pekerjaan berikutnya.",
    permission="doc:read"))
def read_rule(kind: Kind, db: Database, principal: CurrentPrincipal) -> dict:
    require_perm(principal, "doc:read")
    with db.principal_session(principal) as session:
        rule, revision = lookup(session, kind)
    schema = mapping(kind)
    if kind == "dokumen_umum" and schema:
        schema["additional"] = EXTRA_FIELDS
    return {"kind": kind, "policy": rule, "revision": revision, "mapping": schema,
            "review_locked": settings.review_locked, "qwen_enabled": settings.qwen_vl_enabled,
            "qwen": runtime_status(worker_status()),
            "enabled": settings.workflow_enabled, "mode": settings.agent_mode, "engine": settings.ocr_engine}


@router.put("/workflow/rules/{kind}", **operation(
    "Operasional", "Atur validasi dan tujuan", "Perubahan berlaku untuk evaluasi baru pada tenant aktif.",
    permission="doc:review", errors=(409, 422)))
def configure(kind: Kind, rule: Rule, db: Database, principal: CurrentPrincipal,
              expected_revision: int | None = Query(default=None, ge=0)) -> dict:
    require_perm(principal, "doc:review")
    if not settings.workflow_enabled:
        raise HTTPException(409, "Alur lokal belum diaktifkan.")
    if settings.review_locked:
        rule.manual = True
    with db.principal_session(principal) as session:
        revision = save(session, kind, rule, principal.user_id, principal.tenant_id, expected_revision)
        if revision is None:
            raise HTTPException(409, "Aturan sudah berubah. Muat ulang sebelum menyimpan.")
    db.record_audit_event(principal.user_id, "workflow.rule", principal.tenant_id,
                          metadata={"kind": kind, "revision": revision})
    return {"kind": kind, "revision": revision, "policy": rule}


@router.get("/documents/{document_id}/workflow", **operation(
    "Dokumen", "Keputusan alur", "Jalur tiap halaman dan status penyerahan versi aktif.",
    permission="doc:read", errors=(404,)))
def result(document_id: str, db: Database, principal: CurrentPrincipal, progress: bool = False) -> dict:
    require_perm(principal, "doc:read")
    with db.principal_session(principal) as session:
        doc = session.execute(text("SELECT status, active_version_id FROM documents WHERE id=:id"),
                              {"id": document_id}).one_or_none()
        if not doc:
            raise HTTPException(404, "Dokumen tidak ditemukan.")
        if progress and doc.status in {"queued", "processing"}:
            counts = session.execute(text("""
                SELECT count(*) AS pages, count(*) FILTER (WHERE p.status='completed') AS completed,
                       count(*) FILTER (WHERE p.extraction_method='digital_text') AS digital,
                       count(*) FILTER (WHERE p.extraction_method='paddleocr_ppocrv5') AS ocr
                FROM documents d JOIN document_versions v ON v.document_id=d.id AND v.version_num=d.current_version_num
                JOIN document_pages p ON p.version_id=v.id WHERE d.id=:id
            """), {"id": document_id}).mappings().one()
            return {"status": doc.status, "run": None, "progress": dict(counts)}
        row = actions.find(session, document_id)
        current = row and row.version_num == row.current_version_num and row.version_id == doc.active_version_id
        return {"status": doc.status, "run": actions.describe(session, row) if current else None}


_approval = operation(
    "Review", "Setujui keluaran", "Melepas satu versi yang telah diperiksa ke antrean lokal.",
    permission="doc:review", errors=(404, 409))
_approval["openapi_extra"]["x-required-permissions"] = ["doc:read", "doc:review"]


@router.post("/documents/{document_id}/workflow/{version_id}/approve", **_approval)
def approve(document_id: str, version_id: str, db: Database, principal: CurrentPrincipal) -> dict:
    require_perm(principal, "doc:review")
    require_perm(principal, "doc:read")
    with db.principal_session(principal) as session:
        row = actions.find(session, document_id, lock=True)
        if not row:
            raise HTTPException(404, "Alur dokumen tidak ditemukan.")
        if row.version_id != version_id or row.resolution != "pending" or row.status != "needs_review":
            raise HTTPException(409, "Versi atau keputusan sudah berubah.")
        if row.sensitivity == "sensitive_pii":
            require_perm(principal, "pii:read_unmasked")
            require_perm(principal, "pii:read_sensitive")
        if actions.blockers(session, row):
            raise HTTPException(409, "Selesaikan kekurangan atau unggah versi yang telah diperbaiki.")
        actions.approve(session, document_id, version_id, principal.user_id)
    db.record_audit_event(principal.user_id, "workflow.approve", principal.tenant_id, document_id,
                          {"version": version_id})
    return {"version_id": version_id, "status": "ready", "resolution": "reviewed"}


@router.get("/workflow/outbox", **operation(
    "Operasional", "Antrean keluaran", "Rujukan versi siap yang dapat diambil oleh sistem lokal berizin.",
    permission="doc:read"))
def outbox(db: Database, principal: CurrentPrincipal, queue: str | None = None,
           limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0)) -> dict:
    require_perm(principal, "doc:read")
    with db.principal_session(principal) as session:
        return {"items": actions.outbox(session, queue, limit, offset)}


_ACCESS = ["doc:read", "pii:read_sensitive", "pii:read_unmasked", "confidential:read"]
_structured = operation("Dokumen", "Baca kolom terverifikasi", "Hanya versi aktif yang disetujui petugas.",
                        permission="doc:read", errors=(404, 409))
_structured["openapi_extra"]["x-required-permissions"] = _ACCESS


@router.get("/documents/{document_id}/structured/{version_id}", **_structured)
def structured(document_id: str, version_id: str, db: Database, principal: CurrentPrincipal, response: Response) -> dict:
    for permission in _ACCESS:
        require_perm(principal, permission)
    with db.principal_session(principal) as session:
        row = actions.find(session, document_id, lock=True)
        if not row:
            raise HTTPException(404, "Dokumen tidak ditemukan.")
        data = approved(session, document_id, version_id, row.doc_type)
        if data is None:
            raise HTTPException(409, "Versi aktif perlu disetujui petugas.")
    response.headers["Cache-Control"] = "no-store"
    db.record_audit_event(principal.user_id, "document.structured", principal.tenant_id, document_id,
                          {"version": version_id})
    return data


class MemberCorrection(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, hide_input_in_errors=True)
    column: str = Field(max_length=40)
    value: str | None = Field(max_length=240)


_correction = operation("Review", "Koreksi isian anggota KK", "Perubahan menahan kembali keluaran versi ini.",
                        permission="doc:review", errors=(404, 409, 422))
_correction["openapi_extra"]["x-required-permissions"] = [*_ACCESS, "doc:review"]


@router.patch("/documents/{document_id}/workflow/{version_id}/members/{member_id}", **_correction)
def edit_member(document_id: str, version_id: str, member_id: str, edit: MemberCorrection,
                db: Database, principal: CurrentPrincipal) -> dict:
    for permission in (*_ACCESS, "doc:review"):
        require_perm(principal, permission)
    if edit.column not in MEMBER_COLUMNS or edit.column == "nik" or (edit.value and not edit.value.isprintable()):
        raise HTTPException(422, "Pilih kolom anggota yang tersedia. Gunakan verifikasi NIK untuk nomor identitas.")
    with db.principal_session(principal) as session:
        row = actions.find(session, document_id, lock=True)
        if not row or row.doc_type != "kk" or row.version_id != version_id or row.version_num != row.current_version_num:
            raise HTTPException(409, "Periksa versi KK yang aktif.")
        if not correct_member(session, document_id, version_id, member_id, edit.column, edit.value or None,
                              principal.user_id):
            raise HTTPException(404, "Baris anggota tidak ditemukan.")
    db.record_audit_event(principal.user_id, "document.member.correct", principal.tenant_id, document_id,
                          {"version": version_id, "member": member_id, "column": edit.column})
    return {"status": "needs_review"}
