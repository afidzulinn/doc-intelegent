"""RAG feedback capture, curated dataset export, and offline evaluation endpoints."""

from __future__ import annotations

import json
import time
from typing import Any
import uuid

from fastapi import APIRouter, HTTPException, Request, status
from sqlalchemy import text

from app import api_reference
from app.demo_seeds import get_eval_preset_suites
from app.evaluation import answer_matches_ground_truth, evaluate_rag_samples
from app.langchain_llm import LocalInferenceError
from app.llama_manager import LlamaServerManager
from app.routes.auth import CurrentPrincipal, current_permissions, require_perm
from app.routes.dependencies import Database, FileStore, Search
from app.routes.schemas import (
    DatasetExportRequest,
    EvalCompareRequest,
    FeedbackRequest,
    ManualGradePatchRequest,
    RagasEvalRequest,
)
from app.security import Principal
from app.training_export import (
    ExportPermissionError,
    FeedbackError,
    export_curated_dataset,
    record_feedback,
)

router = APIRouter()


@router.post("/feedback", status_code=status.HTTP_201_CREATED, **api_reference.FEEDBACK)
def submit_feedback(db_mgr: Database, req: FeedbackRequest, principal: CurrentPrincipal) -> dict[str, Any]:
    require_perm(principal, "search:query")
    try:
        return record_feedback(
            db_mgr,
            principal,
            question=req.question,
            verdict=req.verdict,
            system_answer=req.system_answer,
            corrected_answer=req.corrected_answer,
            verified_chunk_ids=req.verified_chunk_ids,
            rejected_chunk_ids=req.rejected_chunk_ids,
            notes=req.notes,
        )
    except FeedbackError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/datasets/export", **api_reference.DATASET_EXPORT)
def export_dataset(
    db_mgr: Database,
    file_store: FileStore,
    req: DatasetExportRequest,
    principal: CurrentPrincipal,
) -> dict[str, Any]:
    require_perm(principal, "dataset:export")
    try:
        records = export_curated_dataset(db_mgr, file_store, principal, req.format, redact_pii=req.redact_pii)
    except ExportPermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    if current_permissions(db_mgr, principal).permissions != principal.permissions:
        raise HTTPException(status_code=403, detail="Izin berubah selama ekspor")
    return {"format": req.format, "count": len(records), "records": records}


@router.post("/eval/ragas", **api_reference.EVAL_RAGAS)
def run_ragas_evaluation(
    db_mgr: Database,
    rag_service: Search,
    req: RagasEvalRequest,
    principal: CurrentPrincipal,
) -> dict[str, Any]:
    require_perm(principal, "eval:run")
    try:
        report = evaluate_rag_samples(
            rag_service,
            principal,
            [s.model_dump() for s in req.samples],
            use_ragas_llm_judge=req.use_llm_judge,
            top_k=req.top_k,
        )
    except LocalInferenceError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    # Scores embed answers drawn from RLS-scoped evidence: never return them if access changed mid-run.
    if current_permissions(db_mgr, principal).permissions != principal.permissions:
        raise HTTPException(status_code=403, detail="Izin berubah selama evaluasi")
    db_mgr.record_audit_event(
        actor_id=principal.user_id,
        action="eval.ragas",
        tenant_id=principal.tenant_id,
        metadata={"sample_count": report["sample_count"], "judge_mode": report["judge_mode"]},
    )
    return report


@router.get("/eval/presets", **api_reference.EVAL_PRESETS)
def list_eval_presets(db_mgr: Database, principal: CurrentPrincipal) -> dict[str, Any]:
    require_perm(principal, "eval:run")
    return {"suites": get_eval_preset_suites(db_mgr)}


@router.get("/eval/runs", **api_reference.EVAL_RUNS)
def list_eval_runs(db_mgr: Database, principal: CurrentPrincipal) -> dict[str, Any]:
    require_perm(principal, "eval:run")
    with db_mgr.principal_session(principal) as s:
        rows = s.execute(
            text(
                """
                SELECT id, configuration_id, eval_mode, preset_suite, summary_json, items_json, swap_events_json, created_at
                FROM eval_runs
                ORDER BY created_at DESC
                LIMIT 25
                """
            )
        ).all()
    return {
        "runs": [
            {
                "run_id": r.id,
                "configuration_id": r.configuration_id,
                "eval_mode": r.eval_mode,
                "preset_suite": r.preset_suite,
                "summary": r.summary_json,
                "items": r.items_json,
                "swap_events": r.swap_events_json,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ]
    }


@router.post("/eval/compare", **api_reference.EVAL_COMPARE)
def compare_evaluation_configurations(
    request: Request,
    db_mgr: Database,
    rag_service: Search,
    req: EvalCompareRequest,
    principal: CurrentPrincipal,
) -> dict[str, Any]:
    require_perm(principal, "eval:run")
    suites = get_eval_preset_suites(db_mgr)
    suite = suites.get(req.preset_suite)
    if suite is None:
        raise HTTPException(status_code=404, detail="Suite preset evaluasi tidak ditemukan")

    raw_samples = (
        [s.model_dump() for s in req.samples]
        if req.samples
        else list(suite["questions"])[:8]
    )
    if len(raw_samples) > 8:
        raise HTTPException(status_code=422, detail="Maksimal 8 sampel per eksekusi sinkron UI")

    # Enforce that any target document_id in evaluation belongs to is_demo_data=True
    target_tenant = suite["tenant_id"]
    doc_ids = [s["document_id"] for s in raw_samples if s.get("document_id")]
    if doc_ids:
        with db_mgr.owner_session() as s:
            non_demo = s.execute(
                text("SELECT count(*) FROM documents WHERE id = ANY(:ids) AND is_demo_data = false"),
                {"ids": doc_ids},
            ).scalar_one()
        if int(non_demo) > 0:
            raise HTTPException(status_code=403, detail="Mode evaluasi hanya mengizinkan ground truth untuk fixture DATA DEMO")

    eval_principal = (
        Principal(principal.user_id, "bench-a", principal.role, principal.permissions)
        if target_tenant == "bench-a"
        else principal
    )

    llama_mgr: LlamaServerManager = getattr(request.app.state, "llama_manager", None) or LlamaServerManager()
    prior_model = llama_mgr.active_model

    if req.mode == "isolated_model":
        configs = [
            {
                "configuration_id": f"iso__{m.replace('.gguf', '')}__{req.retrieval_mode}__{req.context_reduction}",
                "model": m,
                "retrieval_mode": req.retrieval_mode,
                "context_reduction": req.context_reduction,
            }
            for m in req.models
        ]
    else:
        ret_modes = req.compare_retrieval_modes or [req.retrieval_mode]
        ctx_modes = req.compare_context_modes or [req.context_reduction]
        configs = [
            {
                "configuration_id": f"e2e__{m.replace('.gguf', '')}__{rm}__{cm}",
                "model": m,
                "retrieval_mode": rm,
                "context_reduction": cm,
            }
            for m in req.models
            for rm in ret_modes
            for cm in ctx_modes
        ]

    items: list[dict[str, Any]] = [
        {
            "sample_index": idx,
            "key": smp.get("key") or f"q-{idx + 1}",
            "category": smp.get("category") or "Evaluasi",
            "question": smp["question"],
            "ground_truth": smp.get("ground_truth"),
            "expected_document_id": smp.get("document_id"),
            "expected_page": smp.get("expected_page"),
            "outputs": {},
        }
        for idx, smp in enumerate(raw_samples)
    ]

    shared_retrieved: list[tuple[list[Any], float]] = []
    if req.mode == "isolated_model":
        for smp in raw_samples:
            t_r = time.perf_counter()
            chunks = rag_service.retrieve_chunks(
                principal=eval_principal,
                question=smp["question"],
                top_k=req.top_k,
                document_id=smp.get("document_id"),
                retrieval_mode=req.retrieval_mode,
            )
            shared_retrieved.append((chunks, round((time.perf_counter() - t_r) * 1000.0, 2)))

    swap_events: list[dict[str, Any]] = []
    config_summaries: list[dict[str, Any]] = []

    with llama_mgr.exclusive_eval_lock():
        # Group execution by model so each model loads at most once sequentially on 4 GB VRAM
        unique_models = list(dict.fromkeys(c["model"] for c in configs))
        for model_name in unique_models:
            model_client, swap_meta = llama_mgr.resolve_client(model_name, auto_spawn=req.auto_spawn_gpu)
            swap_events.append(swap_meta)
            matching_cfgs = [c for c in configs if c["model"] == model_name]

            for cfg in matching_cfgs:
                cfg_id = cfg["configuration_id"]
                status_label = swap_meta["status_label"]
                auto_ans_ok = 0
                auto_ans_cases = 0
                auto_abs_ok = 0
                auto_abs_cases = 0

                for idx, smp in enumerate(raw_samples):
                    if model_client is None:
                        items[idx]["outputs"][cfg_id] = {
                            "status_label": status_label,
                            "reason": swap_meta.get("reason"),
                            "status": "belum_diuji",
                            "answer": None,
                            "citations": [],
                            "retrieved_pages": [],
                            "retrieval_ms": shared_retrieved[idx][1] if req.mode == "isolated_model" else None,
                            "ttft_ms": None,
                            "total_ms": None,
                            "prompt_tokens": 0,
                            "output_tokens": 0,
                            "auto_check": None,
                            "manual_grade": {
                                "answer_correct": None,
                                "citation_supported": None,
                                "abstention_correct": None,
                                "notes": None,
                            },
                        }
                        continue

                    t_all = time.perf_counter()
                    if req.mode == "isolated_model":
                        chunks, ret_ms = shared_retrieved[idx]
                    else:
                        t_r = time.perf_counter()
                        chunks = rag_service.retrieve_chunks(
                            principal=eval_principal,
                            question=smp["question"],
                            top_k=req.top_k,
                            document_id=smp.get("document_id"),
                            retrieval_mode=cfg["retrieval_mode"],
                        )
                        ret_ms = round((time.perf_counter() - t_r) * 1000.0, 2)

                    res = rag_service.answer_from_retrieved_evidence(
                        principal=eval_principal,
                        question=smp["question"],
                        retrieved=chunks,
                        context_reduction=cfg["context_reduction"],
                        use_streaming=True,
                        llm_override=model_client,
                    )
                    tot_ms = round(ret_ms + (time.perf_counter() - t_all) * 1000.0, 2)
                    gt = smp.get("ground_truth")
                    if gt:
                        auto_ans_cases += 1
                        is_hit = answer_matches_ground_truth(smp["question"], gt, res.get("answer"))
                        auto_ans_ok += int(is_hit)
                        auto_check = {"answer_match": is_hit}
                    else:
                        auto_abs_cases += 1
                        is_abs = res.get("status") == "bukti_tidak_cukup"
                        auto_abs_ok += int(is_abs)
                        auto_check = {"abstained_correctly": is_abs}

                    items[idx]["outputs"][cfg_id] = {
                        "status_label": "TERUKUR",
                        "status": res.get("status"),
                        "answer": res.get("answer"),
                        "citations": res.get("citations", []),
                        "retrieved_pages": sorted({c.page_num for c in chunks}),
                        "evidence_ids_supplied": [c.evidence_id for c in chunks],
                        "retrieval_ms": ret_ms,
                        "ttft_ms": res.get("ttft_ms"),
                        "total_ms": tot_ms,
                        "prompt_tokens": res.get("prompt_tokens_est", 0),
                        "output_tokens": res.get("output_tokens_est", 0),
                        "auto_check": auto_check,
                        "manual_grade": {
                            "answer_correct": None,
                            "citation_supported": None,
                            "abstention_correct": None,
                            "notes": None,
                        },
                    }

                config_summaries.append(
                    {
                        **cfg,
                        "status_label": status_label,
                        "startup_ms": swap_meta.get("startup_ms"),
                        "reason": swap_meta.get("reason"),
                        "auto_answer_correct": f"{auto_ans_ok}/{auto_ans_cases}" if model_client else None,
                        "auto_abstention_correct": f"{auto_abs_ok}/{auto_abs_cases}" if model_client else None,
                    }
                )

        if req.auto_spawn_gpu and prior_model and llama_mgr.active_model != prior_model:
            llama_mgr.resolve_client(prior_model, auto_spawn=True)

    if current_permissions(db_mgr, principal).permissions != principal.permissions:
        raise HTTPException(status_code=403, detail="Izin berubah selama evaluasi")

    run_id = str(uuid.uuid4())
    group_cfg_id = "+".join(c["configuration_id"] for c in configs)[:180]
    summary_payload = {"configurations": config_summaries, "sample_count": len(items)}

    with db_mgr.principal_session(principal) as s:
        s.execute(
            text(
                """
                INSERT INTO eval_runs
                  (id, tenant_id, created_by, configuration_id, eval_mode, preset_suite, summary_json, items_json, swap_events_json)
                VALUES
                  (:id, :tid, :uid, :cid, :mode, :suite, CAST(:sum_j AS jsonb), CAST(:items_j AS jsonb), CAST(:swap_j AS jsonb))
                """
            ),
            {
                "id": run_id,
                "tid": principal.tenant_id,
                "uid": principal.user_id,
                "cid": group_cfg_id,
                "mode": req.mode,
                "suite": req.preset_suite,
                "sum_j": json.dumps(summary_payload, ensure_ascii=False),
                "items_j": json.dumps(items, ensure_ascii=False),
                "swap_j": json.dumps(swap_events, ensure_ascii=False),
            },
        )

    db_mgr.record_audit_event(
        actor_id=principal.user_id,
        action="eval.compare",
        tenant_id=principal.tenant_id,
        metadata={"run_id": run_id, "mode": req.mode, "preset_suite": req.preset_suite},
    )
    return {
        "run_id": run_id,
        "configuration_id": group_cfg_id,
        "eval_mode": req.mode,
        "preset_suite": req.preset_suite,
        "configurations": config_summaries,
        "swap_events": swap_events,
        "items": items,
    }


@router.patch("/eval/runs/{run_id}/manual-grade", **api_reference.EVAL_MANUAL_GRADE)
def patch_eval_manual_grade(
    run_id: str,
    req: ManualGradePatchRequest,
    db_mgr: Database,
    principal: CurrentPrincipal,
) -> dict[str, Any]:
    require_perm(principal, "eval:run")
    with db_mgr.principal_session(principal) as s:
        row = s.execute(
            text("SELECT id, items_json FROM eval_runs WHERE id = :rid FOR UPDATE"),
            {"rid": run_id},
        ).one_or_none()
        if row is None:
            raise HTTPException(status_code=404, detail="Run evaluasi tidak ditemukan")

        items = list(row.items_json or [])
        if req.sample_index < 0 or req.sample_index >= len(items):
            raise HTTPException(status_code=422, detail="sample_index di luar jangkauan")
        outputs = items[req.sample_index].get("outputs") or {}
        if req.configuration_id not in outputs:
            raise HTTPException(status_code=404, detail="configuration_id tidak ditemukan pada run ini")

        outputs[req.configuration_id]["manual_grade"] = {
            "answer_correct": req.answer_correct,
            "citation_supported": req.citation_supported,
            "abstention_correct": req.abstention_correct,
            "notes": req.notes,
            "graded_by": principal.user_id,
        }
        s.execute(
            text("UPDATE eval_runs SET items_json = CAST(:items_j AS jsonb) WHERE id = :rid"),
            {"items_j": json.dumps(items, ensure_ascii=False), "rid": run_id},
        )

    return {"run_id": run_id, "sample_index": req.sample_index, "configuration_id": req.configuration_id, "status": "saved"}
