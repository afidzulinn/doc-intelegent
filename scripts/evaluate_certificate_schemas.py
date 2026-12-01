"""Score the certificate schemas through the real ingest pipeline on synthetic certificates.

Usage:
    .\\.venv\\Scripts\\python.exe -m scripts.evaluate_certificate_schemas [--output benchmarks/results/certificate-schemas.json]

Each of the 14 certificate types is generated in Indonesian and English and in two layouts. Every
sample is ingested twice: as a digital PDF with a text layer, and as a degraded scan (small
rotation, blur, noise, JPEG) that goes through PP-OCRv5. The samples are invented and written
with wordings the schemas know, so the scores show the plumbing and the OCR loss, not accuracy on
real certificates. The result file holds counts and field names only.
"""

from __future__ import annotations

import argparse
import json
import time
from collections import Counter, defaultdict
from typing import Any

import cv2
import fitz
import numpy as np
from sqlalchemy import text

from app.certificate_samples import CertificateSample, all_samples, render_pdf
from app.config import REPO_ROOT
from app.ingest import IngestService
from app.ingest_worker import IngestWorker
from app.security import enable_offline_network_guard
from scripts.benchmark import benchmark_db

SCAN_DPI = 150
SCAN_SEED = 2026


def _norm(value: str | None) -> str:
    return " ".join((value or "").casefold().split())


def degrade_to_scan(pdf_bytes: bytes, rng: np.random.Generator) -> bytes:
    """Render the page and make it look like a photocopy: tilt, blur, noise, JPEG artefacts."""
    with fitz.open(stream=pdf_bytes, filetype="pdf") as doc:
        pix = doc[0].get_pixmap(dpi=SCAN_DPI, alpha=False)
    image = cv2.cvtColor(np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3), cv2.COLOR_RGB2BGR)
    angle = float(rng.uniform(-1.5, 1.5))
    h, w = image.shape[:2]
    matrix = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    image = cv2.warpAffine(image, matrix, (w, h), borderValue=(255, 255, 255))
    image = cv2.GaussianBlur(image, (0, 0), sigmaX=0.7)
    noise = rng.normal(0, 6, image.shape).astype(np.float32)
    image = np.clip(image.astype(np.float32) + noise, 0, 255).astype(np.uint8)
    ok, encoded = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 70])
    if not ok:
        raise RuntimeError("JPEG encoding failed")
    return encoded.tobytes()


def _score(sample: CertificateSample, fields: dict[str, tuple[str | None, str]], head: Any) -> dict[str, Any]:
    outcome: Counter[str] = Counter()
    wrong_silent: list[str] = []
    for name, want in sample.expected.items():
        value, status = fields.get(name, (None, "tidak_ditemukan"))
        correct = _norm(value) == _norm(want)
        if correct and status == "ditemukan":
            outcome["benar_otomatis"] += 1
        elif correct:
            outcome["benar_tapi_review"] += 1
        elif status == "ditemukan":
            outcome["salah_lolos"] += 1
            wrong_silent.append(name)
        else:
            outcome["salah_masuk_review"] += 1
    return {
        "outcome": dict(outcome),
        "wrong_silent_fields": wrong_silent,
        "doc_type_ok": head.doc_type == "sertifikat",
        "type_field_ok": _norm(fields.get("tipe_sertifikat", (None, ""))[0]) == _norm(sample.schema_key),
        "status": head.status,
    }


def evaluate() -> dict[str, Any]:
    samples = all_samples()
    rng = np.random.default_rng(SCAN_SEED)
    per_sample: list[dict[str, Any]] = []
    with enable_offline_network_guard(), benchmark_db() as (db, store):
        service = IngestService(db, store)
        for mode in ("digital", "scan"):
            queued: list[tuple[CertificateSample, str, float]] = []
            started = time.perf_counter()
            for sample in samples:
                pdf = render_pdf(sample)
                if mode == "digital":
                    name, payload = f"{sample.name}.pdf", pdf
                else:
                    name, payload = f"{sample.name}.jpg", degrade_to_scan(pdf, rng)
                queued.append((sample, service.enqueue_upload(name, payload, f"cert-{mode}", "evaluator").document_id, 0.0))
            worker = IngestWorker(db, store, worker_id=f"cert-{mode}")
            while worker.process_next_job():
                pass
            wall = round(time.perf_counter() - started, 1)
            with db.owner_session() as s:
                for sample, document_id, _ in queued:
                    head = s.execute(text("SELECT doc_type, sensitivity, status FROM documents WHERE id = :i"), {"i": document_id}).one()
                    rows = s.execute(
                        text("SELECT field_name, field_value, status FROM extracted_fields WHERE document_id = :i AND is_active"), {"i": document_id}
                    ).all()
                    ms = s.execute(text("SELECT COALESCE(sum(processing_ms), 0) FROM document_pages WHERE document_id = :i"), {"i": document_id}).scalar_one()
                    fields = {r.field_name: (r.field_value, r.status) for r in rows}
                    per_sample.append(
                        {"mode": mode, "sample": sample.name, "type": sample.schema_key, "language": sample.language, "layout": sample.layout,
                         "processing_ms": round(float(ms)), **_score(sample, fields, head)}
                    )
            for item in per_sample:
                if item["mode"] == mode:
                    item["batch_wall_seconds"] = wall

    summary: dict[str, Any] = {}
    for mode in ("digital", "scan"):
        rows = [r for r in per_sample if r["mode"] == mode]
        totals: Counter[str] = Counter()
        for r in rows:
            totals.update(r["outcome"])
        fields_total = sum(totals.values())
        by_type: dict[str, dict[str, Any]] = {}
        for key in sorted({r["type"] for r in rows}):
            t_rows = [r for r in rows if r["type"] == key]
            t_totals: Counter[str] = Counter()
            for r in t_rows:
                t_totals.update(r["outcome"])
            by_type[key] = {
                "samples": len(t_rows),
                "fields": sum(t_totals.values()),
                "benar_otomatis": t_totals["benar_otomatis"],
                "benar_tapi_review": t_totals["benar_tapi_review"],
                "salah_lolos": t_totals["salah_lolos"],
                "salah_masuk_review": t_totals["salah_masuk_review"],
                "docs_ready": sum(r["status"] == "ready" for r in t_rows),
                "avg_processing_s": round(sum(r["processing_ms"] for r in t_rows) / len(t_rows) / 1000, 1),
            }
        summary[mode] = {
            "samples": len(rows),
            "fields": fields_total,
            "benar_otomatis": totals["benar_otomatis"],
            "benar_tapi_review": totals["benar_tapi_review"],
            "salah_lolos": totals["salah_lolos"],
            "salah_masuk_review": totals["salah_masuk_review"],
            "doc_type_ok": sum(r["doc_type_ok"] for r in rows),
            "type_field_ok": sum(r["type_field_ok"] for r in rows),
            "docs_ready": sum(r["status"] == "ready" for r in rows),
            "docs_needs_review": sum(r["status"] == "needs_review" for r in rows),
            "avg_processing_s": round(sum(r["processing_ms"] for r in rows) / len(rows) / 1000, 2),
            "max_processing_s": round(max(r["processing_ms"] for r in rows) / 1000, 1),
            "batch_wall_seconds": rows[0]["batch_wall_seconds"],
            "by_type": by_type,
        }
    wrong = defaultdict(list)
    for r in per_sample:
        for name in r["wrong_silent_fields"]:
            wrong[f"{r['mode']}:{r['type']}"].append(name)
    return {"suite": "certificate-schemas", "scan_dpi": SCAN_DPI, "summary": summary, "silent_wrong_fields": dict(wrong), "samples": per_sample}


def main() -> None:
    parser = argparse.ArgumentParser(description="Nilai skema sertifikat lewat pipeline ingest lokal.")
    parser.add_argument("--output", default="benchmarks/results/certificate-schemas.json")
    args = parser.parse_args()
    result = evaluate()
    out = REPO_ROOT / args.output
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"summary": {m: {k: v for k, v in s.items() if k != "by_type"} for m, s in result["summary"].items()}, "silent_wrong_fields": result["silent_wrong_fields"]}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
