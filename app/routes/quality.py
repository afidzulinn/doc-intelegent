"""Extraction quality measured on the client's own documents, from reviewer corrections."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi import APIRouter

from app import api_reference
from app.config import settings
from app.field_quality import field_quality_report
from app.routes.auth import CurrentPrincipal, require_perm
from app.routes.dependencies import Database

router = APIRouter()


@router.get("/quality/fields", **api_reference.FIELD_QUALITY)
def get_field_quality(
    db_mgr: Database,
    principal: CurrentPrincipal,
    schema_version: str | None = None,
    audit_only: bool = False,
) -> dict[str, Any]:
    require_perm(principal, "doc:read")
    return field_quality_report(db_mgr, principal, schema_version=schema_version, audit_only=audit_only)


def latest_evaluation(root: Path) -> dict[str, Any]:
    """Overall metrics of the newest evaluation run; per-group breakdowns stay in the run folder."""
    runs = sorted(p for p in root.glob("run_*") if (p / "metrics.json").is_file()) if root.is_dir() else []
    if not runs:
        return {"run": None}
    run = runs[-1]  # folder names carry a UTC timestamp, so the last one is the newest
    metrics = json.loads((run / "metrics.json").read_text(encoding="utf-8"))
    # config.yaml is written as JSON, which is also valid YAML
    config = json.loads((run / "config.yaml").read_text(encoding="utf-8"))
    manifest_path = run / "dataset_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.is_file() else {}
    groups = {
        name: [m for m in ms if m.get("breakdown", "all") == "all"]
        for name, ms in metrics.items()
        if name != "targets" and not name.endswith("Breakdowns")
    }
    return {
        "run": run.name,
        "config": config,
        "dataset": {k: v for k, v in manifest.items() if not isinstance(v, (list, dict))},
        "targets": metrics.get("targets", []),
        "groups": groups,
    }


@router.get("/quality/evaluation", **api_reference.EVALUATION_LATEST)
def get_latest_evaluation(principal: CurrentPrincipal) -> dict[str, Any]:
    require_perm(principal, "doc:read")
    return latest_evaluation(settings.evaluation_reports_dir)
