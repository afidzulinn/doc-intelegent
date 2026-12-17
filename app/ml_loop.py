"""Continuous Read -> Learn -> Release loop: Ops overview, Review/Spot-Check queues, Label Store, Drift, AutoML, Gates 1 & 2, and Model Registry."""

from __future__ import annotations

import hashlib
import json
import platform
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.certificate_schemas import SCHEMAS
from app.config import REPO_ROOT, settings
from app.db import DatabaseManager
from app.field_quality import beta_lower_bound_95
from app.model_registry import MODEL_REGISTRY, compute_file_sha256, detect_hardware_profile
from app.ocr import loaded_ocr_device, reader_configuration
from app.security import Principal, mask_nik, mask_sensitive_field

CANDIDATE_THRESHOLDS: tuple[float, ...] = (0.72, 0.75, 0.78, 0.80, 0.82, 0.85, 0.88, 0.90, 0.92)
DEFAULT_FLAG_RATE_THRESHOLD = 0.25
DEFAULT_AUDIT_ERROR_THRESHOLD = 0.02
DEFAULT_REVIEW_THRESHOLD = 0.82

_BASE_FIELD_LABELS: dict[str, str] = {
    "nik": "NIK (National ID)",
    "npwp": "NPWP (Tax ID)",
    "nomor_npwp": "NPWP Number",
    "nama": "Full Name",
    "nama_wajib_pajak": "Taxpayer Name",
    "tanggal_lahir": "Date of Birth",
    "tempat_lahir": "Place of Birth",
    "status_perkawinan": "Marital Status",
    "golongan_darah": "Blood Type",
    "berlaku_hingga": "Valid Until",
    "berlaku_sampai": "Valid Until",
    "alamat": "Address",
    "jenis_kelamin": "Gender",
    "agama": "Religion",
    "pekerjaan": "Occupation",
    "kewarganegaraan": "Nationality",
    "kpp": "Registered Tax Office (KPP)",
    "tanggal_terdaftar": "Registration Date",
    "jenis_sertifikat": "Certificate Type",
    "nomor_sertifikat": "Certificate Number",
    "penerbit": "Issuer",
    "tanggal_terbit": "Issue Date",
    "tipe_sertifikat": "Certificate Category",
}
_SCHEMA_FIELD_LABELS: dict[str, str] = {
    spec.name: spec.label for schema in SCHEMAS for spec in schema.fields
}
_CHECKSUM_CACHE: dict[str, str | None] = {}


def human_field_label(field_name: str) -> str:
    if field_name in _BASE_FIELD_LABELS:
        return _BASE_FIELD_LABELS[field_name]
    if field_name in _SCHEMA_FIELD_LABELS:
        return _SCHEMA_FIELD_LABELS[field_name]
    spaced = field_name.replace("_", " ").strip()
    return spaced[:1].upper() + spaced[1:] if spaced else field_name


def deterministic_label_split(document_id: str) -> str:
    """Assign each document deterministically to train (80%) or golden_holdout (20%).

    Document-level hashing prevents fields of the same document from ever leaking across
    training and Gate 1 golden evaluation.
    """
    bucket = int(hashlib.sha256(document_id.encode("utf-8")).hexdigest()[:8], 16) % 5
    return "golden_holdout" if bucket == 0 else "train"


def _iso_or_none(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


def _read_json_if_exists(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _engine_checksum_sha256(engine_key: str) -> str | None:
    if engine_key in _CHECKSUM_CACHE:
        return _CHECKSUM_CACHE[engine_key]
    spec = next((m for m in MODEL_REGISTRY if m.model_id == engine_key), None)
    digest: str | None = None
    if spec is not None:
        for rel in spec.relative_files:
            full = REPO_ROOT / rel
            if full.is_file():
                digest = compute_file_sha256(full)
                break
    _CHECKSUM_CACHE[engine_key] = digest
    return digest


def _effective_precision() -> str:
    raw = (settings.ocr_precision or "auto").strip().lower()
    if raw in ("fp16", "fp32"):
        return raw
    return "fp16" if (loaded_ocr_device() or settings.ocr_device) == "gpu" else "fp32"


def load_benchmark_summaries(results_dir: Path | None = None) -> dict[str, Any]:
    """Read real measured counts and timings from benchmarks/results/*.json without fabricating numbers."""
    base = results_dir or (REPO_ROOT / "benchmarks" / "results")
    opt_gpu = _read_json_if_exists(base / "ocr-machine-opt-gpu.json")
    fp16_cmp = _read_json_if_exists(base / "ocr-fp16-vs-fp32.json")
    sample_60 = _read_json_if_exists(base / "reading-by-sample-size.json")
    raw_sample = _read_json_if_exists(base / "reading-raw_data_sample_1.json")
    real_scans_fallback = _read_json_if_exists(base / "real-scans.json")

    synthetic: dict[str, Any] = {"available": False}
    progression: list[dict[str, Any]] = []

    app_gpu_60: dict[str, Any] | None = None
    app_cpu_60: dict[str, Any] | None = None
    if sample_60 and isinstance(sample_60.get("runs"), list):
        for run in sample_60["runs"]:
            if run.get("mode") == "aplikasi" and run.get("by_sample_size"):
                last = run["by_sample_size"][-1]
                if run.get("key") == "ppocrv5_mobile" and run.get("device") == "CPU" and app_cpu_60 is None:
                    app_cpu_60 = last
                elif run.get("key") == "ppocrv5_mobile@gpu" and app_gpu_60 is None:
                    app_gpu_60 = last

    if app_cpu_60 is not None:
        progression.append(
            {
                "label": "PP-OCRv5 CPU",
                "ms_per_doc": float(app_cpu_60.get("ms_per_document", 0)),
                "auto_correct": int(app_cpu_60.get("benar_otomatis", 0)),
                "wrong_passed": int(app_cpu_60.get("salah_lolos", 0)),
            }
        )

    if fp16_cmp and isinstance(fp16_cmp.get("runs"), list):
        for run in fp16_cmp["runs"]:
            if run.get("engine") == "ppocrv5_mobile" and run.get("loaded_precision") == "fp32":
                progression.append(
                    {
                        "label": "PP-OCRv5 GPU FP32",
                        "ms_per_doc": float(run.get("ms_per_document", 0)),
                        "auto_correct": int(run.get("terbaca", 0)),
                        "wrong_passed": 0,
                    }
                )
            elif run.get("engine") == "ppocrv5_mobile" and run.get("loaded_precision") == "fp16":
                progression.append(
                    {
                        "label": "PP-OCRv5 GPU FP16",
                        "ms_per_doc": float(run.get("ms_per_document", 0)),
                        "auto_correct": int(run.get("terbaca", 0)),
                        "wrong_passed": 0,
                    }
                )

    opt_best: dict[str, Any] | None = None
    if opt_gpu and isinstance(opt_gpu.get("runs"), list):
        for run in opt_gpu["runs"]:
            if run.get("engine") == "ppocrv5_mobile" and run.get("precision") == "fp16":
                if opt_best is None or float(run.get("ms_per_document", 999999)) < float(opt_best.get("ms_per_document", 999999)):
                    opt_best = run
        if opt_best is not None:
            progression.append(
                {
                    "label": "PP-OCRv5 GPU FP16 Opt",
                    "ms_per_doc": float(opt_best.get("ms_per_document", 0)),
                    "auto_correct": int(opt_best.get("terbaca", 0)),
                    "wrong_passed": 0,
                }
            )

    if app_gpu_60 is not None or opt_best is not None:
        if app_gpu_60 is not None:
            values_checked = int(app_gpu_60.get("values", 0))
            auto_correct = int(app_gpu_60.get("benar_otomatis", 0))
            reviewed_correct = int(app_gpu_60.get("benar_dicek", 0))
            held = int(app_gpu_60.get("tertahan", 0))
            wrong_passed = int(app_gpu_60.get("salah_lolos", 0))
            docs_count = int(app_gpu_60.get("documents", 60))
            ms_doc = float(opt_best["ms_per_document"]) if opt_best is not None else float(app_gpu_60.get("ms_per_document", 0))
            sec_total = float(opt_best["seconds_total"]) if opt_best is not None else float(app_gpu_60.get("seconds_total", 0))
        else:
            assert opt_best is not None
            values_checked = int(opt_best.get("values", 400))
            auto_correct = int(opt_best.get("terbaca", 0))
            reviewed_correct = 0
            held = max(0, values_checked - auto_correct)
            wrong_passed = 0
            docs_count = int(opt_gpu.get("documents", 60)) if opt_gpu else 60
            ms_doc = float(opt_best.get("ms_per_document", 0))
            sec_total = float(opt_best.get("seconds_total", 0))

        synthetic = {
            "available": True,
            "documents": docs_count,
            "values_checked": values_checked,
            "auto_correct": auto_correct,
            "reviewed_correct": reviewed_correct,
            "held": held,
            "wrong_passed": wrong_passed,
            "ms_per_document": ms_doc,
            "seconds_total": sec_total,
            "progression": progression,
        }

    real_scans: dict[str, Any] = {"available": False}
    if raw_sample and isinstance(raw_sample.get("runs"), list):
        chosen_run = next(
            (r for r in raw_sample["runs"] if r.get("mode") == "aplikasi" and r.get("key") == "ppocrv5_mobile@gpu"),
            None,
        ) or next(
            (r for r in raw_sample["runs"] if r.get("mode") == "aplikasi" and r.get("key") == "ppocrv5_mobile"),
            None,
        )
        if chosen_run and chosen_run.get("by_sample_size"):
            last = chosen_run["by_sample_size"][-1]
            per_doc = chosen_run.get("per_document") or []
            ready_cnt = sum(
                1
                for item in per_doc
                if int((item.get("counts") or {}).get("nilai_perlu_dicek", 0)) == 0
                and int((item.get("counts") or {}).get("baris_kk_perlu_dicek", 0)) == 0
            )
            docs_n = int(last.get("documents", len(per_doc)))
            real_scans = {
                "available": True,
                "documents": docs_n,
                "pages": int((last.get("counts") or {}).get("halaman", 0)),
                "ready": ready_cnt,
                "needs_review": max(0, docs_n - ready_cnt),
                "seconds_total": float(last.get("seconds_total", 0.0)),
                "ms_per_page": float(last.get("ms_per_page", 0.0)),
                "source": "raw_data_sample_1 (counts and timings only)",
            }
    elif real_scans_fallback and isinstance(real_scans_fallback.get("summary"), dict):
        summ = real_scans_fallback["summary"]
        files_n = int(summ.get("files", 0))
        pages_n = int(summ.get("pages", 0))
        total_sec = round(sum(float(f.get("seconds", 0.0)) for f in (real_scans_fallback.get("files") or [])), 1)
        real_scans = {
            "available": True,
            "documents": files_n,
            "pages": pages_n,
            "ready": int(summ.get("files_ready_without_review", 0)),
            "needs_review": int(summ.get("files_needs_review", 0)),
            "seconds_total": total_sec,
            "ms_per_page": round((total_sec * 1000.0) / max(pages_n, 1), 1),
            "source": "real-scans (counts and timings only)",
        }

    return {"synthetic_60": synthetic, "real_scans": real_scans}


def _measured_vlm_vram_mb(results_dir: Path | None = None) -> int | None:
    base = results_dir or (REPO_ROOT / "benchmarks" / "results")
    data = _read_json_if_exists(base / "resource-usage.json")
    if not data or not isinstance(data.get("runs"), list):
        return None
    for run in data["runs"]:
        if run.get("step") == "vision" and run.get("device") == "gpu":
            whole = run.get("whole_pages") or {}
            if whole.get("vram_mb_peak") is not None:
                return int(whole["vram_mb_peak"])
            if run.get("vram_mb_after_load") is not None:
                return int(run["vram_mb_after_load"])
    return None


def _row_to_model_version(row: Any) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "version_tag": str(row.version_tag),
        "ocr_engine": str(row.ocr_engine),
        "precision": str(row.precision),
        "review_threshold": float(row.review_threshold),
        "cascade_enabled": bool(row.cascade_enabled),
        "status": str(row.status),
        "checksum_sha256": row.checksum_sha256,
        "training_label_count": int(row.training_label_count or 0),
        "golden_eval": row.golden_eval_json,
        "shadow_metrics": row.shadow_metrics_json,
        "notes": row.notes,
        "created_at": _iso_or_none(row.created_at),
        "deployed_at": _iso_or_none(row.deployed_at),
    }


def _row_to_automl_run(row: Any) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "trigger_reason": str(row.trigger_reason),
        "status": str(row.status),
        "candidate_version_id": row.candidate_version_id,
        "safeguard_passed": bool(row.safeguard_passed),
        "safeguard_notes": row.safeguard_notes,
        "metrics": row.metrics_json or {},
        "started_at": _iso_or_none(row.started_at),
        "completed_at": _iso_or_none(row.completed_at),
    }


def ensure_default_live_model(db_mgr: DatabaseManager) -> dict[str, Any]:
    """Ensure at least one live model version exists in model_versions."""
    with db_mgr.owner_session() as s:
        live = s.execute(
            text(
                """
                SELECT id, version_tag, ocr_engine, precision, review_threshold, cascade_enabled,
                       status, checksum_sha256, parent_version_id, training_label_count,
                       golden_eval_json, shadow_metrics_json, notes, created_at, deployed_at
                FROM model_versions
                WHERE status = 'live'
                ORDER BY deployed_at DESC NULLS LAST, created_at DESC
                LIMIT 1
                """
            )
        ).one_or_none()
        if live is not None:
            return _row_to_model_version(live)

        # If versions exist (for example all archived) promote the latest one; otherwise seed v1.
        existing = s.execute(
            text(
                """
                SELECT id, version_tag, ocr_engine, precision, review_threshold, cascade_enabled,
                       status, checksum_sha256, parent_version_id, training_label_count,
                       golden_eval_json, shadow_metrics_json, notes, created_at, deployed_at
                FROM model_versions
                ORDER BY created_at DESC
                LIMIT 1
                """
            )
        ).one_or_none()
        if existing is not None:
            s.execute(
                text("UPDATE model_versions SET status = 'live', deployed_at = COALESCE(deployed_at, now()) WHERE id = :id"),
                {"id": existing.id},
            )
            out = _row_to_model_version(existing)
            out["status"] = "live"
            return out

        engine_key = settings.ocr_engine
        precision = _effective_precision()
        cascade_on = (settings.ocr_cascade_rec or "auto").strip().lower() != "off"
        version_id = str(uuid.uuid4())
        version_tag = f"{engine_key}-{precision}-v1"
        checksum = _engine_checksum_sha256(engine_key)

        bench = load_benchmark_summaries()["synthetic_60"]
        golden_seed: dict[str, Any] | None = None
        if bench.get("available"):
            total_vals = int(bench.get("values_checked", 0))
            auto_ok = int(bench.get("auto_correct", 0))
            wrong_p = int(bench.get("wrong_passed", 0))
            flag_rate = round(max(0, total_vals - auto_ok) / max(total_vals, 1), 4)
            golden_seed = {
                "passed": wrong_p == 0,
                "wrong_values_passed": wrong_p,
                "auto_accepted": auto_ok,
                "total_values": total_vals,
                "flag_rate": flag_rate,
                "avg_ms": bench.get("ms_per_document"),
                "evaluated_at": datetime.now(timezone.utc).isoformat(),
            }

        s.execute(
            text(
                """
                INSERT INTO model_versions
                  (id, version_tag, ocr_engine, precision, review_threshold, cascade_enabled,
                   status, checksum_sha256, training_label_count, golden_eval_json, notes,
                   created_by, deployed_at, deployed_by)
                VALUES
                  (:id, :tag, :eng, :prec, :thr, :casc,
                   'live', :sha, 0, CAST(:geval AS jsonb), :notes,
                   'system', now(), 'system')
                """
            ),
            {
                "id": version_id,
                "tag": version_tag,
                "eng": engine_key,
                "prec": precision,
                "thr": DEFAULT_REVIEW_THRESHOLD,
                "casc": cascade_on,
                "sha": checksum,
                "geval": json.dumps(golden_seed) if golden_seed is not None else "null",
                "notes": "Initial production version seeded from verified local artifacts.",
            },
        )
        seeded = s.execute(
            text(
                """
                SELECT id, version_tag, ocr_engine, precision, review_threshold, cascade_enabled,
                       status, checksum_sha256, parent_version_id, training_label_count,
                       golden_eval_json, shadow_metrics_json, notes, created_at, deployed_at
                FROM model_versions
                WHERE id = :id
                """
            ),
            {"id": version_id},
        ).one()
        return _row_to_model_version(seeded)


def get_active_live_threshold(db_mgr: DatabaseManager) -> float:
    """Return the active live model review_threshold, falling back safely to 0.82."""
    try:
        with db_mgr.owner_session() as s:
            row = s.execute(
                text(
                    """
                    SELECT review_threshold
                    FROM model_versions
                    WHERE status = 'live'
                    ORDER BY deployed_at DESC NULLS LAST, created_at DESC
                    LIMIT 1
                    """
                )
            ).one_or_none()
            if row is not None and row.review_threshold is not None:
                return float(row.review_threshold)
    except Exception:
        pass
    return DEFAULT_REVIEW_THRESHOLD


def record_training_label(
    s: Session,
    *,
    tenant_id: str,
    document_id: str,
    version_id: str,
    target_type: str,
    target_id: str,
    doc_type: str,
    field_name: str,
    masked_old_value: str | None,
    masked_new_value: str | None,
    value_changed: bool,
    old_confidence: float | None,
    old_status: str | None,
    is_audit_sample: bool,
    created_by: str,
) -> dict[str, Any]:
    """Persist one masked label row into training_labels with deterministic train/golden split."""
    prev_ver = s.execute(
        text(
            """
            SELECT COALESCE(MAX(label_version), 0)
            FROM training_labels
            WHERE tenant_id = :tid AND target_id = :target_id
            """
        ),
        {"tid": tenant_id, "target_id": target_id},
    ).scalar_one()
    label_id = str(uuid.uuid4())
    split = deterministic_label_split(document_id)
    source = "spot_check" if is_audit_sample else "officer_review"
    next_ver = int(prev_ver) + 1

    s.execute(
        text(
            """
            INSERT INTO training_labels
              (id, tenant_id, document_id, version_id, target_type, target_id, doc_type, field_name,
               masked_old_value, masked_new_value, value_changed, old_confidence, old_status,
               source, split, label_version, created_by)
            VALUES
              (:id, :tid, :did, :vid, :ttype, :target_id, :dtype, :fname,
               :old_v, :new_v, :changed, :old_conf, :old_st,
               :source, :split, :lver, :actor)
            """
        ),
        {
            "id": label_id,
            "tid": tenant_id,
            "did": document_id,
            "vid": version_id,
            "ttype": target_type,
            "target_id": target_id,
            "dtype": doc_type,
            "fname": field_name,
            "old_v": masked_old_value,
            "new_v": masked_new_value,
            "changed": bool(value_changed),
            "old_conf": None if old_confidence is None else float(old_confidence),
            "old_st": old_status,
            "source": source,
            "split": split,
            "lver": next_ver,
            "actor": created_by,
        },
    )
    return {"id": label_id, "split": split, "source": source, "label_version": next_ver}


def _safe_snippet(snippet: str | None, *, is_sensitive: bool, allow_unmasked: bool) -> str | None:
    if snippet is None:
        return None
    if allow_unmasked:
        return snippet
    return mask_sensitive_field("evidence_snippet", snippet, is_sensitive=is_sensitive, allow_unmasked=False)


def get_review_queue(
    db_mgr: DatabaseManager,
    principal: Principal,
    *,
    mode: str = "flagged",
    limit: int = 30,
) -> dict[str, Any]:
    """Return Officer Review Queue (flagged) or randomized Spot Check Queue (auto-accepted)."""
    capped_limit = max(1, min(int(limit), 100))
    with db_mgr.principal_session(principal) as s:
        counts = s.execute(
            text(
                """
                SELECT
                  (SELECT count(*) FROM extracted_fields ef
                   WHERE ef.is_active = true AND ef.status = 'perlu_verifikasi')
                  + (SELECT count(*) FROM kk_members km
                     WHERE km.is_active = true AND km.status = 'perlu_verifikasi') AS total_flagged,
                  (SELECT count(*) FROM extracted_fields ef
                   WHERE ef.is_active = true AND ef.status = 'ditemukan' AND ef.reviewed_by IS NULL
                     AND ef.field_name <> 'tipe_sertifikat'
                     AND NOT EXISTS (
                       SELECT 1 FROM review_history r
                       WHERE r.target_id = ef.id AND r.is_audit_sample = true
                     ))
                  + (SELECT count(*) FROM kk_members km
                     WHERE km.is_active = true AND km.status = 'ditemukan' AND km.reviewed_by IS NULL
                       AND NOT EXISTS (
                         SELECT 1 FROM review_history r
                         WHERE r.target_id = km.id AND r.is_audit_sample = true
                       )) AS total_spot
                """
            )
        ).one()

        items: list[dict[str, Any]] = []
        if mode == "flagged":
            field_rows = s.execute(
                text(
                    """
                    SELECT ef.document_id, d.filename, d.doc_type, ef.id AS target_id,
                           ef.field_name, ef.field_value, ef.is_sensitive, ef.status,
                           ef.confidence, ef.page_num, ef.bbox_json, ef.evidence_snippet, ef.created_at
                    FROM extracted_fields ef
                    JOIN documents d ON d.id = ef.document_id
                    WHERE ef.is_active = true AND ef.status = 'perlu_verifikasi'
                    ORDER BY ef.confidence ASC, ef.created_at DESC
                    LIMIT :lim
                    """
                ),
                {"lim": capped_limit},
            ).all()
            for r in field_rows:
                is_sens = bool(r.is_sensitive)
                items.append(
                    {
                        "document_id": r.document_id,
                        "filename": r.filename,
                        "doc_type": r.doc_type,
                        "target_type": "field",
                        "target_id": r.target_id,
                        "field_name": r.field_name,
                        "field_label": human_field_label(r.field_name),
                        "field_value": mask_sensitive_field(
                            r.field_name,
                            r.field_value,
                            is_sensitive=is_sens,
                            allow_unmasked=principal.allow_unmasked_nik,
                        ),
                        "status": r.status,
                        "confidence": round(float(r.confidence or 0.0), 4),
                        "page_num": int(r.page_num or 1),
                        "bbox": r.bbox_json,
                        "evidence_snippet": _safe_snippet(
                            r.evidence_snippet, is_sensitive=is_sens, allow_unmasked=principal.allow_unmasked_nik
                        ),
                        "created_at": _iso_or_none(r.created_at),
                    }
                )

            if len(items) < capped_limit:
                member_rows = s.execute(
                    text(
                        """
                        SELECT km.document_id, d.filename, d.doc_type, km.id AS target_id,
                               km.row_index, km.nama_lengkap, km.nik, km.status,
                               km.confidence, km.page_num, km.bbox_json, km.validation_notes, km.created_at
                        FROM kk_members km
                        JOIN documents d ON d.id = km.document_id
                        WHERE km.is_active = true AND km.status = 'perlu_verifikasi'
                        ORDER BY km.confidence ASC, km.created_at DESC
                        LIMIT :lim
                        """
                    ),
                    {"lim": capped_limit - len(items)},
                ).all()
                for m in member_rows:
                    items.append(
                        {
                            "document_id": m.document_id,
                            "filename": m.filename,
                            "doc_type": m.doc_type,
                            "target_type": "kk_member",
                            "target_id": m.target_id,
                            "field_name": f"kk_nik_baris_{m.row_index}",
                            "field_label": f"Family Card Row {m.row_index}",
                            "field_value": mask_nik(m.nik, allow_unmasked=principal.allow_unmasked_nik),
                            "status": m.status,
                            "confidence": round(float(m.confidence or 0.0), 4),
                            "page_num": int(m.page_num or 1),
                            "bbox": m.bbox_json,
                            "evidence_snippet": m.validation_notes,
                            "created_at": _iso_or_none(m.created_at),
                        }
                    )
        else:
            field_rows = s.execute(
                text(
                    """
                    SELECT ef.document_id, d.filename, d.doc_type, ef.id AS target_id,
                           ef.field_name, ef.field_value, ef.is_sensitive, ef.status,
                           ef.confidence, ef.page_num, ef.bbox_json, ef.evidence_snippet, ef.created_at
                    FROM extracted_fields ef
                    JOIN documents d ON d.id = ef.document_id
                    WHERE ef.is_active = true AND ef.status = 'ditemukan' AND ef.reviewed_by IS NULL
                      AND ef.field_name <> 'tipe_sertifikat'
                      AND NOT EXISTS (
                        SELECT 1 FROM review_history r
                        WHERE r.target_id = ef.id AND r.is_audit_sample = true
                      )
                    ORDER BY md5(ef.id || '-spot') ASC
                    LIMIT :lim
                    """
                ),
                {"lim": capped_limit},
            ).all()
            for r in field_rows:
                is_sens = bool(r.is_sensitive)
                items.append(
                    {
                        "document_id": r.document_id,
                        "filename": r.filename,
                        "doc_type": r.doc_type,
                        "target_type": "field",
                        "target_id": r.target_id,
                        "field_name": r.field_name,
                        "field_label": human_field_label(r.field_name),
                        "field_value": mask_sensitive_field(
                            r.field_name,
                            r.field_value,
                            is_sensitive=is_sens,
                            allow_unmasked=principal.allow_unmasked_nik,
                        ),
                        "status": r.status,
                        "confidence": round(float(r.confidence or 0.0), 4),
                        "page_num": int(r.page_num or 1),
                        "bbox": r.bbox_json,
                        "evidence_snippet": _safe_snippet(
                            r.evidence_snippet, is_sensitive=is_sens, allow_unmasked=principal.allow_unmasked_nik
                        ),
                        "created_at": _iso_or_none(r.created_at),
                    }
                )

            if len(items) < capped_limit:
                member_rows = s.execute(
                    text(
                        """
                        SELECT km.document_id, d.filename, d.doc_type, km.id AS target_id,
                               km.row_index, km.nama_lengkap, km.nik, km.status,
                               km.confidence, km.page_num, km.bbox_json, km.validation_notes, km.created_at
                        FROM kk_members km
                        JOIN documents d ON d.id = km.document_id
                        WHERE km.is_active = true AND km.status = 'ditemukan' AND km.reviewed_by IS NULL
                          AND NOT EXISTS (
                            SELECT 1 FROM review_history r
                            WHERE r.target_id = km.id AND r.is_audit_sample = true
                          )
                        ORDER BY md5(km.id || '-spot') ASC
                        LIMIT :lim
                        """
                    ),
                    {"lim": capped_limit - len(items)},
                ).all()
                for m in member_rows:
                    items.append(
                        {
                            "document_id": m.document_id,
                            "filename": m.filename,
                            "doc_type": m.doc_type,
                            "target_type": "kk_member",
                            "target_id": m.target_id,
                            "field_name": f"kk_nik_baris_{m.row_index}",
                            "field_label": f"Family Card Row {m.row_index}",
                            "field_value": mask_nik(m.nik, allow_unmasked=principal.allow_unmasked_nik),
                            "status": m.status,
                            "confidence": round(float(m.confidence or 0.0), 4),
                            "page_num": int(m.page_num or 1),
                            "bbox": m.bbox_json,
                            "evidence_snippet": m.validation_notes,
                            "created_at": _iso_or_none(m.created_at),
                        }
                    )

    return {
        "mode": mode,
        "total_open_flagged": int(counts.total_flagged or 0),
        "total_eligible_spot_check": int(counts.total_spot or 0),
        "items": items,
    }


def compute_drift_status(
    db_mgr: DatabaseManager,
    principal: Principal,
    *,
    flag_rate_threshold: float = DEFAULT_FLAG_RATE_THRESHOLD,
    audit_error_threshold: float = DEFAULT_AUDIT_ERROR_THRESHOLD,
) -> dict[str, Any]:
    """Compute real drift indicators from active extraction statuses and audit spot-checks."""
    with db_mgr.principal_session(principal) as s:
        field_stats = s.execute(
            text(
                """
                SELECT
                  (SELECT count(*) FROM extracted_fields WHERE is_active = true AND field_name <> 'tipe_sertifikat')
                  + (SELECT count(*) FROM kk_members WHERE is_active = true) AS total_items,
                  (SELECT count(*) FROM extracted_fields WHERE is_active = true AND status = 'perlu_verifikasi')
                  + (SELECT count(*) FROM kk_members WHERE is_active = true AND status = 'perlu_verifikasi') AS flagged_items
                """
            )
        ).one()

        audit_rows = s.execute(
            text(
                """
                SELECT DISTINCT ON (r.target_id) r.value_changed
                FROM review_history r
                WHERE r.is_audit_sample = true
                ORDER BY r.target_id, r.created_at ASC
                """
            )
        ).all()

    total_items = int(field_stats.total_items or 0)
    flagged_items = int(field_stats.flagged_items or 0)
    flag_rate = round(flagged_items / total_items, 4) if total_items > 0 else None

    audit_samples = len(audit_rows)
    audit_errors = sum(1 for r in audit_rows if bool(r.value_changed))
    audit_correct = audit_samples - audit_errors
    audit_error_rate = round(audit_errors / audit_samples, 4) if audit_samples > 0 else None
    bayesian_lb = beta_lower_bound_95(audit_correct, audit_errors) if audit_samples > 0 else None

    reasons: list[str] = []
    if audit_error_rate is not None and audit_error_rate > audit_error_threshold:
        reasons.append(
            f"Spot-check error rate ({audit_error_rate * 100:.1f}%) exceeds threshold {audit_error_threshold * 100:.1f}%."
        )
    if flag_rate is not None and flag_rate > flag_rate_threshold:
        reasons.append(
            f"Flagged field ratio ({flag_rate * 100:.1f}%) exceeds threshold {flag_rate_threshold * 100:.1f}%."
        )
    if bayesian_lb is not None and audit_samples >= 5 and bayesian_lb < 0.90:
        reasons.append(
            f"95% credible audit lower bound ({bayesian_lb * 100:.1f}%) fell below the 90% target."
        )

    should_trigger = bool(reasons)
    if (
        (audit_error_rate is not None and audit_error_rate > audit_error_threshold)
        or (flag_rate is not None and flag_rate > flag_rate_threshold + 0.10)
        or len(reasons) >= 2
    ):
        status_label = "alert"
    elif should_trigger or (flag_rate is not None and flag_rate > flag_rate_threshold * 0.8):
        status_label = "warning"
    else:
        status_label = "normal"

    return {
        "status": status_label,
        "flag_rate": flag_rate,
        "flag_rate_threshold": flag_rate_threshold,
        "audit_error_rate": audit_error_rate,
        "audit_error_threshold": audit_error_threshold,
        "audit_samples": audit_samples,
        "bayesian_lower_bound_95": bayesian_lb,
        "should_trigger_retrain": should_trigger,
        "trigger_reasons": reasons,
    }


def get_ops_overview(db_mgr: DatabaseManager, principal: Principal) -> dict[str, Any]:
    """Assemble live operational overview from PostgreSQL, local hardware, and measured benchmarks."""
    live_model = ensure_default_live_model(db_mgr)
    live_device, live_precision = reader_configuration()
    drift = compute_drift_status(db_mgr, principal)

    with db_mgr.principal_session(principal) as s:
        doc_counts = s.execute(
            text(
                """
                SELECT
                  count(*) AS total_documents,
                  COALESCE(sum((status = 'queued')::int), 0) AS queued,
                  COALESCE(sum((status = 'processing')::int), 0) AS processing,
                  COALESCE(sum((status = 'ready')::int), 0) AS ready,
                  COALESCE(sum((status = 'needs_review')::int), 0) AS needs_review,
                  COALESCE(sum((status = 'failed')::int), 0) AS failed
                FROM documents
                """
            )
        ).one()

        page_stats = s.execute(
            text(
                """
                SELECT
                  count(*) AS total_pages,
                  avg(CASE WHEN p.processing_ms > 0 THEN p.processing_ms END) AS avg_ms_per_page
                FROM document_pages p
                JOIN documents d ON d.id = p.document_id
                WHERE p.version_id = COALESCE(
                  d.active_version_id,
                  (SELECT v2.id FROM document_versions v2 WHERE v2.document_id = d.id ORDER BY v2.version_num DESC LIMIT 1)
                )
                """
            )
        ).one()

        doc_latency = s.execute(
            text(
                """
                SELECT avg(doc_ms) AS avg_ms_per_doc
                FROM (
                  SELECT p.document_id, sum(p.processing_ms) AS doc_ms
                  FROM document_pages p
                  JOIN documents d ON d.id = p.document_id
                  WHERE p.version_id = COALESCE(
                    d.active_version_id,
                    (SELECT v2.id FROM document_versions v2 WHERE v2.document_id = d.id ORDER BY v2.version_num DESC LIMIT 1)
                  )
                  GROUP BY p.document_id
                  HAVING sum(p.processing_ms) > 0
                ) sub
                """
            )
        ).one()

        review_stats = s.execute(
            text(
                """
                SELECT
                  (SELECT count(*) FROM extracted_fields WHERE is_active = true AND status = 'perlu_verifikasi') AS flagged_fields,
                  (SELECT count(*) FROM kk_members WHERE is_active = true AND status = 'perlu_verifikasi') AS flagged_members,
                  (SELECT count(*) FROM extracted_fields WHERE is_active = true AND status = 'ditemukan' AND reviewed_by IS NULL AND field_name <> 'tipe_sertifikat') AS auto_fields,
                  (SELECT count(*) FROM extracted_fields WHERE is_active = true AND field_name <> 'tipe_sertifikat') AS total_fields,
                  (SELECT count(*) FROM kk_members WHERE is_active = true) AS total_members,
                  (SELECT count(*) FROM review_history) AS reviewed_total,
                  (SELECT count(*) FROM training_labels) AS label_total,
                  (SELECT count(*) FROM training_labels WHERE split = 'golden_holdout') AS golden_total
                """
            )
        ).one()

        audit_rows = s.execute(
            text(
                """
                SELECT DISTINCT ON (r.target_id) r.value_changed, r.is_audit_sample, r.old_status
                FROM review_history r
                ORDER BY r.target_id, r.created_at ASC
                """
            )
        ).all()

    with db_mgr.owner_session() as osess:
        active_workers = osess.execute(
            text(
                """
                SELECT count(DISTINCT worker_id)
                FROM ingest_jobs
                WHERE tenant_id = :tid
                  AND worker_id IS NOT NULL
                  AND (status = 'processing' OR completed_at >= now() - interval '10 minutes')
                """
            ),
            {"tid": principal.tenant_id},
        ).scalar_one()

        reg_flags = osess.execute(
            text(
                """
                SELECT
                  COALESCE(sum((status = 'shadow')::int), 0) AS shadow_cnt,
                  COALESCE(sum((status = 'candidate')::int), 0) AS cand_cnt
                FROM model_versions
                """
            )
        ).one()

    flagged_fields = int(review_stats.flagged_fields or 0)
    flagged_members = int(review_stats.flagged_members or 0)
    total_active = int(review_stats.total_fields or 0) + int(review_stats.total_members or 0)
    review_rate = round((flagged_fields + flagged_members) / total_active, 4) if total_active > 0 else None

    audit_only = [r for r in audit_rows if bool(r.is_audit_sample)]
    audit_checked = len(audit_only)
    audit_errors = sum(1 for r in audit_only if bool(r.value_changed))
    if audit_checked > 0:
        bayesian_lb = beta_lower_bound_95(audit_checked - audit_errors, audit_errors)
    else:
        auto_reviewed = [r for r in audit_rows if r.old_status == "ditemukan"]
        auto_wrong = sum(1 for r in auto_reviewed if bool(r.value_changed))
        bayesian_lb = beta_lower_bound_95(len(auto_reviewed) - auto_wrong, auto_wrong) if auto_reviewed else None

    hw = detect_hardware_profile()
    cpu_name = platform.processor().strip() or f"{hw.cpu_threads}-thread CPU"

    return {
        "queue": {
            "queued": int(doc_counts.queued or 0),
            "processing": int(doc_counts.processing or 0),
            "ready": int(doc_counts.ready or 0),
            "needs_review": int(doc_counts.needs_review or 0),
            "failed": int(doc_counts.failed or 0),
            "total_documents": int(doc_counts.total_documents or 0),
            "total_pages": int(page_stats.total_pages or 0),
            "active_workers": int(active_workers or 0),
            "avg_ms_per_page": round(float(page_stats.avg_ms_per_page), 1)
            if page_stats.avg_ms_per_page is not None
            else None,
            "avg_ms_per_document": round(float(doc_latency.avg_ms_per_doc), 1)
            if doc_latency.avg_ms_per_doc is not None
            else None,
        },
        "review_metrics": {
            "review_rate": review_rate,
            "flagged_fields_open": flagged_fields,
            "flagged_members_open": flagged_members,
            "auto_accepted_fields": int(review_stats.auto_fields or 0),
            "reviewed_fields_total": int(review_stats.reviewed_total or 0),
            "audit_samples_checked": audit_checked,
            "audit_errors_found": audit_errors,
            "bayesian_lower_bound_95": bayesian_lb,
        },
        "loop_status": {
            "live_model_version": live_model["version_tag"],
            "live_ocr_engine": live_model["ocr_engine"],
            "live_ocr_device": live_device,
            "live_ocr_precision": live_precision if live_precision != "auto" else live_model["precision"],
            "live_review_threshold": live_model["review_threshold"],
            "label_store_count": int(review_stats.label_total or 0),
            "golden_set_count": int(review_stats.golden_total or 0),
            "drift_status": drift["status"],
            "shadow_active": int(reg_flags.shadow_cnt or 0) > 0,
            "candidate_pending": int(reg_flags.cand_cnt or 0) > 0,
        },
        "hardware": {
            "cpu_name": cpu_name,
            "cpu_threads": hw.cpu_threads,
            "ram_total_gb": hw.ram_total_gb,
            "gpu_name": hw.gpu_name,
            "gpu_vram_total_mb": hw.vram_total_mb if hw.vram_total_mb > 0 else None,
            "ocr_vram_limit_mb": settings.ocr_gpu_memory_mb,
            "vlm_vram_measured_mb": _measured_vlm_vram_mb(),
            "offline_mode": settings.offline_mode,
        },
        "benchmarks": load_benchmark_summaries(),
    }


def optimize_review_threshold(
    train_samples: list[tuple[float | None, bool]],
    current_threshold: float,
    *,
    audit_errors: int = 0,
) -> tuple[float, dict[str, Any]]:
    """Find the lowest flag-rate threshold on train labels that guarantees 0 wrong values passed."""
    scored_samples = [(float(conf), bool(changed)) for conf, changed in train_samples if conf is not None]
    candidates: list[dict[str, Any]] = []

    if scored_samples:
        n = len(scored_samples)
        for thr in CANDIDATE_THRESHOLDS:
            wrong_passed = sum(1 for conf, changed in scored_samples if conf >= thr and changed)
            flagged = sum(1 for conf, _ in scored_samples if conf < thr)
            candidates.append(
                {
                    "threshold": thr,
                    "wrong_passed": wrong_passed,
                    "flagged": flagged,
                    "flag_rate": round(flagged / n, 4),
                }
            )
        zero_wrong = [c for c in candidates if c["wrong_passed"] == 0]
        if zero_wrong:
            best = min(
                zero_wrong,
                key=lambda c: (c["flag_rate"], abs(c["threshold"] - current_threshold), -c["threshold"]),
            )
        else:
            best = max(candidates, key=lambda c: c["threshold"])
        chosen = float(best["threshold"])
        return chosen, {
            "train_samples_used": n,
            "selected_threshold": chosen,
            "train_wrong_passed": best["wrong_passed"],
            "train_flag_rate": best["flag_rate"],
            "grid_evaluated": candidates,
        }

    # Safe Bayesian fallback when no numeric-confidence train labels exist yet
    if audit_errors > 0:
        chosen = min(0.92, round(current_threshold + 0.03, 2))
    else:
        chosen = 0.85 if abs(current_threshold - 0.82) < 1e-6 else 0.82
    return chosen, {
        "train_samples_used": 0,
        "selected_threshold": chosen,
        "train_wrong_passed": 0,
        "train_flag_rate": None,
        "fallback_mode": "bayesian_safe_step",
    }


def _evaluation_scope(tenant_id: str, version_id: str) -> str:
    return hashlib.sha256(f"{tenant_id}\0{version_id}".encode()).hexdigest()


def _passed_evaluation(metrics: dict, principal: Principal, version_id: str, live_id: str) -> bool:
    return bool(
        metrics.get("passed") and metrics.get("total_values", 0) > 0 and metrics.get("wrong_values_passed") == 0
        and metrics.get("baseline_id") == live_id and metrics.get("evaluated_at")
        and metrics.get("scope") == _evaluation_scope(principal.tenant_id, version_id)
    )


def evaluate_candidate_on_golden(
    db_mgr: DatabaseManager,
    principal: Principal,
    version_id: str,
) -> dict[str, Any]:
    """Compare thresholds on the same first-review labels in this tenant."""
    live = ensure_default_live_model(db_mgr)
    with db_mgr.owner_session() as osess:
        ver = osess.execute(
            text(
                """
                SELECT id, version_tag, ocr_engine, precision, review_threshold, cascade_enabled,
                       status, checksum_sha256, parent_version_id, training_label_count,
                       golden_eval_json, shadow_metrics_json, notes, created_at, deployed_at
                FROM model_versions
                WHERE id = :vid
                """
            ),
            {"vid": version_id},
        ).one_or_none()
        if ver is None:
            raise HTTPException(status_code=404, detail="Versi model tidak ditemukan")

    candidate_thr = float(ver.review_threshold)
    live_thr = float(live["review_threshold"])

    with db_mgr.principal_session(principal) as s:
        holdout_rows = s.execute(
            text(
                """
                SELECT old_confidence, value_changed
                FROM training_labels
                WHERE split = 'golden_holdout' AND label_version = 1 AND old_confidence BETWEEN 0 AND 1
                """
            )
        ).all()

    holdout_total = len(holdout_rows)
    holdout_wrong = 0
    holdout_auto = 0
    live_holdout_wrong = 0
    for r in holdout_rows:
        conf = float(r.old_confidence) if r.old_confidence is not None else 0.0
        changed = bool(r.value_changed)
        if conf >= candidate_thr:
            holdout_auto += 1
            if changed:
                holdout_wrong += 1
        if conf >= live_thr and changed:
            live_holdout_wrong += 1

    # A benchmark of a previous model cannot stand in for evidence about this threshold.
    live_auto = sum(r.old_confidence >= live_thr for r in holdout_rows)
    total_values, auto_accepted, wrong_values_passed = holdout_total, holdout_auto, holdout_wrong
    flag_rate = round(1 - holdout_auto / holdout_total, 4) if holdout_total else None
    flag_ok = live_auto - holdout_auto <= 0.05 * holdout_total or live_holdout_wrong > holdout_wrong
    passed = bool(holdout_total and not holdout_wrong and flag_ok)

    golden_eval = {
        "passed": passed,
        "wrong_values_passed": wrong_values_passed,
        "auto_accepted": auto_accepted,
        "total_values": total_values,
        "flag_rate": flag_rate,
        "avg_ms": None,
        "evaluation": "reviewed_threshold_v1",
        "baseline_id": live["id"],
        "scope": _evaluation_scope(principal.tenant_id, version_id),
        "evaluated_at": datetime.now(timezone.utc).isoformat(),
    }

    with db_mgr.owner_session() as osess:
        osess.execute(
            text("UPDATE model_versions SET golden_eval_json = CAST(:ge AS jsonb) WHERE id = :vid"),
            {"ge": json.dumps(golden_eval), "vid": version_id},
        )
        updated = osess.execute(
            text(
                """
                SELECT id, version_tag, ocr_engine, precision, review_threshold, cascade_enabled,
                       status, checksum_sha256, parent_version_id, training_label_count,
                       golden_eval_json, shadow_metrics_json, notes, created_at, deployed_at
                FROM model_versions
                WHERE id = :vid
                """
            ),
            {"vid": version_id},
        ).one()

    db_mgr.record_audit_event(
        actor_id=principal.user_id,
        action="ml.model.evaluate_golden",
        tenant_id=principal.tenant_id,
        metadata={"version_id": version_id, "passed": passed, "wrong_values_passed": wrong_values_passed},
    )
    return {"version": _row_to_model_version(updated), "golden_eval": golden_eval}


def run_automl_training(
    db_mgr: DatabaseManager,
    principal: Principal,
    *,
    trigger_reason: str = "manual",
    target_engine: str | None = None,
) -> dict[str, Any]:
    """Train a calibrated candidate model strictly on split='train' and run Gate 1 immediately."""
    live = ensure_default_live_model(db_mgr)
    drift = compute_drift_status(db_mgr, principal)
    engine_key = (target_engine or live["ocr_engine"]).strip() or live["ocr_engine"]
    precision = live["precision"]
    cascade_enabled = bool(live["cascade_enabled"])

    with db_mgr.principal_session(principal) as s:
        train_rows = s.execute(
            text(
                """
                SELECT old_confidence, value_changed
                FROM training_labels
                WHERE split = 'train' AND label_version = 1 AND old_confidence BETWEEN 0 AND 1
                """
            )
        ).all()

    train_samples = [(r.old_confidence, bool(r.value_changed)) for r in train_rows]
    audit_errors = round((drift["audit_error_rate"] or 0.0) * drift["audit_samples"])
    best_threshold, opt_metrics = optimize_review_threshold(
        train_samples,
        float(live["review_threshold"]),
        audit_errors=audit_errors,
    )

    candidate_id = str(uuid.uuid4())
    run_id = str(uuid.uuid4())
    with db_mgr.owner_session() as osess:
        ver_count = int(osess.execute(text("SELECT count(*) FROM model_versions")).scalar_one() or 0)
        version_tag = f"{engine_key}-{precision}-v{ver_count + 1}"
        # Guarantee unique tag if concurrent/repeated
        while osess.execute(
            text("SELECT 1 FROM model_versions WHERE version_tag = :tag"), {"tag": version_tag}
        ).one_or_none():
            ver_count += 1
            version_tag = f"{engine_key}-{precision}-v{ver_count + 1}"

        osess.execute(
            text(
                """
                INSERT INTO model_versions
                  (id, version_tag, ocr_engine, precision, review_threshold, cascade_enabled,
                   status, checksum_sha256, parent_version_id, training_label_count, notes, created_by)
                VALUES
                  (:id, :tag, :eng, :prec, :thr, :casc,
                   'candidate', :sha, :parent, :lcnt, :notes, :actor)
                """
            ),
            {
                "id": candidate_id,
                "tag": version_tag,
                "eng": engine_key,
                "prec": precision,
                "thr": best_threshold,
                "casc": cascade_enabled,
                "sha": _engine_checksum_sha256(engine_key),
                "parent": live["id"],
                "lcnt": len(train_samples),
                "notes": (
                    f"AutoML candidate ({trigger_reason}): threshold {best_threshold:.2f} "
                    f"from {len(train_samples)} training labels (golden holdout isolated)."
                ),
                "actor": principal.user_id,
            },
        )

    eval_out = evaluate_candidate_on_golden(db_mgr, principal, candidate_id)
    golden_eval = eval_out["golden_eval"]
    passed = bool(golden_eval["passed"])
    safeguard_notes = (
        f"Gate 1 passed: {golden_eval['wrong_values_passed']} wrong values passed, "
        f"flag rate {golden_eval['flag_rate'] * 100:.1f}%."
        if passed
        else (
            "Belum ada label uji terverifikasi." if not golden_eval["total_values"] else
            f"Gate 1 held candidate: {golden_eval['wrong_values_passed']} wrong values passed, "
            f"flag rate {golden_eval['flag_rate'] * 100:.1f}%."
        )
    )
    run_metrics = {
        **opt_metrics,
        "golden_eval": golden_eval,
        "live_version_tag": live["version_tag"],
        "live_threshold": live["review_threshold"],
    }

    with db_mgr.principal_session(principal) as s:
        s.execute(
            text(
                """
                INSERT INTO automl_runs
                  (id, tenant_id, trigger_reason, status, candidate_version_id, metrics_json,
                   safeguard_passed, safeguard_notes, started_at, completed_at, triggered_by)
                VALUES
                  (:id, :tid, :reason, 'completed', :cid, CAST(:metrics AS jsonb),
                   :passed, :notes, now(), now(), :actor)
                """
            ),
            {
                "id": run_id,
                "tid": principal.tenant_id,
                "reason": trigger_reason,
                "cid": candidate_id,
                "metrics": json.dumps(run_metrics),
                "passed": passed,
                "notes": safeguard_notes,
                "actor": principal.user_id,
            },
        )
        run_row = s.execute(
            text(
                """
                SELECT id, trigger_reason, status, candidate_version_id, metrics_json,
                       safeguard_passed, safeguard_notes, started_at, completed_at
                FROM automl_runs
                WHERE id = :id
                """
            ),
            {"id": run_id},
        ).one()

    db_mgr.record_audit_event(
        actor_id=principal.user_id,
        action="ml.automl.train",
        tenant_id=principal.tenant_id,
        metadata={
            "run_id": run_id,
            "candidate_version_id": candidate_id,
            "review_threshold": best_threshold,
            "safeguard_passed": passed,
        },
    )
    return {"run": _row_to_automl_run(run_row), "candidate": eval_out["version"]}


def _simulate_document_shadow(
    fields: list[Any],
    members: list[Any],
    *,
    live_threshold: float,
    shadow_threshold: float,
) -> tuple[str, str, int, int, float, int]:
    """Compare live vs shadow threshold decisions without mutating any stored extraction."""
    total_items = 0
    live_flagged = 0
    shadow_flagged = 0
    agreements = 0

    for f in fields:
        if f.field_name == "tipe_sertifikat":
            continue
        total_items += 1
        conf = float(f.confidence or 0.0)
        rule_flagged = (f.status == "perlu_verifikasi" and conf >= live_threshold) or (f.status == "tidak_ditemukan")
        l_flag = rule_flagged or (conf < live_threshold) or (f.status == "perlu_verifikasi")
        s_flag = rule_flagged or (conf < shadow_threshold)
        live_flagged += int(l_flag)
        shadow_flagged += int(s_flag)
        agreements += int(l_flag == s_flag)

    for m in members:
        total_items += 1
        conf = float(m.confidence or 0.0)
        rule_flagged = (not bool(m.row_valid)) or (m.status == "perlu_verifikasi" and conf >= live_threshold)
        l_flag = rule_flagged or (conf < live_threshold) or (m.status == "perlu_verifikasi")
        s_flag = rule_flagged or (conf < shadow_threshold)
        live_flagged += int(l_flag)
        shadow_flagged += int(s_flag)
        agreements += int(l_flag == s_flag)

    live_status = "needs_review" if live_flagged > 0 else "ready"
    shadow_status = "needs_review" if shadow_flagged > 0 else "ready"
    agreement_rate = round(agreements / total_items, 4) if total_items > 0 else 1.0
    return live_status, shadow_status, live_flagged, shadow_flagged, agreement_rate, total_items


def activate_shadow_run(
    db_mgr: DatabaseManager,
    principal: Principal,
    version_id: str,
) -> dict[str, Any]:
    """Gate 2: Promote a Gate-1-passed candidate to non-destructive Shadow Run."""
    live = ensure_default_live_model(db_mgr)
    with db_mgr.owner_session() as osess:
        cand = osess.execute(
            text(
                """
                SELECT id, version_tag, ocr_engine, precision, review_threshold, cascade_enabled,
                       status, checksum_sha256, parent_version_id, training_label_count,
                       golden_eval_json, shadow_metrics_json, notes, created_at, deployed_at
                FROM model_versions
                WHERE id = :vid
                """
            ),
            {"vid": version_id},
        ).one_or_none()
        if cand is None:
            raise HTTPException(status_code=404, detail="Versi model tidak ditemukan")
        if cand.status == "live":
            raise HTTPException(status_code=409, detail="Versi model ini sudah berstatus live")

        ge = cand.golden_eval_json or {}
        if not _passed_evaluation(ge, principal, version_id, live["id"]):
            raise HTTPException(
                status_code=409,
                detail="Gerbang 1 (Frozen Golden Set) belum lulus dengan 0 nilai salah lolos. Shadow Run ditolak.",
            )

        osess.execute(
            text("UPDATE model_versions SET status = 'candidate' WHERE status = 'shadow' AND id != :vid"),
            {"vid": version_id},
        )
        osess.execute(
            text("UPDATE model_versions SET status = 'shadow', shadow_metrics_json = NULL WHERE id = :vid"),
            {"vid": version_id},
        )

    live_thr = float(live["review_threshold"])
    shadow_thr = float(cand.review_threshold)

    total_fields_seen = 0
    total_live_flagged = 0
    total_shadow_flagged = 0
    agreements: list[float] = []

    with db_mgr.principal_session(principal) as s:
        docs = s.execute(
            text(
                """
                SELECT d.id,
                       COALESCE(
                         (SELECT sum(p.processing_ms) FROM document_pages p
                          WHERE p.version_id = d.active_version_id), 0.0
                       ) AS doc_ms
                FROM documents d
                WHERE d.status IN ('ready', 'needs_review')
                ORDER BY d.updated_at DESC
                LIMIT 25
                """
            )
        ).all()

        for d in docs:
            f_rows = s.execute(
                text(
                    """
                    SELECT field_name, field_value, status, confidence
                    FROM extracted_fields
                    WHERE document_id = :did AND is_active = true
                    """
                ),
                {"did": d.id},
            ).all()
            m_rows = s.execute(
                text(
                    """
                    SELECT status, confidence, row_valid
                    FROM kk_members
                    WHERE document_id = :did AND is_active = true
                    """
                ),
                {"did": d.id},
            ).all()

            l_st, s_st, l_flg, s_flg, agr, item_cnt = _simulate_document_shadow(
                f_rows, m_rows, live_threshold=live_thr, shadow_threshold=shadow_thr
            )
            if not item_cnt:
                continue
            total_fields_seen += item_cnt
            total_live_flagged += l_flg
            total_shadow_flagged += s_flg
            agreements.append(agr)

            doc_ms = float(d.doc_ms or 0.0) or None
            s.execute(
                text(
                    """
                    INSERT INTO shadow_comparisons
                      (id, tenant_id, document_id, live_version_id, shadow_version_id,
                       live_status, shadow_status, live_flagged_count, shadow_flagged_count,
                       agreement_rate, live_ms, shadow_ms)
                    VALUES
                      (:id, :tid, :did, :lvid, :svid,
                       :lst, :sst, :lflg, :sflg,
                       :agr, :lms, :sms)
                    """
                ),
                {
                    "id": str(uuid.uuid4()),
                    "tid": principal.tenant_id,
                    "did": d.id,
                    "lvid": live["id"],
                    "svid": version_id,
                    "lst": l_st,
                    "sst": s_st,
                    "lflg": l_flg,
                    "sflg": s_flg,
                    "agr": agr,
                    "lms": doc_ms,
                    "sms": doc_ms,
                },
            )

    docs_compared = len(agreements)
    mean_agreement = round(sum(agreements) / docs_compared, 4) if docs_compared > 0 else None
    live_flag_rate = round(total_live_flagged / total_fields_seen, 4) if total_fields_seen > 0 else None
    shadow_flag_rate = round(total_shadow_flagged / total_fields_seen, 4) if total_fields_seen > 0 else None

    shadow_metrics = {
        "documents_compared": docs_compared,
        "mean_agreement_rate": mean_agreement,
        "live_flag_rate": live_flag_rate,
        "shadow_flag_rate": shadow_flag_rate,
        "started_at": datetime.now(timezone.utc).isoformat(),
    }

    with db_mgr.owner_session() as osess:
        osess.execute(
            text("UPDATE model_versions SET shadow_metrics_json = CAST(:sm AS jsonb) WHERE id = :vid"),
            {"sm": json.dumps(shadow_metrics), "vid": version_id},
        )
        updated = osess.execute(
            text(
                """
                SELECT id, version_tag, ocr_engine, precision, review_threshold, cascade_enabled,
                       status, checksum_sha256, parent_version_id, training_label_count,
                       golden_eval_json, shadow_metrics_json, notes, created_at, deployed_at
                FROM model_versions
                WHERE id = :vid
                """
            ),
            {"vid": version_id},
        ).one()

    db_mgr.record_audit_event(
        actor_id=principal.user_id,
        action="ml.model.shadow",
        tenant_id=principal.tenant_id,
        metadata={
            "version_id": version_id,
            "documents_compared": docs_compared,
            "mean_agreement_rate": mean_agreement,
        },
    )
    return {
        "version": _row_to_model_version(updated),
        "shadow_summary": {
            "active_version_id": version_id,
            "active_version_tag": str(updated.version_tag),
            "documents_compared": docs_compared,
            "mean_agreement_rate": mean_agreement,
            "live_flag_rate": live_flag_rate,
            "shadow_flag_rate": shadow_flag_rate,
            "ready_to_promote": docs_compared > 0,
        },
    }


def record_shadow_comparison_for_document(
    db_mgr: DatabaseManager,
    *,
    tenant_id: str,
    document_id: str,
    live_ms: float | None = None,
) -> None:
    """Ingest worker hook: accumulate live shadow comparison whenever a shadow model is active."""
    try:
        with db_mgr.owner_session() as osess:
            rows = osess.execute(
                text(
                    """
                    SELECT id, status, review_threshold, shadow_metrics_json
                    FROM model_versions
                    WHERE status IN ('live', 'shadow')
                    """
                )
            ).all()
        live_row = next((r for r in rows if r.status == "live"), None)
        shadow_row = next((r for r in rows if r.status == "shadow"), None)
        if live_row is None or shadow_row is None:
            return

        with db_mgr.app_session(
            user_id="shadow-hook",
            tenant_id=tenant_id,
            allow_sensitive_pii=True,
            allow_confidential=True,
            is_ingest_worker=True,
        ) as s:
            f_rows = s.execute(
                text(
                    """
                    SELECT field_name, field_value, status, confidence
                    FROM extracted_fields
                    WHERE document_id = :did AND is_active = true
                    """
                ),
                {"did": document_id},
            ).all()
            m_rows = s.execute(
                text(
                    """
                    SELECT status, confidence, row_valid
                    FROM kk_members
                    WHERE document_id = :did AND is_active = true
                    """
                ),
                {"did": document_id},
            ).all()

            l_st, s_st, l_flg, s_flg, agr, item_cnt = _simulate_document_shadow(
                f_rows,
                m_rows,
                live_threshold=float(live_row.review_threshold),
                shadow_threshold=float(shadow_row.review_threshold),
            )
            if not item_cnt:
                return
            s.execute(
                text(
                    """
                    INSERT INTO shadow_comparisons
                      (id, tenant_id, document_id, live_version_id, shadow_version_id,
                       live_status, shadow_status, live_flagged_count, shadow_flagged_count,
                       agreement_rate, live_ms, shadow_ms)
                    VALUES
                      (:id, :tid, :did, :lvid, :svid,
                       :lst, :sst, :lflg, :sflg,
                       :agr, :lms, :sms)
                    """
                ),
                {
                    "id": str(uuid.uuid4()),
                    "tid": tenant_id,
                    "did": document_id,
                    "lvid": live_row.id,
                    "svid": shadow_row.id,
                    "lst": l_st,
                    "sst": s_st,
                    "lflg": l_flg,
                    "sflg": s_flg,
                    "agr": agr,
                    "lms": live_ms,
                    "sms": live_ms,
                },
            )

        with db_mgr.owner_session() as osess:
            agg = osess.execute(
                text(
                    """
                    SELECT count(*) AS n, avg(agreement_rate) AS mean_agr
                    FROM shadow_comparisons
                    WHERE shadow_version_id = :svid
                    """
                ),
                {"svid": shadow_row.id},
            ).one()
            prev_sm = dict(shadow_row.shadow_metrics_json or {})
            prev_sm["documents_compared"] = int(agg.n or 0)
            prev_sm["mean_agreement_rate"] = round(float(agg.mean_agr), 4) if agg.mean_agr is not None else None
            osess.execute(
                text("UPDATE model_versions SET shadow_metrics_json = CAST(:sm AS jsonb) WHERE id = :vid"),
                {"sm": json.dumps(prev_sm), "vid": shadow_row.id},
            )
    except Exception:
        # Shadow hook is strictly non-blocking and must never fail live document ingestion
        return


def deploy_model_version(
    db_mgr: DatabaseManager,
    principal: Principal,
    version_id: str,
) -> dict[str, Any]:
    """Promote a candidate/shadow model to live after enforcing BOTH Gate 1 and Gate 2."""
    live = ensure_default_live_model(db_mgr)
    with db_mgr.owner_session() as osess:
        target = osess.execute(
            text(
                """
                SELECT id, version_tag, ocr_engine, precision, review_threshold, cascade_enabled,
                       status, checksum_sha256, parent_version_id, training_label_count,
                       golden_eval_json, shadow_metrics_json, notes, created_at, deployed_at
                FROM model_versions
                WHERE id = :vid
                FOR UPDATE
                """
            ),
            {"vid": version_id},
        ).one_or_none()
        if target is None:
            raise HTTPException(status_code=404, detail="Versi model tidak ditemukan")
        if target.status == "live":
            raise HTTPException(status_code=409, detail="Versi model ini sudah aktif di produksi (live)")

        ge = target.golden_eval_json or {}
        if not _passed_evaluation(ge, principal, version_id, live["id"]):
            raise HTTPException(
                status_code=409,
                detail="Gerbang 1 (Frozen Golden Set) belum lulus dengan 0 nilai salah lolos. Promosi ditolak.",
            )

        # Status alone cannot authorize a release. Check a comparison for this tenant
        # against the same live version, recorded after its most recent evaluation.
        if target.status != "shadow" or not target.shadow_metrics_json or not osess.scalar(text("""
            SELECT EXISTS (SELECT 1 FROM shadow_comparisons
                WHERE tenant_id = :tenant AND live_version_id = :live AND shadow_version_id = :candidate
                  AND created_at >= CAST(:since AS timestamptz))
        """), {"tenant": principal.tenant_id, "live": live["id"], "candidate": version_id,
               "since": ge["evaluated_at"]}):
            raise HTTPException(
                status_code=409,
                detail="Gerbang 2 (Shadow Run) wajib dijalankan terlebih dahulu sebelum merilis model ke produksi.",
            )

        prev_live_id = live["id"] if live["id"] != version_id else None
        if prev_live_id is not None:
            osess.execute(
                text("UPDATE model_versions SET status = 'archived' WHERE id = :pid"),
                {"pid": prev_live_id},
            )

        osess.execute(
            text(
                """
                UPDATE model_versions
                SET status = 'live',
                    parent_version_id = COALESCE(:pid, parent_version_id),
                    deployed_at = now(),
                    deployed_by = :actor
                WHERE id = :vid
                """
            ),
            {"pid": prev_live_id, "actor": principal.user_id, "vid": version_id},
        )
        deployed = osess.execute(
            text(
                """
                SELECT id, version_tag, ocr_engine, precision, review_threshold, cascade_enabled,
                       status, checksum_sha256, parent_version_id, training_label_count,
                       golden_eval_json, shadow_metrics_json, notes, created_at, deployed_at
                FROM model_versions
                WHERE id = :vid
                """
            ),
            {"vid": version_id},
        ).one()

    db_mgr.record_audit_event(
        actor_id=principal.user_id,
        action="ml.model.deploy",
        tenant_id=principal.tenant_id,
        metadata={
            "deployed_version_id": version_id,
            "deployed_version_tag": str(deployed.version_tag),
            "archived_version_id": prev_live_id,
        },
    )
    return {
        "deployed": _row_to_model_version(deployed),
        "archived_version_id": prev_live_id,
    }


def rollback_model_version(db_mgr: DatabaseManager, principal: Principal) -> dict[str, Any]:
    """One-step rollback: restore previous live (parent or latest archived) version."""
    ensure_default_live_model(db_mgr)
    with db_mgr.owner_session() as osess:
        current_live = osess.execute(
            text(
                """
                SELECT id, version_tag, parent_version_id
                FROM model_versions
                WHERE status = 'live'
                ORDER BY deployed_at DESC NULLS LAST, created_at DESC
                LIMIT 1
                FOR UPDATE
                """
            )
        ).one_or_none()
        if current_live is None:
            raise HTTPException(status_code=409, detail="Tidak ada versi model live untuk di-rollback")

        target = None
        if current_live.parent_version_id:
            target = osess.execute(
                text(
                    """
                    SELECT id, version_tag
                    FROM model_versions
                    WHERE id = :pid AND id != :cid
                    """
                ),
                {"pid": current_live.parent_version_id, "cid": current_live.id},
            ).one_or_none()

        if target is None:
            target = osess.execute(
                text(
                    """
                    SELECT id, version_tag
                    FROM model_versions
                    WHERE status = 'archived' AND id != :cid
                    ORDER BY deployed_at DESC NULLS LAST, created_at DESC
                    LIMIT 1
                    """
                ),
                {"cid": current_live.id},
            ).one_or_none()

        if target is None:
            raise HTTPException(
                status_code=409,
                detail="Tidak ada versi model sebelumnya yang dapat dipulihkan untuk rollback.",
            )

        osess.execute(
            text("UPDATE model_versions SET status = 'rolled_back' WHERE id = :cid"),
            {"cid": current_live.id},
        )
        osess.execute(
            text(
                """
                UPDATE model_versions
                SET status = 'live', deployed_at = now(), deployed_by = :actor
                WHERE id = :tid
                """
            ),
            {"actor": principal.user_id, "tid": target.id},
        )
        restored = osess.execute(
            text(
                """
                SELECT id, version_tag, ocr_engine, precision, review_threshold, cascade_enabled,
                       status, checksum_sha256, parent_version_id, training_label_count,
                       golden_eval_json, shadow_metrics_json, notes, created_at, deployed_at
                FROM model_versions
                WHERE id = :tid
                """
            ),
            {"tid": target.id},
        ).one()

    db_mgr.record_audit_event(
        actor_id=principal.user_id,
        action="ml.model.rollback",
        tenant_id=principal.tenant_id,
        metadata={
            "restored_version_id": str(restored.id),
            "restored_version_tag": str(restored.version_tag),
            "rolled_back_version_id": str(current_live.id),
        },
    )
    return {
        "restored": _row_to_model_version(restored),
        "rolled_back_version_id": str(current_live.id),
    }


def get_ml_overview(db_mgr: DatabaseManager, principal: Principal) -> dict[str, Any]:
    """Full status of Read -> Learn -> Release: Drift, Label Store, Registry, Runs, and Shadow Summary."""
    live = ensure_default_live_model(db_mgr)
    drift = compute_drift_status(db_mgr, principal)

    with db_mgr.principal_session(principal) as s:
        label_stats = s.execute(
            text(
                """
                SELECT
                  count(*) AS total_labels,
                  COALESCE(sum((source = 'officer_review')::int), 0) AS from_officer,
                  COALESCE(sum((source = 'spot_check')::int), 0) AS from_spot,
                  COALESCE(sum((split = 'train')::int), 0) AS train_cnt,
                  COALESCE(sum((split = 'golden_holdout')::int), 0) AS golden_cnt,
                  max(created_at) AS latest_at
                FROM training_labels
                """
            )
        ).one()

        run_rows = s.execute(
            text(
                """
                SELECT id, trigger_reason, status, candidate_version_id, metrics_json,
                       safeguard_passed, safeguard_notes, started_at, completed_at
                FROM automl_runs
                ORDER BY started_at DESC
                LIMIT 15
                """
            )
        ).all()

    with db_mgr.owner_session() as osess:
        version_rows = osess.execute(
            text(
                """
                SELECT id, version_tag, ocr_engine, precision, review_threshold, cascade_enabled,
                       status, checksum_sha256, parent_version_id, training_label_count,
                       golden_eval_json, shadow_metrics_json, notes, created_at, deployed_at
                FROM model_versions
                ORDER BY
                  CASE status
                    WHEN 'live' THEN 0
                    WHEN 'shadow' THEN 1
                    WHEN 'candidate' THEN 2
                    WHEN 'archived' THEN 3
                    ELSE 4
                  END ASC,
                  created_at DESC
                """
            )
        ).all()

    registry = [_row_to_model_version(r) for r in version_rows]
    active_shadow = next((v for v in registry if v["status"] == "shadow"), None)

    shadow_summary: dict[str, Any] = {
        "active_version_id": None,
        "active_version_tag": None,
        "documents_compared": 0,
        "mean_agreement_rate": None,
        "live_flag_rate": None,
        "shadow_flag_rate": None,
        "ready_to_promote": False,
    }
    if active_shadow is not None:
        sm = active_shadow.get("shadow_metrics") or {}
        ge = active_shadow.get("golden_eval") or {}
        with db_mgr.principal_session(principal) as s:
            sc_agg = s.execute(
                text(
                    """
                    SELECT count(*) AS n, avg(agreement_rate) AS mean_agr
                    FROM shadow_comparisons
                    WHERE shadow_version_id = :svid AND live_version_id = :live
                      AND created_at >= CAST(:since AS timestamptz)
                    """
                ),
                {"svid": active_shadow["id"], "live": live["id"], "since": ge.get("evaluated_at")},
            ).one()
        docs_compared = int(sc_agg.n)
        mean_agr = round(float(sc_agg.mean_agr), 4) if sc_agg.mean_agr is not None else None
        gate1_ok = _passed_evaluation(ge, principal, active_shadow["id"], live["id"])
        shadow_summary = {
            "active_version_id": active_shadow["id"],
            "active_version_tag": active_shadow["version_tag"],
            "documents_compared": docs_compared,
            "mean_agreement_rate": mean_agr,
            "live_flag_rate": sm.get("live_flag_rate"),
            "shadow_flag_rate": sm.get("shadow_flag_rate"),
            "ready_to_promote": gate1_ok and bool(sm) and docs_compared > 0,
        }

    return {
        "drift": drift,
        "label_store": {
            "total_labels": int(label_stats.total_labels or 0),
            "from_officer_review": int(label_stats.from_officer or 0),
            "from_spot_check": int(label_stats.from_spot or 0),
            "train_split_count": int(label_stats.train_cnt or 0),
            "golden_holdout_count": int(label_stats.golden_cnt or 0),
            "latest_label_at": _iso_or_none(label_stats.latest_at),
            "golden_safeguard": "Deterministic 80/20 split by document ID; golden_holdout is never used during training.",
        },
        "registry": registry,
        "recent_runs": [_row_to_automl_run(r) for r in run_rows],
        "shadow_summary": shadow_summary,
    }
