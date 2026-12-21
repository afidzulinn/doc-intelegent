"""Insert the rows of a queued version, and the child documents of a split file."""
from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from app import PIPELINE_VERSION
from app.doc_catalog import CATALOG
from app.security import EncryptedFileStore, validate_upload_payload


@dataclass(frozen=True)
class Child:
    kind: str
    pages: tuple[int, ...]
    raw_bytes: bytes


def insert_version(session: Session, store: EncryptedFileStore, *, doc_id: str, tenant_id: str,
                   version_num: int, meta: Any, raw_bytes: bytes) -> tuple[str, str]:
    """Save the encrypted original, then add the version, its pages and one queued job."""
    version_id = str(uuid.uuid4())
    storage_key = f"{tenant_id}/{doc_id}/v{version_num}/original.enc"
    store.save_bytes(storage_key, raw_bytes)
    session.execute(text("""
        INSERT INTO document_versions
          (id, document_id, tenant_id, version_num, pipeline_version, storage_key, sha256_hash, file_size_bytes, page_count, status)
        VALUES (:vid, :did, :tid, :vn, :pv, :skey, :sha, :fsize, :pcnt, 'queued')
    """), {"vid": version_id, "did": doc_id, "tid": tenant_id, "vn": version_num, "pv": PIPELINE_VERSION,
           "skey": storage_key, "sha": meta.sha256_hash, "fsize": meta.file_size_bytes, "pcnt": meta.page_count})
    for pnum in range(1, meta.page_count + 1):
        session.execute(text("""
            INSERT INTO document_pages (id, document_id, version_id, tenant_id, page_num, status, pipeline_version)
            VALUES (:pid, :did, :vid, :tid, :pnum, 'pending', :pv)
            ON CONFLICT (version_id, page_num) DO NOTHING
        """), {"pid": str(uuid.uuid4()), "did": doc_id, "vid": version_id, "tid": tenant_id, "pnum": pnum,
               "pv": PIPELINE_VERSION})
    job_id = str(uuid.uuid4())
    session.execute(text("""
        INSERT INTO ingest_jobs (id, document_id, version_id, tenant_id, status, attempts, max_attempts)
        VALUES (:jid, :did, :vid, :tid, 'queued', 0, 3)
    """), {"jid": job_id, "did": doc_id, "vid": version_id, "tid": tenant_id})
    return version_id, job_id


def child_id(parent_version_id: str, index: int) -> str:
    """The same split of the same version always yields the same ids, so a retry adds nothing."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"docintel:{parent_version_id}:{index}"))


def child_filename(filename: str, kind: str, pages: tuple[int, ...]) -> str:
    stem = filename.rsplit(".", 1)[0]
    span = str(pages[0]) if len(pages) == 1 else f"{pages[0]}-{pages[-1]}"
    return f"{stem} ({CATALOG[kind].title}, hal. {span}).pdf"


def insert_children(session: Session, store: EncryptedFileStore, *, parent_id: str, parent_version_id: str,
                    tenant_id: str, owner_id: str, filename: str, is_demo: bool, children: list[Child]) -> list[str]:
    ids = []
    for index, child in enumerate(children, start=1):
        doc_id = child_id(parent_version_id, index)
        ids.append(doc_id)
        if session.scalar(text("SELECT 1 FROM documents WHERE id = :id"), {"id": doc_id}):
            continue
        name = child_filename(filename, child.kind, child.pages)
        meta = validate_upload_payload(name, child.raw_bytes)
        session.execute(text("""
            INSERT INTO documents (id, tenant_id, owner_id, filename, mime_type, doc_type, sensitivity, status,
                                   current_version_num, is_demo_data, requested_types, parent_id, parent_version_id, source_pages)
            VALUES (:id, :tid, :oid, :fn, :mt, 'pending', :sens, 'queued', 1, :demo, CAST(:req AS jsonb), :pid, :pvid, :pages)
        """), {"id": doc_id, "tid": tenant_id, "oid": owner_id, "fn": name, "mt": meta.mime_type,
               "sens": CATALOG[child.kind].sensitivity, "demo": bool(is_demo), "req": json.dumps([child.kind]),
               "pid": parent_id, "pvid": parent_version_id, "pages": list(child.pages)})
        insert_version(session, store, doc_id=doc_id, tenant_id=tenant_id, version_num=1, meta=meta,
                       raw_bytes=child.raw_bytes)
    return ids
