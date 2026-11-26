"""RLS-governed RAG feedback capture and PII-aware retraining dataset curation.

Every read runs through ``DatabaseManager.principal_session`` so PostgreSQL RLS decides which
feedback rows, chunks, and reviewed fields a caller can curate. Records are returned in memory
(never written as plaintext to server disk).
"""

from __future__ import annotations

import base64
import json
import uuid
from datetime import datetime, timezone
from typing import Any, Literal

from sqlalchemy import text

from app.db import DatabaseManager
from app.inference import SYSTEM_PROMPT, build_grounded_user_prompt
from app.security import NIK_PATTERN, EncryptedFileStore, Principal, mask_nik

ExportFormat = Literal["ragas_eval", "embedding_triplets", "sft_qwen", "ocr_crops"]
EXPORT_FORMATS: tuple[str, ...] = ("ragas_eval", "embedding_triplets", "sft_qwen", "ocr_crops")
SENSITIVITY_RANK = {"general": 0, "confidential": 1, "sensitive_pii": 2}


class FeedbackError(ValueError):
    """Raised when feedback references chunks the caller cannot see."""


class ExportPermissionError(PermissionError):
    """Raised when an unredacted export is requested without explicit PII clearance."""


def _highest_sensitivity(values: list[str]) -> str:
    return max(values, key=lambda v: SENSITIVITY_RANK.get(v, 2), default="general")


def _mask_text(value: str | None) -> str | None:
    if value is None:
        return None
    return NIK_PATTERN.sub(lambda m: mask_nik(m.group(0)) or "", value)


def _scrub(value: Any, redact: bool) -> Any:
    """Recursively mask 16-digit NIKs in strings when redaction is requested."""
    if not redact:
        return value
    if isinstance(value, str):
        return _mask_text(value)
    if isinstance(value, list):
        return [_scrub(v, redact) for v in value]
    if isinstance(value, dict):
        return {k: _scrub(v, redact) for k, v in value.items()}
    return value


def _load_json(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, str):
        value = json.loads(value)
    return list(value or [])


# --------------------------------------------------------------------------- feedback


def record_feedback(
    db: DatabaseManager,
    principal: Principal,
    *,
    question: str,
    verdict: str,
    system_answer: str | None,
    corrected_answer: str | None,
    verified_chunk_ids: list[str],
    rejected_chunk_ids: list[str],
    notes: str | None,
) -> dict[str, str]:
    """Snapshot RLS-visible evidence chunks and persist feedback with inherited sensitivity."""
    wanted = list(dict.fromkeys([*verified_chunk_ids, *rejected_chunk_ids]))
    with db.principal_session(principal) as s:
        rows = s.execute(
            text(
                """
                SELECT c.id, c.document_id, c.version_id, c.page_num, c.section_title, c.content,
                       d.filename, d.sensitivity
                FROM document_chunks c
                JOIN documents d ON d.id = c.document_id
                WHERE c.id = ANY(:ids)
                """
            ),
            {"ids": wanted},
        ).all()
        by_id = {r.id: r for r in rows}
        if set(wanted) - by_id.keys():
            raise FeedbackError("Chunk bukti tidak ditemukan atau tidak diizinkan")

        def snapshot(ids: list[str]) -> list[dict[str, Any]]:
            return [
                {
                    "chunk_id": r.id,
                    "document_id": r.document_id,
                    "version_id": r.version_id,
                    "filename": r.filename,
                    "page_num": r.page_num,
                    "section_title": r.section_title,
                    "content": r.content,
                }
                for r in (by_id[i] for i in dict.fromkeys(ids))
            ]

        sensitivities = [r.sensitivity for r in rows]
        free_text = " ".join(filter(None, (question, system_answer, corrected_answer, notes)))
        if NIK_PATTERN.search(free_text):
            sensitivities.append("sensitive_pii")
        sensitivity = _highest_sensitivity(sensitivities)

        feedback_id = str(uuid.uuid4())
        s.execute(
            text(
                """
                INSERT INTO rag_feedback (
                    id, tenant_id, user_id, sensitivity, question, system_answer, verdict,
                    corrected_answer, verified_passages_json, rejected_passages_json, notes, created_at
                ) VALUES (
                    :id, :tid, :uid, :sens, :q, :sys, :verdict,
                    :corr, CAST(:verified AS jsonb), CAST(:rejected AS jsonb), :notes, :ts
                )
                """
            ),
            {
                "id": feedback_id,
                "tid": principal.tenant_id,
                "uid": principal.user_id,
                "sens": sensitivity,
                "q": question,
                "sys": system_answer,
                "verdict": verdict,
                "corr": corrected_answer,
                "verified": json.dumps(snapshot(verified_chunk_ids)),
                "rejected": json.dumps(snapshot(rejected_chunk_ids)),
                "notes": notes,
                "ts": datetime.now(timezone.utc),
            },
        )
        s.execute(
            text(
                """
                INSERT INTO rag_feedback_documents (feedback_id, document_id, tenant_id)
                VALUES (:fid, :did, :tid)
                """
            ),
            [
                {"fid": feedback_id, "did": doc_id, "tid": principal.tenant_id}
                for doc_id in sorted({r.document_id for r in rows})
            ],
        )

    db.record_audit_event(
        actor_id=principal.user_id,
        action="rag.feedback",
        tenant_id=principal.tenant_id,
        metadata={
            "feedback_id": feedback_id,
            "verdict": verdict,
            "sensitivity": sensitivity,
            "verified_count": len(verified_chunk_ids),
            "rejected_count": len(rejected_chunk_ids),
        },
    )
    return {"feedback_id": feedback_id, "sensitivity": sensitivity, "verdict": verdict}


# --------------------------------------------------------------------------- export


def _curated_feedback(db: DatabaseManager, principal: Principal) -> list[Any]:
    with db.principal_session(principal) as s:
        return s.execute(
            text(
                """
                SELECT id, question, system_answer, verdict, corrected_answer,
                       verified_passages_json, rejected_passages_json, sensitivity
                FROM rag_feedback
                WHERE verdict IN ('approved', 'corrected')
                ORDER BY created_at ASC
                """
            )
        ).all()


def _ground_truth(row: Any) -> str:
    return (row.corrected_answer if row.verdict == "corrected" else row.system_answer) or ""


def _export_ragas(rows: list[Any]) -> list[dict[str, Any]]:
    records = []
    for r in rows:
        verified = _load_json(r.verified_passages_json)
        records.append(
            {
                "feedback_id": r.id,
                "question": r.question,
                "ground_truth": _ground_truth(r),
                "contexts": [p["content"] for p in verified],
                "reference_chunk_ids": [p["chunk_id"] for p in verified],
                "sensitivity": r.sensitivity,
            }
        )
    return records


def _export_triplets(db: DatabaseManager, principal: Principal, rows: list[Any]) -> list[dict[str, Any]]:
    records = []
    with db.principal_session(principal) as s:
        for r in rows:
            verified = _load_json(r.verified_passages_json)
            negatives = [p["content"] for p in _load_json(r.rejected_passages_json)]
            if not negatives and verified:
                # Hard negative: another active chunk of the same document the caller can still see.
                hard = s.execute(
                    text(
                        """
                        SELECT content FROM document_chunks
                        WHERE document_id = :did AND is_active = true AND NOT (id = ANY(:exclude))
                        ORDER BY chunk_index ASC
                        LIMIT 1
                        """
                    ),
                    {"did": verified[0]["document_id"], "exclude": [p["chunk_id"] for p in verified]},
                ).scalar_one_or_none()
                if hard:
                    negatives = [hard]
            for pos in verified:
                for neg in negatives:
                    records.append(
                        {"feedback_id": r.id, "query": r.question, "positive": pos["content"], "negative": neg}
                    )
    return records


def _export_sft(rows: list[Any]) -> list[dict[str, Any]]:
    records = []
    for r in rows:
        verified = _load_json(r.verified_passages_json)
        rejected = _load_json(r.rejected_passages_json)
        blocks = [
            {
                "evidence_id": p["chunk_id"],
                "document_id": p["document_id"],
                "filename": p["filename"],
                "page_num": p["page_num"],
                "content": p["content"],
            }
            for p in [*verified, *rejected]
        ]
        target = {"status": "ok", "answer": _ground_truth(r), "evidence_ids": [f"B{i}" for i in range(1, len(verified) + 1)]}
        records.append(
            {
                "feedback_id": r.id,
                "messages": [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": build_grounded_user_prompt(r.question, blocks)},
                    {"role": "assistant", "content": json.dumps(target, ensure_ascii=False)},
                ],
            }
        )
    return records


def _export_ocr_crops(
    db: DatabaseManager, store: EncryptedFileStore, principal: Principal, redact_pii: bool
) -> list[dict[str, Any]]:
    with db.principal_session(principal) as s:
        rows = s.execute(
            text(
                """
                SELECT ef.id, ef.document_id, ef.field_name, ef.field_value, ef.page_num, ef.bbox_json,
                       ef.crop_storage_key, ef.is_sensitive, d.doc_type, d.sensitivity
                FROM extracted_fields ef
                JOIN documents d ON d.id = ef.document_id
                WHERE ef.is_active = true AND ef.reviewed_by IS NOT NULL AND ef.crop_storage_key IS NOT NULL
                ORDER BY ef.document_id, ef.field_name
                """
            )
        ).all()

    records = []
    for r in rows:
        if redact_pii and (
            r.is_sensitive or r.sensitivity == "sensitive_pii" or NIK_PATTERN.search(r.field_value or "")
        ):
            # Masked labels must never be paired with unmasked pixels, so PII crops are excluded outright.
            continue
        if not store.exists(r.crop_storage_key):
            continue
        records.append(
            {
                "field_id": r.id,
                "document_id": r.document_id,
                "doc_type": r.doc_type,
                "field_name": r.field_name,
                "page_num": r.page_num,
                "bbox": r.bbox_json,
                "crop_png_base64": base64.b64encode(store.read_bytes(r.crop_storage_key)).decode("ascii"),
                "ground_truth_text": r.field_value or "",
            }
        )
    return records


def export_curated_dataset(
    db: DatabaseManager,
    store: EncryptedFileStore,
    principal: Principal,
    export_format: str,
    redact_pii: bool = True,
) -> list[dict[str, Any]]:
    """Build curated training/evaluation records visible to ``principal`` under PostgreSQL RLS."""
    if export_format not in EXPORT_FORMATS:
        raise ValueError(f"Format ekspor tidak dikenal: {export_format}")
    if not redact_pii and not (principal.allow_sensitive_pii and principal.allow_unmasked_nik):
        raise ExportPermissionError(
            "Ekspor tanpa redaksi memerlukan izin pii:read_sensitive dan pii:read_unmasked"
        )

    if export_format == "ocr_crops":
        records = _export_ocr_crops(db, store, principal, redact_pii)
    else:
        rows = _curated_feedback(db, principal)
        if export_format == "ragas_eval":
            records = _export_ragas(rows)
        elif export_format == "embedding_triplets":
            records = _export_triplets(db, principal, rows)
        else:
            records = _export_sft(rows)
        records = [_scrub(rec, redact_pii) for rec in records]

    db.record_audit_event(
        actor_id=principal.user_id,
        action="dataset.export",
        tenant_id=principal.tenant_id,
        metadata={"format": export_format, "count": len(records), "redact_pii": redact_pii},
    )
    return records
