"""Bounded deterministic refinement, with switchable components for offline ablations."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass

from app.agentic.contracts import ActionPlan, Code, DocumentAgentState
from app.agentic.observation import Workspace
from app.agentic.tools import precondition
from app.config import Settings


@dataclass(frozen=True)
class Strategy:
    capability: bool = True
    memory: bool = True
    regions: bool = True
    adaptive_stop: bool = True
    visual: bool = False


def plans(state: DocumentAgentState, work: Workspace, settings: Settings, strategy: Strategy) -> tuple[list[ActionPlan], list[Code]]:
    target = work.get("nik")
    if not target or not {"invalid_nik", "date_mismatch"}.intersection(state.diagnoses):
        return [], []
    if "multiple_identities" in state.diagnoses or "conflict" in state.diagnoses or work.best:
        return [], []
    excluded: list[Code] = []
    ranked: list[tuple[float, ActionPlan]] = []
    page = next((p for p in state.pages if p.page == target.page_num), None)
    attempts = [r for r in state.history if r.plan.page == target.page_num]
    if not page or len(attempts) + page.baseline_region_reads >= settings.agent_max_actions_per_page:
        return [], ["budget" if page else "no_region"]
    for cap in state.capabilities:
        action = cap.action
        if (action == "local_visual" and not strategy.visual) or (action.startswith("region") and not strategy.regions):
            continue
        if strategy.capability and (reason := precondition(work, cap, settings)):
            excluded.append(reason)
            continue
        if action == "page_alternative":
            if sum(r.plan.action == action for r in attempts) >= settings.agent_max_alternative_ocr_runs:
                excluded.append("budget")
                continue
        elif action == "local_visual":
            if any(r.plan.action == action for r in attempts):
                excluded.append("budget")
                continue
        elif (page.baseline_region_reads + sum(r.plan.action.startswith("region") for r in attempts)
              >= settings.agent_max_region_retries_per_field):
            excluded.append("budget")
            continue
        signature = (state.tenant_id, state.document_id, state.version_id, state.pipeline_version,
                     state.policy_version, page.page, "nik", action, cap.engine, cap.device, "read-image-v1")
        digest = hashlib.sha256(json.dumps(signature, separators=(",", ":")).encode()).hexdigest()
        # Ordinal preferences, not predicted accuracy or measured costs.
        effort, risk = {"region_pad": (0.1, 0.1), "region_contrast": (0.2, 0.2),
                        "page_alternative": (1., 0.4), "local_visual": (1., 1.)}[action]
        preferred = action == ("region_contrast" if "low_contrast" in page.problems else "region_pad")
        utility = float(preferred) - settings.agent_compute_weight * effort - settings.agent_risk_weight * risk
        ranked.append((utility, ActionPlan(action=action, page=page.page, fingerprint=digest, reasons=state.diagnoses)))
    return [p for _, p in sorted(ranked, key=lambda pair: -pair[0])], excluded


def reflect(state: DocumentAgentState, strategy: Strategy) -> tuple[ActionPlan, ...]:
    if not strategy.memory:
        return state.choices
    tried = {r.plan.fingerprint for r in state.history if r.outcome != "transient_error"}
    return tuple(p for p in state.choices if p.fingerprint not in tried)


def stopping_reason(state: DocumentAgentState, config: Settings, strategy: Strategy) -> Code | None:
    if not state.remaining_actions or len(state.history) >= config.agent_max_refinement_rounds:
        return "budget"
    window = state.history[-config.agent_max_no_improvement_rounds:]
    if strategy.adaptive_stop and len(window) == config.agent_max_no_improvement_rounds and all(
        r.resulting_quality <= r.previous_quality for r in window
    ):
        return "stagnation"
    return None
