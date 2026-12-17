"""Read approved records and correct one member cell within the document lock."""
from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.structured.v1 import COLUMNS, MEMBER_COLUMNS, MEMBER_VIEW, VERSION
from app.workflow.actions import hold_after_review


def approved(session: Session, doc: str, version: str, kind: str) -> dict | None:
    if kind not in COLUMNS:
        return None
    params = {"doc": doc, "version": version}
    where = " WHERE document_id=:doc AND version_id=:version"
    row = session.execute(text(f"SELECT * FROM hasil_{kind}" + where), params).mappings().one_or_none()
    if row is None:
        return None
    result = {"schema_version": VERSION, "kind": kind, "record": dict(row)}
    if kind == "kk":
        result["members"] = [dict(m) for m in session.execute(
            text(f"SELECT * FROM {MEMBER_VIEW}" + where + " ORDER BY row_index"), params).mappings()]
    return result


def correct_member(session: Session, doc: str, version: str, member_id: str,
                   name: str, value: str | None, actor: str) -> bool:
    if name not in MEMBER_COLUMNS or name == "nik":
        return False
    # Only the predeclared column can enter SQL. A cell edit never verifies the rest of a row.
    updated = session.scalar(text(f"""
        UPDATE kk_members SET {name}=:value, status='perlu_verifikasi', reviewed_by=:actor, reviewed_at=now()
        WHERE document_id=:doc AND version_id=:version AND id=:member AND is_active
        RETURNING id
    """), {"doc": doc, "version": version, "member": member_id, "value": value, "actor": actor})
    if updated:
        hold_after_review(session, doc)
    return bool(updated)
