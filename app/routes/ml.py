"""Thin HTTP routes for Ops Overview, Officer/Spot-Check Review Queue, and AutoML Read -> Learn -> Release loop."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query

from app import api_reference
from app.ml_loop import (
    activate_shadow_run,
    deploy_model_version,
    evaluate_candidate_on_golden,
    get_ml_overview,
    get_ops_overview,
    get_review_queue,
    rollback_model_version,
    run_automl_training,
)
from app.routes.auth import CurrentPrincipal, require_perm
from app.routes.dependencies import Database
from app.routes.schemas import AutoMlTrainRequest

router = APIRouter()


@router.get("/ops/overview", **api_reference.OPS_OVERVIEW)
def ops_overview(db_mgr: Database, principal: CurrentPrincipal) -> dict[str, Any]:
    require_perm(principal, "doc:read")
    return get_ops_overview(db_mgr, principal)


@router.get("/review/queue", **api_reference.REVIEW_QUEUE)
def review_queue(
    db_mgr: Database,
    principal: CurrentPrincipal,
    mode: str = Query(default="flagged", pattern="^(flagged|spot_check)$"),
    limit: int = Query(default=30, ge=1, le=100),
) -> dict[str, Any]:
    require_perm(principal, "doc:read")
    return get_review_queue(db_mgr, principal, mode=mode, limit=limit)


@router.get("/ml/overview", **api_reference.ML_OVERVIEW)
def ml_overview(db_mgr: Database, principal: CurrentPrincipal) -> dict[str, Any]:
    require_perm(principal, "doc:read")
    return get_ml_overview(db_mgr, principal)


@router.post("/ml/train", **api_reference.ML_TRAIN)
def ml_train(
    db_mgr: Database,
    principal: CurrentPrincipal,
    req: AutoMlTrainRequest,
) -> dict[str, Any]:
    require_perm(principal, "doc:review")
    return run_automl_training(
        db_mgr,
        principal,
        trigger_reason=req.trigger_reason,
        target_engine=req.target_engine,
    )


@router.post("/ml/versions/{version_id}/evaluate", **api_reference.ML_EVALUATE)
def ml_evaluate(
    db_mgr: Database,
    version_id: str,
    principal: CurrentPrincipal,
) -> dict[str, Any]:
    require_perm(principal, "doc:review")
    return evaluate_candidate_on_golden(db_mgr, principal, version_id)


@router.post("/ml/versions/{version_id}/shadow", **api_reference.ML_SHADOW)
def ml_shadow(
    db_mgr: Database,
    version_id: str,
    principal: CurrentPrincipal,
) -> dict[str, Any]:
    require_perm(principal, "doc:review")
    return activate_shadow_run(db_mgr, principal, version_id)


@router.post("/ml/versions/{version_id}/deploy", **api_reference.ML_DEPLOY)
def ml_deploy(
    db_mgr: Database,
    version_id: str,
    principal: CurrentPrincipal,
) -> dict[str, Any]:
    require_perm(principal, "doc:review")
    return deploy_model_version(db_mgr, principal, version_id)


@router.post("/ml/rollback", **api_reference.ML_ROLLBACK)
def ml_rollback(db_mgr: Database, principal: CurrentPrincipal) -> dict[str, Any]:
    require_perm(principal, "doc:review")
    return rollback_model_version(db_mgr, principal)
