"""Offline RAG evaluation: Ragas on loopback llama-server + local E5, with a deterministic fallback.

Two judge modes are reported honestly in every result:

* ``ragas_local_llm`` — Ragas ``LLMContextRecall``, ``LLMContextPrecisionWithReference``,
  ``Faithfulness`` and ``ResponseRelevancy`` judged by the loopback Qwen3 server and scored with
  CPU ``multilingual-e5-small`` embeddings.
* ``deterministic_offline`` — lexical/embedding proxies used when the LLM judge is disabled, the
  generator is ``DeterministicTestLLMClient``, or the judge produced no scores.

``citation_accuracy`` and ``abstention_accuracy`` are always computed deterministically.
"""

from __future__ import annotations

import math
import os
import re
import warnings
from contextlib import nullcontext
from typing import Any, TypedDict

from langchain_core.embeddings import Embeddings

from app.config import settings
from app.embeddings import EmbeddingEngine
from app.evidence import content_tokens
from app.inference import DeterministicTestLLMClient
from app.langchain_llm import build_local_chat_model, validate_loopback_url
from app.rag import SearchAndRAGService
from app.security import Principal, enable_offline_network_guard

# Ragas ships opt-out usage analytics; it must never phone home from a confidential workstation.
os.environ.setdefault("RAGAS_DO_NOT_TRACK", "true")

METRICS = (
    "context_recall",
    "context_precision",
    "faithfulness",
    "answer_relevancy",
    "citation_accuracy",
    "abstention_accuracy",
)
MAX_API_SAMPLES = 10
JUDGE_MAX_TOKENS = 768


class EvalSampleInput(TypedDict, total=False):
    question: str
    ground_truth: str | None  # None/empty => the system is expected to abstain
    document_id: str | None


class LocalE5LangChainEmbeddings(Embeddings):
    """LangChain adapter over the CPU E5 engine, preserving the mandatory E5 prefixes."""

    def __init__(self, engine: EmbeddingEngine | None = None) -> None:
        self.engine = engine or EmbeddingEngine.shared()

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self.engine.embed_passages(list(texts))

    def embed_query(self, text: str) -> list[float]:
        return self.engine.embed_query(text)


# --------------------------------------------------------------------------- deterministic metrics

# A number that stands alone; "2025" inside the edition code "2025-V1" is an identifier, not a value.
_STANDALONE_NUMBER_RE = re.compile(r"(?<![\w-])\d+(?:[.,]\d+)*(?![\w-])")
_WORD_RE = re.compile(r"[^\W\d_]{2,}")
_GLUE_WORDS = frozenset({"rp", "idr", "dan", "atau", "serta", "yaitu", "adalah", "setiap", "per", "untuk", "pada"})


def _standalone_numbers(text_value: str) -> set[str]:
    return {m.group(0).rstrip(".,") for m in _STANDALONE_NUMBER_RE.finditer(text_value)}


def answer_matches_ground_truth(question: str, ground_truth: str, answer: str | None) -> bool:
    """Automatic answer check that tolerates rephrasing but not a different value.

    The answer must carry every number of the reference and no other number unless the question
    already mentions it. Reference words (units such as "miliar" or "jam kerja") must appear in the
    answer or be supplied by the question itself, so "15" answers "Berapa miliar ...?" correctly.
    """
    if not answer or not ground_truth:
        return False
    gt, ans, q = ground_truth.casefold(), answer.casefold(), question.casefold()
    gt_numbers, ans_numbers = _standalone_numbers(gt), _standalone_numbers(ans)
    if not gt_numbers <= ans_numbers:
        return False
    if (ans_numbers - gt_numbers) - _standalone_numbers(q):
        return False
    ans_words, q_words = set(_WORD_RE.findall(ans)), set(_WORD_RE.findall(q))
    gt_words = set(_WORD_RE.findall(gt)) - _GLUE_WORDS
    if gt_numbers:
        # A unit written right after a reference number must be the reference's own ("15 juta" is not "15 miliar")
        allowed_units = gt_words | q_words | _GLUE_WORDS
        for number in gt_numbers:
            for unit in re.findall(rf"(?<![\w-]){re.escape(number)}\s+([^\W\d_]{{2,}})", ans):
                if unit not in allowed_units:
                    return False
        return gt_words <= (ans_words | q_words)
    return bool(gt_words) and gt_words <= ans_words


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def _coverage(needle: str, haystack: str) -> float:
    wanted = content_tokens(needle)
    if not wanted:
        return 0.0
    return len(wanted & content_tokens(haystack)) / len(wanted)


def _average_precision(contexts: list[str], ground_truth: str) -> float:
    gt = content_tokens(ground_truth)
    if not contexts or not gt:
        return 0.0
    need = min(2, len(gt))
    hits, total = 0, 0.0
    for rank, ctx in enumerate(contexts, 1):
        if len(gt & content_tokens(ctx)) >= need:
            hits += 1
            total += hits / rank
    return total / hits if hits else 0.0


def _deterministic_scores(
    question: str, ground_truth: str, answer: str, contexts: list[str], embeddings: Embeddings
) -> dict[str, float]:
    joined = "\n".join(contexts)
    relevancy = 0.0
    if answer:
        relevancy = max(0.0, min(1.0, _cosine(embeddings.embed_query(question), embeddings.embed_query(answer))))
    return {
        "context_recall": round(_coverage(ground_truth, joined), 4),
        "context_precision": round(_average_precision(contexts, ground_truth), 4),
        "faithfulness": round(_coverage(answer, joined), 4) if answer else 0.0,
        "answer_relevancy": round(relevancy, 4),
    }


def _citation_accuracy(sample: EvalSampleInput, result: dict[str, Any]) -> float | None:
    citations = result.get("citations") or []
    if not sample.get("ground_truth"):
        return 1.0 if not citations else 0.0
    if result.get("status") != "ok" or not citations:
        return 0.0
    expected_doc = sample.get("document_id")
    if not expected_doc:
        return None
    return round(sum(c.get("document_id") == expected_doc for c in citations) / len(citations), 4)


# --------------------------------------------------------------------------- ragas judge


def _ragas_scores(
    rows: list[dict[str, Any]], embeddings: Embeddings, judge_base_url: str, judge_model: str
) -> list[dict[str, float | None]]:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        from ragas import EvaluationDataset, RunConfig, SingleTurnSample, evaluate
        from ragas.embeddings import LangchainEmbeddingsWrapper
        from ragas.llms import LangchainLLMWrapper
        from ragas.metrics import (
            Faithfulness,
            LLMContextPrecisionWithReference,
            LLMContextRecall,
            ResponseRelevancy,
        )

        judge = build_local_chat_model(
            base_url=judge_base_url,
            model_name=judge_model,
            max_tokens=JUDGE_MAX_TOKENS,
            timeout_seconds=60.0,
            extra_body={"chat_template_kwargs": {"enable_thinking": False}},
        )
        metric_map = {
            "context_recall": LLMContextRecall(),
            "context_precision": LLMContextPrecisionWithReference(),
            "faithfulness": Faithfulness(),
            # One generated question per answer keeps the single RTX 3050 slot responsive.
            "answer_relevancy": ResponseRelevancy(strictness=1),
        }
        dataset = EvaluationDataset(samples=[
            SingleTurnSample(
                user_input=r["question"],
                retrieved_contexts=r["contexts"] or [""],
                response=r["answer"] or "",
                reference=r["ground_truth"],
            )
            for r in rows
        ])
        result = evaluate(
            dataset,
            metrics=list(metric_map.values()),
            llm=LangchainLLMWrapper(judge),
            embeddings=LangchainEmbeddingsWrapper(embeddings),
            run_config=RunConfig(max_workers=1, timeout=60, max_retries=1),
            show_progress=False,
            raise_exceptions=False,
            allow_nest_asyncio=False,
        )
    scored = result.scores
    out = []
    for row_scores in scored:
        item: dict[str, float | None] = {}
        for key, metric in metric_map.items():
            value = row_scores.get(metric.name)
            item[key] = None if value is None or (isinstance(value, float) and math.isnan(value)) else round(float(value), 4)
        out.append(item)
    return out


# --------------------------------------------------------------------------- public API


def aggregate_scores(per_sample: list[dict[str, Any]]) -> dict[str, float | None]:
    agg: dict[str, float | None] = {}
    for name in METRICS:
        values = [s["metrics"][name] for s in per_sample if s["metrics"].get(name) is not None]
        agg[name] = round(sum(values) / len(values), 4) if values else None
    return agg


def evaluate_rag_samples(
    rag_service: SearchAndRAGService,
    principal: Principal,
    samples: list[EvalSampleInput],
    *,
    use_ragas_llm_judge: bool = True,
    judge_base_url: str | None = None,
    judge_model: str | None = None,
    top_k: int = 4,
    embeddings: Embeddings | None = None,
) -> dict[str, Any]:
    """Run the RLS-scoped RAG pipeline for ``principal`` and score every sample offline."""
    emb = embeddings or LocalE5LangChainEmbeddings(rag_service.embedder)
    guard = enable_offline_network_guard() if settings.offline_mode else nullcontext()
    with guard:
        rows: list[dict[str, Any]] = []
        for sample in samples:
            result, retrieved = rag_service.answer_question_with_contexts(
                principal, sample["question"], document_id=sample.get("document_id"), top_k=top_k,
            )
            rows.append({
                "question": sample["question"],
                "ground_truth": (sample.get("ground_truth") or "").strip(),
                "document_id": sample.get("document_id"),
                "status": result.get("status"),
                "mode": result.get("mode"),
                "answer": result.get("answer") or "",
                "contexts": [c.content for c in retrieved],
                "citations": result.get("citations") or [],
                "result": result,
            })

        answerable = [r for r in rows if r["ground_truth"]]
        wants_judge = use_ragas_llm_judge and (
            judge_base_url is not None or not isinstance(rag_service.llm_client, DeterministicTestLLMClient)
        )
        judge_mode = "deterministic_offline"
        fallback_reason: str | None = None if wants_judge else "llm_judge_disabled"
        judged: list[dict[str, float | None]] = []
        if wants_judge and answerable:
            base = validate_loopback_url(judge_base_url or settings.llm_server_url, offline_mode=settings.offline_mode)
            try:
                judged = _ragas_scores(answerable, emb, base, judge_model or settings.llm_model_name)
            except Exception as exc:  # judge offline, schema drift, etc. — reported, never silent
                fallback_reason = f"ragas_error:{type(exc).__name__}"
                judged = []
            if judged and any(v is not None for item in judged for v in item.values()):
                judge_mode = "ragas_local_llm"
            elif fallback_reason is None:
                fallback_reason = "ragas_returned_no_scores"
                judged = []

        judged_iter = iter(judged)
        per_sample = []
        for r in rows:
            sample: EvalSampleInput = {
                "question": r["question"], "ground_truth": r["ground_truth"], "document_id": r["document_id"],
            }
            abstained = r["status"] == "bukti_tidak_cukup"
            metrics: dict[str, float | None] = {name: None for name in METRICS}
            metrics["abstention_accuracy"] = 1.0 if abstained == (not r["ground_truth"]) else 0.0
            metrics["citation_accuracy"] = _citation_accuracy(sample, r["result"])
            if r["ground_truth"]:
                fallback = _deterministic_scores(r["question"], r["ground_truth"], r["answer"], r["contexts"], emb)
                if judge_mode == "ragas_local_llm":
                    scores = next(judged_iter)
                    metrics.update({k: (scores.get(k) if scores.get(k) is not None else None) for k in fallback})
                else:
                    metrics.update(fallback)
            per_sample.append({
                "question": r["question"],
                "document_id": r["document_id"],
                "expected_abstention": not r["ground_truth"],
                "status": r["status"],
                "mode": r["mode"],
                "answer": r["answer"] or None,
                "retrieved_count": len(r["contexts"]),
                "citation_document_ids": sorted({c.get("document_id") for c in r["citations"]}),
                "metrics": metrics,
            })

    return {
        "judge_mode": judge_mode,
        "judge_fallback_reason": fallback_reason if judge_mode != "ragas_local_llm" else None,
        "sample_count": len(per_sample),
        "aggregate": aggregate_scores(per_sample),
        "samples": per_sample,
    }
