"""HTTP endpoints serving the canonical benchmark capacity matrix (JSON/CSV) and A8 sizing calculator."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field

from app import api_reference
from app.config import REPO_ROOT
from app.routes.auth import CurrentPrincipal, require_perm
from app.sizing import (
    GPU_PROFILES,
    PRESET_SCENARIOS,
    SizingInput,
    calculate_workload_targets,
    evaluate_profile_for_targets,
)

router = APIRouter()

DEFAULT_MATRIX_JSON = REPO_ROOT / "benchmarks" / "results" / "capacity-matrix.json"
DEFAULT_MATRIX_CSV = REPO_ROOT / "benchmarks" / "results" / "capacity-matrix.csv"


class SizingCalculateRequest(BaseModel):
    dokumen_per_hari: float = Field(default=600.0, gt=0, le=500000)
    rata_rata_halaman_per_dokumen: float = Field(default=4.0, gt=0, le=500)
    proporsi_scan: float = Field(default=0.35, ge=0.0, le=1.0)
    jendela_ingest_jam: float = Field(default=8.0, gt=0, le=24.0)
    faktor_waktu_efektif: float = Field(default=0.85, gt=0.1, le=1.0)
    headroom: float = Field(default=0.25, ge=0.0, le=3.0)
    request_di_menit_sibuk: float = Field(default=24.0, ge=0.0, le=100000)
    target_p95_ms: float = Field(default=3000.0, gt=50.0, le=120000.0)


def _load_matrix(request: Request) -> dict[str, Any]:
    path: Path = getattr(request.app.state, "capacity_matrix_json_path", DEFAULT_MATRIX_JSON)
    if not path.is_file():
        from scripts.generate_sizing_report import build_all_sizing_artifacts

        build_all_sizing_artifacts()
    return json.loads(path.read_text(encoding="utf-8"))


@router.get("/benchmarks/catalog", **api_reference.BENCHMARK_CATALOG)
def get_benchmark_catalog(
    request: Request,
    principal: CurrentPrincipal,
    hardware: str | None = Query(default=None),
    model: str | None = Query(default=None),
    status_label: str | None = Query(default=None),
    pages_corpus: int | None = Query(default=None),
    scan_ratio: float | None = Query(default=None),
    ocr_active: bool | None = Query(default=None),
    concurrency: int | None = Query(default=None),
) -> dict[str, Any]:
    require_perm(principal, "eval:run")
    matrix = _load_matrix(request)
    rows: list[dict[str, Any]] = list(matrix.get("rows", []))

    if hardware:
        rows = [r for r in rows if r.get("hardware") == hardware]
    if model:
        rows = [r for r in rows if model.lower() in str(r.get("model", "")).lower()]
    if status_label:
        rows = [r for r in rows if r.get("status_label") == status_label]
    if pages_corpus is not None:
        rows = [r for r in rows if r.get("pages_corpus") == pages_corpus]
    if scan_ratio is not None:
        rows = [r for r in rows if r.get("scan_ratio") is not None and abs(float(r["scan_ratio"]) - scan_ratio) < 1e-3]
    if ocr_active is not None:
        rows = [r for r in rows if bool(r.get("ocr_active")) is ocr_active]
    if concurrency is not None:
        rows = [r for r in rows if r.get("concurrency") == concurrency]

    return {
        "generated_at": matrix.get("generated_at"),
        "host_environment": matrix.get("host_environment"),
        "readiness_gates": matrix.get("readiness_gates"),
        "arrival_rate_curve": matrix.get("arrival_rate_curve", []),
        "ingest_stage_breakdown": matrix.get("ingest_stage_breakdown", {}),
        "gpu_profiles": GPU_PROFILES,
        "preset_scenarios": PRESET_SCENARIOS,
        "rows": rows,
    }


@router.get("/benchmarks/matrix.csv", response_class=Response, **api_reference.BENCHMARK_CSV)
def download_benchmark_csv(request: Request, principal: CurrentPrincipal) -> Response:
    require_perm(principal, "eval:run")
    path: Path = getattr(request.app.state, "capacity_matrix_csv_path", DEFAULT_MATRIX_CSV)
    if not path.is_file():
        _load_matrix(request)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Berkas CSV matriks kapasitas belum tersedia")
    return Response(
        content=path.read_text(encoding="utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="capacity-matrix.csv"'},
    )


@router.post("/benchmarks/calculate", **api_reference.BENCHMARK_CALCULATE)
def calculate_capacity_plan(
    request: Request,
    req: SizingCalculateRequest,
    principal: CurrentPrincipal,
) -> dict[str, Any]:
    require_perm(principal, "eval:run")
    try:
        inp = SizingInput(**req.model_dump())
        targets = calculate_workload_targets(inp)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    matrix = _load_matrix(request)
    # Pick primary representative row per GPU profile for clean capacity comparison
    seen_hw: set[str] = set()
    recommendations: list[dict[str, Any]] = []
    for row in matrix.get("rows", []):
        hw = row["hardware"]
        if hw in seen_hw:
            continue
        if hw == "RTX 3050 Laptop 4 GB" and ("4B" not in str(row.get("model", "")) or row.get("ocr_active")):
            continue
        seen_hw.add(hw)
        eval_res = evaluate_profile_for_targets(
            profile_row=row,
            targets=targets,
            target_p95_ms=inp.target_p95_ms,
        )
        recommendations.append({**eval_res, "vram_screening": row.get("vram_screening"), "model": row.get("model")})

    return {
        "input": req.model_dump(),
        "targets": targets,
        "profile_evaluations": recommendations,
    }
