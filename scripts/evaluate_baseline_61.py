"""Offline benchmark & verification runner for the 61-document baseline dataset (`dataset/manifest_61.json`)."""

from __future__ import annotations

import argparse
import json
import math
import time
from pathlib import Path
from typing import Any

from PIL import Image

from app.config import REPO_ROOT
from app.db import DatabaseManager
from app.evaluation import evaluate_rag_samples
from app.extractors import extract_kk_members, extract_ktp_fields
from app.inference import DeterministicTestLLMClient
from app.ingest import IngestService
from app.ingest_worker import IngestWorker
from app.ocr import inspect_pdf_page_or_ocr
from app.rag import SearchAndRAGService
from app.security import EncryptedFileStore, Principal, enable_offline_network_guard

MANIFEST_PATH = REPO_ROOT / "dataset" / "manifest_61.json"


def _p95(values: list[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, math.ceil(0.95 * len(ordered)) - 1))
    return round(ordered[idx], 2)


def _norm_text(val: str | None) -> str:
    if not val:
        return ""
    return " ".join(val.upper().replace(".", "").replace(",", " ").split())


def verify_manifest_structure(manifest_path: Path = MANIFEST_PATH) -> dict[str, Any]:
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    docs = data["documents"]
    by_cat: dict[str, list[dict[str, Any]]] = {"ktp": [], "kk": [], "sertifikat": [], "standar_pelayanan": []}
    for d in docs:
        by_cat[d["category"]].append(d)

    assert len(docs) == 61, f"Expected 61 total docs, got {len(docs)}"
    assert len(by_cat["ktp"]) == 30
    assert len(by_cat["kk"]) == 10
    assert len(by_cat["sertifikat"]) == 20
    assert len(by_cat["standar_pelayanan"]) == 1

    # Verify unique KTP hashes & JSON pairs
    ktp_hashes = {d["sha256"] for d in by_cat["ktp"]}
    assert len(ktp_hashes) == 30
    for d in by_cat["ktp"]:
        assert (REPO_ROOT / d["file"]).is_file()
        assert (REPO_ROOT / d["annotation_file"]).is_file()

    # Verify 20 QVISTA certificates: 2 per Template01..Template10, all 1500x1060, all unique
    cert_hashes = {d["sha256"] for d in by_cat["sertifikat"]}
    assert len(cert_hashes) == 20
    tpl_counts: dict[str, int] = {}
    for d in by_cat["sertifikat"]:
        p = REPO_ROOT / d["file"]
        with Image.open(p) as im:
            assert im.size == (1500, 1060), f"{p} has size {im.size}, expected (1500, 1060)"
        tpl_counts[d["template"]] = tpl_counts.get(d["template"], 0) + 1
    assert tpl_counts == {f"Template{i:02d}": 2 for i in range(1, 11)}

    return data


def _norm_alnum(val: str | None) -> str:
    if not val:
        return ""
    return "".join(ch for ch in val.upper() if ch.isalnum())


def evaluate_ktp_subset(ktp_docs: list[dict[str, Any]], limit: int | None = None) -> dict[str, Any]:
    selected = ktp_docs[:limit] if limit else ktp_docs
    latencies: list[float] = []
    nik_exact = 0
    nama_exact = 0
    nama_alnum_exact = 0
    tgl_exact = 0
    auto_accepted = 0
    auto_nik_exact = 0
    per_doc: list[dict[str, Any]] = []

    for item in selected:
        raw_bytes = (REPO_ROOT / item["file"]).read_bytes()
        gt = item["ground_truth"]
        t0 = time.perf_counter()
        page = inspect_pdf_page_or_ocr(raw_bytes, mime_type="image/png", enable_preprocess=True)
        fields = {f.field_name: f for f in extract_ktp_fields(page.words, page_num=1, page_image=page.rendered_image)}
        ms = round((time.perf_counter() - t0) * 1000.0, 2)
        latencies.append(ms)

        got_nik = (fields["nik"].field_value or "").strip()
        got_nama = _norm_text(fields["nama"].field_value)
        got_tgl = (fields["tanggal_lahir"].field_value or "").strip()

        exp_nik = (gt.get("nik") or "").strip()
        exp_nama = _norm_text(gt.get("nama"))
        exp_tgl = (gt.get("tanggal_lahir") or "").strip()

        is_nik_ok = got_nik == exp_nik
        is_nama_ok = got_nama == exp_nama
        is_nama_alnum_ok = _norm_alnum(fields["nama"].field_value) == _norm_alnum(gt.get("nama"))
        is_tgl_ok = got_tgl == exp_tgl

        nik_exact += int(is_nik_ok)
        nama_exact += int(is_nama_ok)
        nama_alnum_exact += int(is_nama_alnum_ok)
        tgl_exact += int(is_tgl_ok)
        if fields["nik"].status == "ditemukan":
            auto_accepted += 1
            auto_nik_exact += int(is_nik_ok)

        per_doc.append(
            {
                "file": item["file"],
                "nik_exact": is_nik_ok,
                "nama_exact": is_nama_ok,
                "nama_alnum_exact": is_nama_alnum_ok,
                "tanggal_lahir_exact": is_tgl_ok,
                "nik_status": fields["nik"].status,
                "ms": ms,
            }
        )

    n = max(len(selected), 1)
    return {
        "evaluated_count": len(selected),
        "nik_exact_match": round(nik_exact / n, 4),
        "nama_exact_match": round(nama_exact / n, 4),
        "nama_alnum_exact_match": round(nama_alnum_exact / n, 4),
        "tanggal_lahir_exact_match": round(tgl_exact / n, 4),
        "nik_auto_accepted": auto_accepted,
        "nik_auto_accuracy": round(auto_nik_exact / auto_accepted, 4) if auto_accepted else None,
        "review_rate": round((len(selected) - auto_accepted) / n, 4),
        "p95_ms": _p95(latencies),
        "cases": per_doc,
    }


def _score_kk_members(got_members: list[Any], exp_members: list[dict[str, Any]], sim_set: set[str], long_target: str) -> tuple[int, int, int]:
    row_errors = 0
    sim_swaps = 0
    long_ok = 0
    got_by_nik = {m.nik: m for m in got_members if m.nik}
    for exp in exp_members:
        matched = got_by_nik.get(exp["nik"])
        exp_alnum = _norm_alnum(exp["nama_lengkap"])
        exp_norm = _norm_text(exp["nama_lengkap"])
        if matched is None:
            row_errors += 1
            continue
        got_alnum = _norm_alnum(matched.nama_lengkap)
        if got_alnum != exp_alnum or matched.tanggal_lahir != exp["tanggal_lahir"]:
            row_errors += 1
            if exp_norm in sim_set:
                sim_swaps += 1
        if exp_norm == long_target and got_alnum == exp_alnum:
            long_ok += 1
    return row_errors, sim_swaps, long_ok


def evaluate_kk_f109_subset(kk_docs: list[dict[str, Any]], include_ocr_scan: bool = False) -> dict[str, Any]:
    import cv2
    import fitz
    import numpy as np
    from app.ocr import run_paddle_ocr_on_image

    total_expected_rows = 0
    total_extracted_rows = 0
    row_nik_swaps = 0
    similar_name_pair_swaps = 0
    long_name_exact = 0
    naive_row_errors = 0
    latencies: list[float] = []

    ocr_extracted_rows = 0
    ocr_row_errors = 0
    ocr_similar_swaps = 0
    ocr_long_exact = 0
    ocr_naive_row_errors = 0
    ocr_latencies: list[float] = []

    for item in kk_docs:
        pdf_bytes = (REPO_ROOT / item["file"]).read_bytes()
        gt = json.loads((REPO_ROOT / item["annotation_file"]).read_text(encoding="utf-8"))
        exp_members = gt["members"]
        sim_set = {_norm_text(x) for x in gt["similar_name_pair"]}
        long_target = _norm_text(gt["long_wrapped_name"])

        t0 = time.perf_counter()
        page = inspect_pdf_page_or_ocr(pdf_bytes, page_index=0, mime_type="application/pdf")
        got_members = extract_kk_members(page.words, page_num=1, mode="structure_grid")
        latencies.append(round((time.perf_counter() - t0) * 1000.0, 2))
        naive_members = extract_kk_members(page.words, page_num=1, mode="position_naive")

        total_expected_rows += len(exp_members)
        total_extracted_rows += len(got_members)

        r_err, s_swap, l_ok = _score_kk_members(got_members, exp_members, sim_set, long_target)
        n_err, _, _ = _score_kk_members(naive_members, exp_members, sim_set, long_target)
        row_nik_swaps += r_err
        similar_name_pair_swaps += s_swap
        long_name_exact += l_ok
        naive_row_errors += n_err

        if include_ocr_scan:
            with fitz.open(stream=pdf_bytes, filetype="pdf") as doc:
                pix = doc[0].get_pixmap(dpi=200, alpha=False)
                rgb = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3)
                bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
            t_ocr = time.perf_counter()
            ocr_words, _ = run_paddle_ocr_on_image(bgr, enable_preprocess=False)
            ocr_grid = extract_kk_members(ocr_words, page_num=1, mode="structure_grid")
            ocr_latencies.append(round((time.perf_counter() - t_ocr) * 1000.0, 2))
            ocr_naive = extract_kk_members(ocr_words, page_num=1, mode="position_naive")

            ocr_extracted_rows += len(ocr_grid)
            or_err, os_swap, ol_ok = _score_kk_members(ocr_grid, exp_members, sim_set, long_target)
            on_err, _, _ = _score_kk_members(ocr_naive, exp_members, sim_set, long_target)
            ocr_row_errors += or_err
            ocr_similar_swaps += os_swap
            ocr_long_exact += ol_ok
            ocr_naive_row_errors += on_err

    expected_long_cases = sum(1 for item in kk_docs if item["member_count"] >= 3)
    res: dict[str, Any] = {
        "families_evaluated": len(kk_docs),
        "expected_member_rows": total_expected_rows,
        "extracted_member_rows": total_extracted_rows,
        "row_association_errors": row_nik_swaps,
        "position_naive_row_errors": naive_row_errors,
        "similar_name_pair_swaps": similar_name_pair_swaps,
        "long_wrapped_name_exact": f"{long_name_exact}/{expected_long_cases}",
        "p95_ms": _p95(latencies),
    }
    if include_ocr_scan:
        res["ocr_scan_200dpi"] = {
            "extracted_member_rows": ocr_extracted_rows,
            "structure_grid_row_errors": ocr_row_errors,
            "position_naive_row_errors": ocr_naive_row_errors,
            "similar_name_pair_swaps": ocr_similar_swaps,
            "long_wrapped_name_exact": f"{ocr_long_exact}/{expected_long_cases}",
            "p95_ms": _p95(ocr_latencies),
        }
    return res


def evaluate_qvista_certificates(cert_docs: list[dict[str, Any]], limit: int | None = None) -> dict[str, Any]:
    selected = cert_docs[:limit] if limit else cert_docs
    latencies: list[float] = []
    non_empty_ocr = 0
    templates_seen: set[str] = set()

    for item in selected:
        raw = (REPO_ROOT / item["file"]).read_bytes()
        t0 = time.perf_counter()
        page = inspect_pdf_page_or_ocr(raw, mime_type="image/png", enable_preprocess=True)
        latencies.append(round((time.perf_counter() - t0) * 1000.0, 2))
        if len(page.words) >= 3:
            non_empty_ocr += 1
        templates_seen.add(item["template"])

    return {
        "evaluated_count": len(selected),
        "templates_covered": len(templates_seen),
        "ocr_readable_count": non_empty_ocr,
        "p95_ms": _p95(latencies),
    }


def evaluate_standar_pelayanan_rag(sp_doc: dict[str, Any], db: DatabaseManager, tmp_dir: Path) -> dict[str, Any]:
    store = EncryptedFileStore(tmp_dir / "private_sp")
    ingest = IngestService(db=db, store=store)
    worker = IngestWorker(db=db, store=store, worker_id="w-sp61")
    raw = (REPO_ROOT / sp_doc["file"]).read_bytes()

    t0 = time.perf_counter()
    queued = ingest.enqueue_upload("standar_pelayanan_publik.pdf", raw, tenant_id="exim-demo", owner_id="u-eval")
    while worker.process_next_job():
        pass
    ingest_ms = round((time.perf_counter() - t0) * 1000.0, 2)

    # Ensure doc is marked ready if classified as general/unrecognized so chunks are searchable
    from sqlalchemy import text

    with db.owner_session() as s:
        chunk_cnt = s.execute(
            text("SELECT count(*) FROM document_chunks WHERE document_id = :d AND is_active = true"),
            {"d": queued.document_id},
        ).scalar_one()

    principal = Principal(
        user_id="u-eval",
        tenant_id="exim-demo",
        role="evaluator",
        permissions=frozenset({"doc:read", "search:query", "eval:run", "confidential:read"}),
    )
    rag = SearchAndRAGService(db=db, llm_client=DeterministicTestLLMClient())
    samples = [
        {
            "question": "Berapa hari batas waktu pelaporan pencatatan kelahiran oleh penduduk sejak kelahiran?",
            "ground_truth": "Setiap kelahiran wajib dilaporkan paling lambat 60 hari sejak kelahiran.",
            "document_id": queued.document_id,
        },
        {
            "question": "Berapa suku bunga obligasi luar angkasa tahun 2099?",
            "ground_truth": None,
        },
    ]
    eval_res = evaluate_rag_samples(rag, principal, samples, use_ragas_llm_judge=False)
    return {
        "document_id": queued.document_id,
        "page_count": sp_doc["page_count"],
        "ingest_ms": ingest_ms,
        "indexed_chunks": int(chunk_cnt),
        "rag_evaluation": eval_res["aggregate"],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Verify and benchmark the 61-document baseline dataset.")
    parser.add_argument("--ktp-limit", type=int, default=30, help="Number of KTP PNGs to run through PP-OCRv5")
    parser.add_argument("--cert-limit", type=int, default=20, help="Number of QVISTA PNGs to run through PP-OCRv5")
    parser.add_argument("--output", type=Path, default=REPO_ROOT / "benchmarks" / "results" / "baseline-61.json")
    args = parser.parse_args()

    manifest = verify_manifest_structure(MANIFEST_PATH)
    docs = manifest["documents"]
    ktp_docs = [d for d in docs if d["category"] == "ktp"]
    kk_docs = [d for d in docs if d["category"] == "kk"]
    cert_docs = [d for d in docs if d["category"] == "sertifikat"]
    sp_doc = next(d for d in docs if d["category"] == "standar_pelayanan")

    import pgserver
    import tempfile

    tmp_root = REPO_ROOT / ".pytest_cache" / "baseline61_run"
    tmp_root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=str(tmp_root)) as run_dir:
        run_path = Path(run_dir)
        srv = pgserver.get_server(str(run_path / "pgdata"))
        try:
            uri = srv.get_uri().replace("postgresql://", "postgresql+psycopg://", 1)
            db = DatabaseManager(owner_url=uri, app_password="baseline61_pw")
            db.run_migrations_and_bootstrap()

            with enable_offline_network_guard():
                ktp_res = evaluate_ktp_subset(ktp_docs, limit=args.ktp_limit)
                kk_res = evaluate_kk_f109_subset(kk_docs, include_ocr_scan=True)
                cert_res = evaluate_qvista_certificates(cert_docs, limit=args.cert_limit)
                sp_res = evaluate_standar_pelayanan_rag(sp_doc, db, run_path)
        finally:
            srv.cleanup()

    report = {
        "package": manifest["package_name"],
        "total_documents": manifest["total_documents"],
        "counts_by_category": manifest["counts_by_category"],
        "ktp_30": ktp_res,
        "kk_f109_10": kk_res,
        "qvista_sertifikat_20": cert_res,
        "standar_pelayanan_1": sp_res,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "ktp_30"}, indent=2, ensure_ascii=False))
    print("KTP summary:", {k: v for k, v in ktp_res.items() if k != "cases"})


if __name__ == "__main__":
    main()
