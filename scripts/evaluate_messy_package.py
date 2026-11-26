"""Run test package 2 ("messy") through the real ingest pipeline and score it against its manifest.

Usage:
    .\\.venv\\Scripts\\python.exe -m scripts.evaluate_messy_package [--output benchmarks/results/messy-package.json]

The result file holds only counts and pass/fail flags per file. No NIK, name, or OCR text is written.
"""

from __future__ import annotations

import argparse
import json
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import fitz
from sqlalchemy import text

from app.config import REPO_ROOT
from app.ingest import IngestService
from app.ingest_worker import IngestWorker
from app.security import enable_offline_network_guard
from scripts.benchmark import benchmark_db

MANIFEST = REPO_ROOT / "dataset" / "messy" / "manifest_messy.json"


def _norm(value: str | None) -> str:
    return " ".join((value or "").upper().split())


def _score(doc: dict[str, Any], row: dict[str, Any]) -> dict[str, bool]:
    expected = doc.get("expected", {})
    checks: dict[str, bool] = {}
    if "doc_type" in expected:
        checks["doc_type"] = row["doc_type"] == expected["doc_type"]
    if "sensitivity" in expected:
        checks["sensitivity"] = row["sensitivity"] == expected["sensitivity"]
    if "page_types" in expected:
        checks["page_types"] = row["page_types"] == {int(k): v for k, v in expected["page_types"].items()}
    if "must_contain" in expected:
        checks["text_searchable"] = expected["must_contain"] in row["chunk_text"]

    truth = doc.get("ground_truth") or {}
    category = doc["category"]
    if category == "ktp_distorsi" or category == "bundel_campuran":
        ktp_truth = truth.get("ktp", truth)
        fields, status = row["fields"], row["field_status"]
        for name in ("nik", "nama", "tanggal_lahir"):
            correct = _norm(fields.get(name)) == _norm(ktp_truth.get(name))
            checks[f"{name}_benar"] = correct
            # The dangerous case: a wrong value that the pipeline marked as found
            checks[f"{name}_tanpa_salah_diam"] = correct or status.get(name) != "ditemukan"
    if category == "kk_pindai" and doc.get("annotation_file"):
        members = json.loads((REPO_ROOT / doc["annotation_file"]).read_text(encoding="utf-8"))["members"]
        got = {(_norm(r[1]), _norm(r[2])) for r in row["kk"]}
        want = {(_norm(m.get("nama_lengkap") or m.get("nama")), _norm(m.get("nik"))) for m in members}
        checks["kk_semua_baris_benar"] = got == want
        checks["kk_tanpa_salah_diam"] = got == want or row["status"] == "needs_review"
    if category == "sertifikat_ekspor":
        number = truth.get("nomor_sertifikat") or truth.get("certificate_number") or truth.get("nomor")
        if number:
            checks["nomor_sertifikat_benar"] = _norm(row["fields"].get("nomor_sertifikat")) == _norm(number)
    return checks


def evaluate() -> dict[str, Any]:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    per_file: list[dict[str, Any]] = []
    with enable_offline_network_guard(), benchmark_db() as (db, store):
        service = IngestService(db, store)
        ids: dict[str, str] = {}
        rejected: dict[str, str] = {}
        for doc in manifest["documents"]:
            path = REPO_ROOT / doc["file"]
            try:
                ids[doc["file"]] = service.enqueue_upload(path.name, path.read_bytes(), "messy", "loader").document_id
            except Exception as exc:  # noqa: BLE001 - a rejected upload is a result, not a crash
                rejected[doc["file"]] = type(exc).__name__
        worker = IngestWorker(db, store, worker_id="messy-eval")
        started = time.perf_counter()
        while worker.process_next_job():
            pass
        ingest_seconds = round(time.perf_counter() - started, 1)

        with db.owner_session() as s:
            for doc in manifest["documents"]:
                if doc["file"] in rejected:
                    per_file.append({"file": doc["file"], "category": doc["category"], "rejected": rejected[doc["file"]], "checks": {"diterima": False}})
                    continue
                did = ids[doc["file"]]
                head = s.execute(text("SELECT doc_type, sensitivity, status FROM documents WHERE id = :i"), {"i": did}).one()
                field_rows = s.execute(
                    text("SELECT field_name, field_value, status FROM extracted_fields WHERE document_id = :i AND is_active"), {"i": did}
                ).all()
                pages = s.execute(
                    text("SELECT page_num, page_doc_type, extraction_method, processing_ms FROM document_pages WHERE document_id = :i ORDER BY page_num"),
                    {"i": did},
                ).all()
                row = {
                    "doc_type": head.doc_type,
                    "sensitivity": head.sensitivity,
                    "status": head.status,
                    "fields": {r.field_name: r.field_value for r in field_rows},
                    "field_status": {r.field_name: r.status for r in field_rows},
                    "kk": [
                        tuple(r)
                        for r in s.execute(
                            text("SELECT row_index, nama_lengkap, nik FROM kk_members WHERE document_id = :i AND is_active ORDER BY row_index"), {"i": did}
                        ).all()
                    ],
                    "page_types": {p.page_num: p.page_doc_type for p in pages},
                    "chunk_text": " ".join(
                        s.execute(text("SELECT content FROM document_chunks WHERE document_id = :i AND is_active"), {"i": did}).scalars().all()
                    ),
                }
                if doc.get("expected", {}).get("must_contain") and not row["chunk_text"]:
                    # needs_review documents are not indexed; fall back to the stored page text layer
                    with fitz.open(stream=store.read_bytes(f"messy/{did}/v1/original.enc"), filetype="pdf") as pdf:
                        row["chunk_text"] = " ".join(page.get_text() for page in pdf)
                per_file.append(
                    {
                        "file": doc["file"],
                        "category": doc["category"],
                        "variant": doc.get("variant"),
                        "doc_type": head.doc_type,
                        "sensitivity": head.sensitivity,
                        "status": head.status,
                        "ocr_pages": sum(1 for p in pages if p.extraction_method == "paddleocr_ppocrv5"),
                        "processing_ms": round(sum(p.processing_ms or 0 for p in pages)),
                        "checks": _score(doc, row),
                    }
                )

    summary: dict[str, dict[str, Any]] = {}
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in per_file:
        grouped[item["category"]].append(item)
    for category, items in grouped.items():
        totals: Counter[str] = Counter()
        passed: Counter[str] = Counter()
        for item in items:
            for name, ok in item["checks"].items():
                totals[name] += 1
                passed[name] += bool(ok)
        summary[category] = {
            "documents": len(items),
            "status": dict(Counter(i.get("status", "rejected") for i in items)),
            "checks": {name: f"{passed[name]}/{totals[name]}" for name in totals},
            "avg_ms_per_doc": round(sum(i.get("processing_ms", 0) for i in items) / len(items)),
        }
    by_variant: dict[str, dict[str, str]] = {}
    for variant in sorted({i["variant"] for i in grouped.get("ktp_distorsi", []) if i.get("variant")}):
        items = [i for i in grouped["ktp_distorsi"] if i.get("variant") == variant]
        by_variant[variant] = {
            name: f"{sum(bool(i['checks'].get(name)) for i in items)}/{len(items)}"
            for name in ("nik_benar", "nama_benar", "tanggal_lahir_benar", "nik_tanpa_salah_diam", "nama_tanpa_salah_diam")
        }
    return {"package": manifest["package_name"], "ingest_seconds": ingest_seconds, "summary": summary, "ktp_by_variant": by_variant, "files": per_file}


def main() -> None:
    parser = argparse.ArgumentParser(description="Nilai paket uji 2 (dokumen berantakan) lewat pipeline ingest lokal.")
    parser.add_argument("--output", default="benchmarks/results/messy-package.json")
    args = parser.parse_args()
    result = evaluate()
    out = REPO_ROOT / args.output
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: result[k] for k in ("ingest_seconds", "summary", "ktp_by_variant")}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
