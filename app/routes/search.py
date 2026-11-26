"""HTTP query endpoint and the permission check after inference."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import nullcontext
import json
from pathlib import Path
import time
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse

from app import api_reference
from app.config import REPO_ROOT, settings
from app.inference import DeterministicTestLLMClient
from app.langchain_llm import LocalInferenceError
from app.rag import detect_structured_field_intent
from app.routes.auth import CurrentPrincipal, current_permissions, require_perm
from app.routes.dependencies import Database, Search
from app.routes.schemas import QueryRequest
from app.security import enable_offline_network_guard

router = APIRouter()


def _sse(payload: dict[str, Any]) -> str:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


OCR_ENGINES = (
    ("ppocrv5_mobile", "PP-OCRv5 mobile (cepat, CPU)", ("PP-OCRv5_mobile_det", "latin_PP-OCRv5_mobile_rec")),
    ("ppocrv5_server", "PP-OCRv5 server (lebih teliti, lebih lambat)", ("PP-OCRv5_server_det", "PP-OCRv5_server_rec")),
)


@router.get("/models", **api_reference.LOCAL_MODELS)
def list_local_models(request: Request, rag_service: Search, principal: CurrentPrincipal) -> dict[str, Any]:
    """List the LLM, OCR, and embedding models found on this machine, and which LLM is loaded."""
    require_perm(principal, "search:query")
    llama_mgr = getattr(request.app.state, "llama_manager", None)
    deterministic = isinstance(rag_service.llm_client, DeterministicTestLLMClient)
    active = None if deterministic else getattr(rag_service.llm_client, "model_name", None)
    llm_dir = llama_mgr.models_dir if llama_mgr is not None else REPO_ROOT / "models" / "llm"
    llms = [
        {"id": path.name, "label": path.name.removesuffix(".gguf"), "size_mb": round(path.stat().st_size / 1_048_576), "active": path.name == active}
        for path in sorted(llm_dir.glob("*.gguf"))
    ] if llm_dir.is_dir() else []
    ocr_dir = settings.paddle_cache_dir.resolve() / "official_models"
    return {
        "llm": llms,
        "active_llm": active,
        "llm_switchable": not deterministic and llama_mgr is not None,
        "ocr": [
            {"id": key, "label": label, "installed": all((ocr_dir / name / "inference.pdiparams").is_file() for name in names), "active": key == "ppocrv5_mobile"}
            for key, label, names in OCR_ENGINES
        ],
        "embedding": {"id": Path(settings.embedding_model_path).name, "device": "cpu"},
    }


def _switch_llm_if_requested(request: Request, rag_service: Any, model: str | None) -> dict[str, Any] | None:
    """Load the requested GGUF on the single GPU slot. Returns swap info, or None when nothing changed.

    The switch is global: the 4 GB card holds one model, so every user gets the newly loaded one.
    """
    if not model or isinstance(rag_service.llm_client, DeterministicTestLLMClient):
        return None
    if getattr(rag_service.llm_client, "model_name", None) == model:
        return None
    llama_mgr = getattr(request.app.state, "llama_manager", None)
    if llama_mgr is None or not (llama_mgr.models_dir / model).is_file():
        raise LocalInferenceError(f"Model {model} tidak ada di folder models/llm")
    with llama_mgr.exclusive_eval_lock():
        client, meta = llama_mgr.resolve_client(model, auto_spawn=True)
    if client is None:
        raise LocalInferenceError(str(meta.get("reason") or f"Model {model} gagal dimuat"))
    rag_service.llm_client = client
    return {"model": model, "startup_ms": meta.get("startup_ms")}


@router.post("/query", **api_reference.QUERY)
def query_documents(
    request: Request,
    db_mgr: Database,
    rag_service: Search,
    req: QueryRequest,
    principal: CurrentPrincipal,
) -> dict[str, Any]:
    require_perm(principal, "search:query")
    llama_mgr = getattr(request.app.state, "llama_manager", None)
    if llama_mgr is not None and getattr(llama_mgr, "busy_for_eval", False):
        raise HTTPException(
            status_code=503,
            detail="Server inferensi sedang menjalankan pergantian model evaluasi pada GPU 4 GB. Coba lagi sesaat lagi.",
        )
    try:
        result = rag_service.answer_question(
            principal=principal,
            question=req.question,
            document_id=req.document_id,
            top_k=req.top_k,
            retrieval_mode=req.retrieval_mode,
            context_reduction=req.context_reduction,
        )
    except LocalInferenceError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if current_permissions(db_mgr, principal).permissions != principal.permissions:
        raise HTTPException(status_code=403, detail="Izin berubah selama pencarian")
    return result


@router.post("/query/stream", **api_reference.QUERY_STREAM)
def stream_query_documents(
    request: Request,
    db_mgr: Database,
    rag_service: Search,
    req: QueryRequest,
    principal: CurrentPrincipal,
) -> StreamingResponse:
    require_perm(principal, "search:query")
    llama_mgr = getattr(request.app.state, "llama_manager", None)
    if llama_mgr is not None and getattr(llama_mgr, "busy_for_eval", False):
        raise HTTPException(
            status_code=503,
            detail="Server inferensi sedang menjalankan pergantian model evaluasi pada GPU 4 GB. Coba lagi sesaat lagi.",
        )

    def _permission_error() -> dict[str, Any] | None:
        try:
            if current_permissions(db_mgr, principal).permissions != principal.permissions:
                return {"event": "error", "status_code": 403, "detail": "Izin berubah selama pencarian"}
        except HTTPException as exc:
            return {"event": "error", "status_code": exc.status_code, "detail": str(exc.detail)}
        return None

    def _event_stream() -> Iterator[str]:
        t_start = time.perf_counter()
        streamed_text = ""
        result: dict[str, Any] = {}
        yield _sse(
            {
                "event": "meta",
                "retrieval_mode": req.retrieval_mode,
                "context_reduction": req.context_reduction,
            }
        )

        try:
            with enable_offline_network_guard() if settings.offline_mode else nullcontext():
                field_intent = detect_structured_field_intent(req.question)
                if field_intent is not None:
                    t_ret = time.perf_counter()
                    result = rag_service.structured_lookup(principal, field_intent, document_id=req.document_id)
                    retrieval_ms = round((time.perf_counter() - t_ret) * 1000.0, 2)
                    result["retrieval_ms"] = retrieval_ms
                    result["ttft_ms"] = retrieval_ms
                    result["prompt_tokens_est"] = 0
                    result["output_tokens_est"] = 0
                else:
                    swapped = _switch_llm_if_requested(request, rag_service, req.model)
                    if swapped is not None:
                        yield _sse({"event": "stage", "stage": "model_loaded", **swapped})
                    t_ret = time.perf_counter()
                    retrieved = rag_service.retrieve_chunks(
                        principal=principal,
                        question=req.question,
                        top_k=req.top_k,
                        document_id=req.document_id,
                        retrieval_mode=req.retrieval_mode,
                    )
                    retrieval_ms = round((time.perf_counter() - t_ret) * 1000.0, 2)
                    yield _sse(
                        {
                            "event": "stage",
                            "stage": "retrieved",
                            "retrieval_ms": retrieval_ms,
                            "retrieved_count": len(retrieved),
                        }
                    )
                    # Permissions are re-read before the first token, about once a second while the
                    # model writes, and again before the result, so a revocation cuts the stream short.
                    denied = _permission_error()
                    if denied is not None:
                        yield _sse(denied)
                        return
                    last_check = time.monotonic()
                    for piece in rag_service.iter_answer_from_retrieved_evidence(
                        principal=principal,
                        question=req.question,
                        retrieved=retrieved,
                        context_reduction=req.context_reduction,
                    ):
                        if isinstance(piece, dict):
                            result = piece
                            continue
                        if time.monotonic() - last_check >= 1.0:
                            denied = _permission_error()
                            if denied is not None:
                                yield _sse({"event": "reset"})
                                yield _sse(denied)
                                return
                            last_check = time.monotonic()
                        streamed_text += piece
                        yield _sse({"event": "delta", "delta": piece})
                    result["retrieval_ms"] = retrieval_ms
        except LocalInferenceError as exc:
            if streamed_text:
                yield _sse({"event": "reset"})
            yield _sse({"event": "error", "status_code": 503, "detail": str(exc)})
            return

        # Re-verify permissions before emitting the final answer and citations
        denied = _permission_error()
        if denied is not None:
            if streamed_text:
                yield _sse({"event": "reset"})
            yield _sse(denied)
            return

        answer_text = result.get("answer") or ""
        answer_ok = result.get("status") == "ok" and bool(answer_text)
        if streamed_text and (not answer_ok or streamed_text.strip() != answer_text.strip()):
            # The provisional text failed grounding or differs from the validated answer: withdraw it
            yield _sse({"event": "reset"})
            streamed_text = ""
        if answer_ok and not streamed_text:
            # Clients without token streaming (structured lookup, deterministic client) still get deltas
            for i, word in enumerate(answer_text.split(" ")):
                yield _sse({"event": "delta", "delta": word if i == 0 else f" {word}"})

        total_ms = round((time.perf_counter() - t_start) * 1000.0, 2)
        yield _sse(
            {
                "event": "result",
                **result,
                "total_ms": total_ms,
            }
        )

    return StreamingResponse(
        _event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )
