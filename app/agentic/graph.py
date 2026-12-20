"""One local StateGraph. All nodes return replacements, with no accumulating reducers."""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable
from concurrent.futures import TimeoutError as FutureTimeout
from dataclasses import dataclass
from functools import lru_cache

import numpy as np
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from langsmith import tracing_context

from app.agentic.contracts import (
    Capability, Code, DocumentAgentState, FinalDecision, ReflectionRecord, now,
)
from app.agentic.language import combine_languages
from app.agentic.field_retry import validate_crop, validated
from app.agentic.normalization import ProtectedCandidate
from app.agentic.observation import Workspace, nik_problem
from app.agentic.policy import Strategy, plans, reflect, stopping_reason
from app.agentic.tools import Reader, bounded_read, capabilities, local_reader, precondition
from app.config import Settings
from app.ingest_pipeline import ExtractedVersion
from app.ocr import PageInspectionResult
from app.page_quality import map_bbox_with_homography


@dataclass(repr=False)
class RunResult:
    state: DocumentAgentState
    candidates: list[ProtectedCandidate]
    best: ProtectedCandidate | None = None


def failed_run(document: ExtractedVersion, tenant_id: str, document_id: str, version_id: str, config: Settings) -> RunResult:
    """Fail closed without serializing the exception or any unfinished candidate."""
    valid, missing = Workspace(document, {}).counts()
    decision = FinalDecision(status="failed", reason="graph_error", review_required=True, resolved=valid,
                             unresolved=missing, recovered=0, duration_ms=None, failures=("graph_error",))
    return RunResult(DocumentAgentState(
        run_id=str(uuid.uuid4()), tenant_id=tenant_id, document_id=document_id, version_id=version_id,
        mode=config.agent_mode, document_type=document.classification.doc_type, route="failed",
        stop="graph_error", decision=decision, diagnoses=decision.failures,
    ), [])


class Orchestrator:
    def __init__(self, work: Workspace, config: Settings, strategy: Strategy, reader: Reader,
                 cancelled: Callable[[], bool]):
        self.work = work
        self.config = config
        self.strategy = strategy
        self.reader = reader
        self.cancelled = cancelled
        self.started = time.monotonic()
        self.deadline = self.started + config.agent_document_timeout_seconds
        self.page_deadlines: dict[int, float] = {}

    def interrupt(self) -> Code | None:
        if self.cancelled():
            return "cancelled"
        if time.monotonic() >= self.deadline:
            return "timeout"
        return None

    def initialize(self, state: DocumentAgentState) -> dict:
        prior_reads = sum(fc.region_reads for fc, _ in self.work.document.fields.values())
        return {"remaining_actions": max(0, self.config.agent_max_actions_per_document - prior_reads),
                "stop": self.interrupt(), "updated_at": now()}

    def observe(self, state: DocumentAgentState) -> dict:
        pages = () if state.stop else self.work.observe()
        return {"pages": pages, "language": combine_languages(p.language for p in pages)}

    def diagnose(self, state: DocumentAgentState) -> dict:
        return {"diagnoses": self.work.diagnose()}

    def capability_reflection(self, state: DocumentAgentState) -> dict:
        choices, excluded = plans(state, self.work, self.config, self.strategy) if not state.stop else ([], [])
        if self.config.agent_learned_policy_enabled:
            excluded.append("policy_unapproved")
        return {"choices": tuple(choices), "excluded": tuple(dict.fromkeys((*state.excluded, *excluded)))}

    def memory_reflection(self, state: DocumentAgentState) -> dict:
        available = reflect(state, self.strategy)
        blocked = ("previous_attempt",) if len(available) != len(state.choices) else ()
        return {"choices": available, "excluded": tuple(dict.fromkeys((*state.excluded, *blocked)))}

    def plan(self, state: DocumentAgentState) -> dict:
        stop = state.stop or self.interrupt()
        if not stop and state.choices:
            stop = stopping_reason(state, self.config, self.strategy)
        return {"plan": state.choices[0] if state.choices and not stop else None, "stop": stop}

    def compare(self, state: DocumentAgentState, raw: str, score: float | None) -> Code:
        plan = state.plan
        assert plan
        if plan.field != "nik":
            target = self.work.get(plan.field)
            assert target and target.bbox
            value = validate_crop(plan.field, raw)
            if value is None:
                return "no_gain"
            previous = validated(plan.field, target.field_value)
            if value == previous:
                return "confirmed"
            # A different valid reading is a conflict. Neither is promoted to a verified value.
            self.work.conflict = self.work.conflict or previous is not None
            page = self.work.pages[plan.page]
            original = (map_bbox_with_homography(target.bbox, np.linalg.inv(page.transform_matrix))
                        if page.transform_matrix else None)
            self.work.candidates.append(ProtectedCandidate(
                field_name=plan.field, label=plan.field.replace("_", " "), raw=raw, normalized=value,
                language=state.language, page=plan.page, bbox=target.bbox, original_bbox=original,
                status="conflicting" if self.work.conflict else "requires_review", score=score, source="region",
                attempt=len(state.history) + 1,
            ))
            return "conflict" if self.work.conflict else "recovered"
        nik = self.work.get("nik")
        assert nik and nik.bbox
        value = "".join(raw.split())
        # No padding, transliteration, inferred digits or cross-engine confidence comparison.
        if nik_problem(value, self.work.birthday):
            return "no_gain"
        conflict = (not nik.identifier_inferred and not nik_problem(nik.field_value, None) and value != nik.field_value) or any(
            other.field_name == "nik" and other.normalized and other.normalized != value
            for other in self.work.candidates
        )
        if conflict:
            self.work.conflict = True
        # Never retain or suggest an identifier supplied by a generative reader.
        if plan.action == "local_visual":
            return "conflict" if conflict else "unverified_candidate"
        page = self.work.pages[plan.page]
        original = None
        if page.transform_matrix:
            original = map_bbox_with_homography(nik.bbox, np.linalg.inv(page.transform_matrix))
        candidate = ProtectedCandidate(
            field_name="nik", label="NIK", raw=raw, normalized=value, language="id", page=plan.page,
            bbox=nik.bbox, original_bbox=original, status="requires_review", score=score,
            source="alternative" if plan.action == "page_alternative" else "region",
            attempt=len(state.history) + 1,
        )
        self.work.candidates.append(candidate)
        # A different, well-formed identifier is a conflict, even when the date appears to agree.
        if conflict:
            candidate.status = "conflicting"
            return "conflict"
        self.work.best = candidate
        return "recovered"

    def execute(self, state: DocumentAgentState) -> dict:
        plan = state.plan
        if not plan:
            return {"updated_at": now()}
        cap = next(c for c in state.capabilities if c.action == plan.action)
        forbidden = precondition(self.work, cap, self.config, plan.field)
        if forbidden:
            return {"stop": "no_feasible_action", "excluded": tuple(dict.fromkeys((*state.excluded, forbidden)))}
        started = time.monotonic()
        page_end = self.page_deadlines.setdefault(plan.page, started + self.config.agent_page_timeout_seconds)
        deadline = min(self.deadline, page_end)
        stop: Code | None = self.interrupt()
        if stop:
            return {"stop": stop}
        target = self.work.get(plan.field)
        assert target and target.bbox
        try:
            read = bounded_read(self.reader, plan, self.work.pages[plan.page], target.bbox,
                                deadline - time.monotonic())
            stop = self.interrupt() or ("timeout" if time.monotonic() >= deadline else None)
            outcome = stop or self.compare(state, read.text, read.score)
        except (TimeoutError, FutureTimeout):
            stop = outcome = "timeout"
        except (ConnectionError, OSError):
            outcome = "transient_error"
        except Exception:
            outcome = "tool_error"
        record = ReflectionRecord(
            iteration=len(state.history) + 1, plan=plan, outcome=outcome,
            previous_quality=0, resulting_quality=int(outcome in ("recovered", "confirmed")),
            duration_ms=round(1000 * (time.monotonic() - started), 2),
        )
        return {"history": (*state.history, record), "remaining_actions": state.remaining_actions - 1,
                "stop": stop, "updated_at": now()}

    def evaluate(self, state: DocumentAgentState) -> dict:
        failures = self.work.diagnose()
        stop = state.stop or self.interrupt()
        if stop == "cancelled":
            route = "cancelled"
        elif stop == "timeout" or "model_missing" in failures or "no_pages" in failures:
            route, stop = "incomplete", stop or ("model_missing" if state.pages else "no_pages")
        elif not failures and not stop and not state.history:
            route, stop = "accept", "validated"
        elif "conflict" in failures or self.work.best:
            route, stop = "human_review", "conflict" if "conflict" in failures else "unverified_candidate"
        elif not stop and not state.plan and any(r.outcome == "recovered" for r in state.history):
            route, stop = "human_review", "unverified_candidate"
        elif stop or not state.plan:
            route, stop = "human_review", stop or ("budget" if "budget" in state.excluded else "no_feasible_action")
        else:
            stop = stopping_reason(state, self.config, self.strategy)
            route = "human_review" if stop else "adapt"
        return {"route": route, "stop": stop, "diagnoses": failures}

    def adapt(self, state: DocumentAgentState) -> dict:
        return {"plan": None, "choices": (), "updated_at": now()}

    def finalize(self, state: DocumentAgentState) -> dict:
        resolved, unresolved = self.work.counts()
        decision = FinalDecision(
            status=state.route, reason=state.stop or "graph_error", review_required=state.route != "accept",
            resolved=resolved, unresolved=unresolved, recovered=sum(r.outcome == "recovered" for r in state.history),
            duration_ms=round(1000 * (time.monotonic() - self.started), 2), failures=state.diagnoses,
        )
        return {"decision": decision, "choices": (), "plan": None, "updated_at": now()}


def _node(method: Callable[[Orchestrator, DocumentAgentState], dict]):
    def dispatch(state: DocumentAgentState, runtime: Runtime[Orchestrator]) -> dict:
        return method(runtime.context, state)
    return dispatch


@lru_cache(maxsize=1)
def compiled_graph():
    # Cache only topology. No session, private page or mutable instance survives invocation.
    graph = StateGraph(DocumentAgentState, context_schema=Orchestrator)
    previous = START
    for node in (Orchestrator.initialize, Orchestrator.observe, Orchestrator.diagnose,
                 Orchestrator.capability_reflection, Orchestrator.memory_reflection,
                 Orchestrator.plan, Orchestrator.execute, Orchestrator.evaluate):
        graph.add_node(node.__name__, _node(node))
        graph.add_edge(previous, node.__name__)
        previous = node.__name__
    graph.add_node("adapt", _node(Orchestrator.adapt))
    graph.add_edge("adapt", "observe")
    routes = {"adapt": "adapt"}
    for terminal in ("accept", "human_review", "incomplete", "failed", "cancelled"):
        routes[terminal] = terminal
        graph.add_node(terminal, _node(Orchestrator.finalize))
        graph.add_edge(terminal, END)
    graph.add_conditional_edges("evaluate", lambda s: s.route, routes)
    return graph.compile(checkpointer=False, debug=False)


def run_agent(document: ExtractedVersion, pages: list[PageInspectionResult], *, tenant_id: str, document_id: str,
              version_id: str, config: Settings, cancelled: Callable[[], bool] = lambda: False,
              strategy: Strategy | None = None, reader: Reader | None = None,
              registry: tuple[Capability, ...] | None = None,
              initial_candidates: tuple[ProtectedCandidate, ...] | list[ProtectedCandidate] = ()) -> RunResult:
    if config.agent_mode == "off":
        raise ValueError("Agent is off")
    work = Workspace(document, {page.page_num: page for page in pages}, candidates=list(initial_candidates))
    flow = Orchestrator(work, config, strategy or Strategy(visual=config.agent_local_vlm_enabled),
                        reader or local_reader(config), cancelled)
    initial = DocumentAgentState(
        run_id=str(uuid.uuid4()), tenant_id=tenant_id, document_id=document_id, version_id=version_id,
        mode=config.agent_mode, document_type=document.classification.doc_type,
        capabilities=capabilities(config) if registry is None else registry,
    )
    with tracing_context(enabled=False):
        output = compiled_graph().invoke(initial, context=flow, config={
            "recursion_limit": (config.agent_max_refinement_rounds + 2) * 10, "callbacks": [],
        })
    return RunResult(DocumentAgentState.model_validate(output), work.candidates, work.best)
