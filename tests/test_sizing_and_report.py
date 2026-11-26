"""Tests for Task 3: A8 sizing math, zero-goodput safety, capacity-matrix CSV/JSON, and verified LaTeX/PDF report."""

from __future__ import annotations

import json
from pathlib import Path

import fitz
from fastapi.testclient import TestClient
import pytest

from app.api import create_app
from app.db import DatabaseManager
from app.inference import DeterministicTestLLMClient
from app.security import EncryptedFileStore, create_access_token
from app.sizing import (
    GPU_PROFILES,
    SizingInput,
    calculate_workload_targets,
    compute_kv_cache_gib,
    evaluate_profile_for_targets,
)
from scripts.generate_sizing_report import build_all_sizing_artifacts, verify_report_numbers


def test_a8_sizing_formulas_and_zero_goodput_guard() -> None:
    inp = SizingInput(
        dokumen_per_hari=600,
        rata_rata_halaman_per_dokumen=4.0,
        proporsi_scan=0.35,
        jendela_ingest_jam=8.0,
        faktor_waktu_efektif=0.80,
        headroom=0.25,
        request_di_menit_sibuk=24.0,
        target_p95_ms=3000.0,
    )
    targets = calculate_workload_targets(inp)
    assert targets["total_halaman_per_hari"] == pytest.approx(2400.0)
    assert targets["halaman_scan_per_hari"] == pytest.approx(840.0)
    assert targets["jam_efektif"] == pytest.approx(6.4)
    assert targets["target_total_halaman_per_jam"] == pytest.approx(375.0)
    assert targets["target_scan_per_jam"] == pytest.approx(131.25)
    assert targets["target_chat_rps"] == pytest.approx(0.4)
    assert targets["target_chat_rps_with_headroom"] == pytest.approx(0.5)

    # All 7 required hardware profiles exist
    expected_gpus = {
        "RTX 3050 Laptop 4 GB",
        "NVIDIA L4 24 GB",
        "NVIDIA L40 48 GB",
        "NVIDIA L40S 48 GB",
        "NVIDIA H100 SXM 80 GB",
        "NVIDIA H100 PCIe 80 GB",
        "NVIDIA H100 NVL 94 GB",
    }
    assert expected_gpus <= set(GPU_PROFILES.keys())

    # Tight p95 target (500 ms) against a 1991 ms measured profile must report infeasible without ZeroDivisionError
    tight_inp = SizingInput(
        dokumen_per_hari=120,
        rata_rata_halaman_per_dokumen=3.0,
        proporsi_scan=0.25,
        jendela_ingest_jam=8.0,
        faktor_waktu_efektif=0.85,
        headroom=0.25,
        request_di_menit_sibuk=12.0,
        target_p95_ms=500.0,
    )
    tight_targets = calculate_workload_targets(tight_inp)
    rtx_eval = evaluate_profile_for_targets(
        profile_row={
            "hardware": "RTX 3050 Laptop 4 GB",
            "status_label": "TERUKUR",
            "chat_p95_ms": 1991.0,
            "goodput_rps": 0.42,
            "scan_pages_per_hour": 190.0,
        },
        targets=tight_targets,
        target_p95_ms=500.0,
    )
    assert rtx_eval["chat_feasible"] is False
    assert rtx_eval["chat_replicas_needed"] is None

    # Unmeasured L40 profile never invents replicas; reports pilot minimum goodput to prove
    l40_eval = evaluate_profile_for_targets(
        profile_row={
            "hardware": "NVIDIA L40 48 GB",
            "status_label": "BELUM DIUJI",
            "chat_p95_ms": None,
            "goodput_rps": None,
            "scan_pages_per_hour": None,
        },
        targets=targets,
        target_p95_ms=3000.0,
    )
    assert l40_eval["status_label"] == "BELUM DIUJI"
    assert l40_eval["chat_replicas_needed"] is None
    assert l40_eval["pilot_minimum_goodput_rps"] == pytest.approx(0.5)

    # KV cache calculation check (Qwen3-4B: 36 layers, 8 kv heads, 128 head_dim, ctx 4096, batch 8, FP16=2B -> 4.5 GiB)
    kv_gib = compute_kv_cache_gib(n_layers=36, n_kv_heads=8, d_head=128, ctx_len=4096, batch_size=8, bytes_per_elem=2)
    assert kv_gib == pytest.approx(4.5)


def test_report_generator_matrix_csv_tex_pdf_and_cross_verification(tmp_path: Path) -> None:
    out_matrix_json = tmp_path / "capacity-matrix.json"
    out_matrix_csv = tmp_path / "capacity-matrix.csv"
    out_tex = tmp_path / "bab_sizing_dan_scaleup.tex"
    out_pdf = tmp_path / "laporan-sizing-dan-scaleup.pdf"

    artifacts = build_all_sizing_artifacts(
        matrix_json_path=out_matrix_json,
        matrix_csv_path=out_matrix_csv,
        tex_path=out_tex,
        pdf_path=out_pdf,
    )
    assert out_matrix_json.is_file()
    assert out_matrix_csv.is_file()
    assert out_tex.is_file()
    assert out_pdf.is_file()
    assert out_pdf.read_bytes().startswith(b"%PDF-")

    tex_content = out_tex.read_text(encoding="utf-8")
    assert "\\section{Sizing dan Rencana Scale-Up}" in tex_content
    assert "\u2014" not in tex_content  # R-02: zero em dashes

    with fitz.open(str(out_pdf)) as pdf_doc:
        assert pdf_doc.page_count >= 2
        pdf_text = "\n".join(p.get_text("text") for p in pdf_doc)
    assert "Sizing dan Rencana Scale-Up" in pdf_text
    assert "3215" in pdf_text or "3.215" in pdf_text
    assert "\u2014" not in pdf_text

    # Cross-verification against raw gpu.json, eximbank-scale.json, baseline-61.json must pass
    check = verify_report_numbers(
        matrix_json_path=out_matrix_json,
        tex_path=out_tex,
        pdf_path=out_pdf,
    )
    assert check["verified"] is True

    # Tampering with measured peak VRAM in matrix JSON must fail verification
    tampered = json.loads(out_matrix_json.read_text(encoding="utf-8"))
    for row in tampered["rows"]:
        if row["hardware"] == "RTX 3050 Laptop 4 GB" and "4B" in row["model"]:
            row["peak_vram_mib"] = 9999
    out_matrix_json.write_text(json.dumps(tampered), encoding="utf-8")
    with pytest.raises(AssertionError):
        verify_report_numbers(matrix_json_path=out_matrix_json, tex_path=out_tex, pdf_path=out_pdf)


def test_benchmarks_api_rbac_and_filters(pg_db: DatabaseManager, tmp_path: Path) -> None:
    store = EncryptedFileStore(tmp_path / "priv_bench")
    matrix_json = tmp_path / "capacity-matrix.json"
    matrix_csv = tmp_path / "capacity-matrix.csv"
    build_all_sizing_artifacts(
        matrix_json_path=matrix_json,
        matrix_csv_path=matrix_csv,
        tex_path=tmp_path / "ch.tex",
        pdf_path=tmp_path / "rep.pdf",
    )

    app = create_app(db=pg_db, store=store, llm_client=DeterministicTestLLMClient())
    app.state.capacity_matrix_json_path = matrix_json
    app.state.capacity_matrix_csv_path = matrix_csv
    client = TestClient(app)

    tok_client = create_access_token("u-c", "exim-demo", "client", ["doc:read", "search:query"])
    tok_eval = create_access_token("u-e", "exim-demo", "evaluator", ["doc:read", "search:query", "eval:run"])

    assert client.get("/api/v1/benchmarks/catalog", headers={"Authorization": f"Bearer {tok_client}"}).status_code == 403

    cat_resp = client.get(
        "/api/v1/benchmarks/catalog",
        params={"hardware": "RTX 3050 Laptop 4 GB"},
        headers={"Authorization": f"Bearer {tok_eval}"},
    )
    assert cat_resp.status_code == 200
    rows = cat_resp.json()["rows"]
    assert rows and all(r["hardware"] == "RTX 3050 Laptop 4 GB" for r in rows)

    csv_resp = client.get("/api/v1/benchmarks/matrix.csv", headers={"Authorization": f"Bearer {tok_eval}"})
    assert csv_resp.status_code == 200
    assert "text/csv" in csv_resp.headers["content-type"]

    calc_resp = client.post(
        "/api/v1/benchmarks/calculate",
        json={
            "dokumen_per_hari": 600,
            "rata_rata_halaman_per_dokumen": 4.0,
            "proporsi_scan": 0.35,
            "jendela_ingest_jam": 8.0,
            "faktor_waktu_efektif": 0.80,
            "headroom": 0.25,
            "request_di_menit_sibuk": 24.0,
            "target_p95_ms": 3000.0,
        },
        headers={"Authorization": f"Bearer {tok_eval}"},
    )
    assert calc_resp.status_code == 200
    assert calc_resp.json()["targets"]["total_halaman_per_hari"] == pytest.approx(2400.0)
