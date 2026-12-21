"""Unsupported values and error causes, agentic recovery (level 9) and review risk (level 11).

Error causes for a wrong or unexpected value, first rule that applies:
  missing                 ground truth populated, nothing predicted
  spurious                ground truth empty, a value predicted
  entity_attribution      the value belongs to another member (row geometry or value)
  missing_evidence        a value without an evidence box
  unsupported_generation  the value's characters appear nowhere in the words the reader produced
  incorrect_normalization the words in the ground-truth evidence box spell the printed value, the output does not
  ocr_transcription       otherwise: the reader produced these wrong characters
An OCR misread is therefore not counted as a hallucination.
"""

from __future__ import annotations

from scripts.evaluation.geometry import centre_inside, iou
from scripts.evaluation.records import Metric, not_evaluated, proportion, ratio, value
from scripts.evaluation.text import digits, normalise

HALLUCINATION = "Hallucination and unsupported values"
L9, L11 = "L9 agentic recovery", "L11 human review and business risk"


def _rows_of_words(words: list[dict]) -> list[str]:
    rows: dict[tuple[int, int], list[dict]] = {}
    for w in words:
        rows.setdefault((w["page"], round((w["bbox"][1] + w["bbox"][3]) / 2 / 0.008)), []).append(w)
    return [" ".join(x["text"] for x in sorted(ws, key=lambda x: x["bbox"][0])) for ws in rows.values()]


def _words_in(words: list[dict], ev: dict) -> str:
    return " ".join(w["text"] for w in sorted(words, key=lambda w: w["bbox"][0])
                    if w["page"] == ev["page"] and centre_inside(w["bbox"], ev["bbox"]))


def classify(rec: dict, truth: dict, prediction: dict, rows: list[str]) -> str | None:
    """Cause of a wrong value, or None when the value is correct."""
    if rec["correct"] and not (rec["predicted"] and not rec["populated"]):
        return None
    if rec["populated"] and not rec["predicted"]:
        return "missing"
    if rec["predicted"] and not rec["populated"]:
        return "spurious"
    if rec.get("attributed_elsewhere"):
        return "entity_attribution"
    if not rec.get("evidence"):
        return "missing_evidence"
    got = normalise(rec["pred"])
    in_text = any(got and got in normalise(row) for row in rows) or (
        digits(rec["pred"]) and len(digits(rec["pred"])) >= 4 and any(digits(rec["pred"]) in digits(row) for row in rows))
    if not in_text:
        return "unsupported_generation"
    ev = truth.get("evidence", {}).get(_key(rec))
    if ev and ev.get("printed") and normalise(_words_in(prediction.get("words", []), ev)) == normalise(ev["printed"]):
        return "incorrect_normalization"
    return "ocr_transcription"


def _key(rec: dict) -> str:
    return f"{rec['scope'] if rec['owner'] is None else rec['owner']}.{rec['field']}"


def supported(rec: dict, truth: dict) -> bool | None:
    """Prediction evidence overlaps the annotated evidence of that field. None when not annotated."""
    ev = truth.get("evidence", {}).get(_key(rec))
    if not rec["populated"]:
        return False
    if not ev:
        return None
    mine = rec.get("evidence")
    if not mine:
        return False
    return mine["page"] == ev["page"] and (iou(mine["bbox"], ev["bbox"]) > 0 or centre_inside(mine["bbox"], ev["bbox"]))


def hallucination_rows(truth: dict, prediction: dict, recs: list[dict]) -> list[dict]:
    rows = _rows_of_words(prediction.get("words", []))
    out = []
    for rec in recs:
        cause = classify(rec, truth, prediction, rows)
        out.append({**rec, "cause": cause, "supported": supported(rec, truth) if rec["predicted"] else None,
                    "has_evidence": bool(rec.get("evidence"))})
    return out


def hallucination_metrics(rows: list[dict], docs: list[dict], identity_in_text: tuple[int, int], annotated: bool,
                          breakdown: str = "all") -> list[Metric]:
    n = len(docs)
    predicted = [r for r in rows if r["predicted"]]
    out = []
    if not annotated:
        return [not_evaluated(name, HALLUCINATION, "needs source-evidence annotations", "ground truth has no evidence boxes")
                for name in ("unsupported_value_rate", "hallucinated_entity_rate", "fabricated_digit_rate")]
    by_doc: dict[str, list[dict]] = {}
    for r in predicted:
        by_doc.setdefault(r["document_id"], []).append(r)
    cl = lambda f: [(sum(1 for r in rs if f(r)), len(rs)) for rs in by_doc.values()]
    out.append(proportion("unsupported_value_rate", HALLUCINATION, "predicted values without evidence overlapping the "
                          "annotated evidence of that field / predicted values", sum(1 for r in predicted if not r["supported"]),
                          len(predicted), n, unit="field", clusters=cl(lambda r: not r["supported"]), breakdown=breakdown))
    out.append(proportion("evidence_coverage", HALLUCINATION, "predicted values carrying an evidence box / predicted values",
                          sum(1 for r in predicted if r["has_evidence"]), len(predicted), n, unit="field",
                          clusters=cl(lambda r: r["has_evidence"]), breakdown=breakdown))
    out.append(proportion("incorrect_normalization_rate", HALLUCINATION, "values whose evidence words spell the printed "
                          "value but whose output is wrong / predicted values",
                          sum(1 for r in predicted if r["cause"] == "incorrect_normalization"), len(predicted), n,
                          unit="field", clusters=cl(lambda r: r["cause"] == "incorrect_normalization"), breakdown=breakdown))
    out.append(proportion("unsupported_generation_rate", HALLUCINATION, "values whose characters appear in no word the "
                          "reader produced / predicted values", sum(1 for r in predicted if r["cause"] == "unsupported_generation"),
                          len(predicted), n, unit="field", clusters=cl(lambda r: r["cause"] == "unsupported_generation"),
                          breakdown=breakdown))
    out.append(proportion("hallucinated_entity_rate", HALLUCINATION, "predicted members on no ground-truth table row / "
                          "predicted members", sum(d["false_members"] for d in docs), sum(d["members_predicted"] for d in docs),
                          n, unit="member", clusters=[(d["false_members"], d["members_predicted"]) for d in docs],
                          breakdown=breakdown))
    out.append(proportion("fabricated_digit_rate", HALLUCINATION, "predicted NIK or Nomor KK whose digits occur in no "
                          "line the reader produced / predicted NIK and Nomor KK", identity_in_text[0], identity_in_text[1],
                          n, unit="field", breakdown=breakdown))
    return out


def fabricated_identity(prediction: dict, recs: list[dict]) -> tuple[int, int]:
    rows = [digits(r) for r in _rows_of_words(prediction.get("words", []))]
    ids = [r for r in recs if r["predicted"] and r["field"] in ("nik", "nomor_kk")]
    return sum(1 for r in ids if not any(digits(r["pred"]) in row for row in rows)), len(ids)


# ---- level 9: recovery --------------------------------------------------------------------------

def _index(recs: list[dict]) -> dict[tuple, dict]:
    return {(r["document_id"], r["scope"], r["owner"], r["field"]): r for r in recs if r["owner"] is not None or r["scope"] != "member"}


def recovery_metrics(base: list[dict], final: list[dict], base_preds: dict[str, dict], final_preds: dict[str, dict],
                     base_name: str, final_name: str) -> tuple[list[Metric], list[dict]]:
    """Compare two configurations on the same documents. Records are keyed by document, owner and field."""
    a, b = _index(base), _index(final)
    keys = sorted(set(a) & set(b), key=str)
    docs = sorted({k[0] for k in keys})
    n = len(docs)
    tag = f"{base_name}->{final_name}"
    targeted_by_doc = {d: set((final_preds.get(d, {}).get("recovery") or {}).get("targeted") or ()) for d in docs}
    rows = []
    for k in keys:
        rows.append({"document_id": k[0], "owner": k[2] or k[1], "field": k[3], "targeted": k[3] in targeted_by_doc[k[0]],
                     "before_correct": a[k]["correct"], "after_correct": b[k]["correct"],
                     "changed": a[k]["pred"] != b[k]["pred"], "populated": a[k]["populated"]})
    pop = [r for r in rows if r["populated"]]
    err_a = ratio(sum(not r["before_correct"] for r in pop), len(pop))
    err_b = ratio(sum(not r["after_correct"] for r in pop), len(pop))
    tgt = [r for r in rows if r["targeted"]]
    bad = [r for r in tgt if not r["before_correct"]]
    good = [r for r in tgt if r["before_correct"]]
    retries = [(final_preds.get(d, {}).get("recovery") or {}).get("retries", 0) for d in docs]
    vlm = [(final_preds.get(d, {}).get("recovery") or {}).get("vlm_calls", 0) for d in docs]
    secs = lambda preds: [sum((preds.get(d, {}).get("timings") or {}).values()) for d in docs]
    changed = [r for r in rows if r["changed"]]
    out = [
        value(f"initial_field_accuracy[{tag}]", L9, f"field exact match of {base_name}", None if err_a is None else 1 - err_a, n),
        value(f"final_field_accuracy[{tag}]", L9, f"field exact match of {final_name}", None if err_b is None else 1 - err_b, n),
        value(f"absolute_accuracy_improvement[{tag}]", L9, "final - initial field accuracy",
              None if err_a is None or err_b is None else err_a - err_b, n),
        value(f"relative_error_reduction[{tag}]", L9, "(initial error rate - final error rate) / initial error rate",
              None if not err_a or err_b is None else (err_a - err_b) / err_a, n),
        proportion(f"recovery_success_rate[{tag}]", L9, "targeted fields wrong before and right after / targeted fields "
                   "wrong before", sum(r["after_correct"] for r in bad), len(bad), n, unit="field"),
        proportion(f"recovery_failure_rate[{tag}]", L9, "targeted fields wrong before and still wrong after / targeted "
                   "fields wrong before", sum(not r["after_correct"] for r in bad), len(bad), n, unit="field"),
        proportion(f"unnecessary_retry_rate[{tag}]", L9, "targeted fields already right before / targeted fields",
                   len(good), len(tgt), n, unit="field"),
        proportion(f"correct_to_incorrect_regression_rate[{tag}]", L9, "targeted fields right before and wrong after / "
                   "targeted fields right before", sum(not r["after_correct"] for r in good), len(good), n, unit="field"),
        proportion(f"destructive_correction_rate[{tag}]", HALLUCINATION, "fields right before and wrong after / fields "
                   "the recovery changed", sum(r["before_correct"] and not r["after_correct"] for r in changed), len(changed),
                   n, unit="field"),
        value(f"average_retries_per_document[{tag}]", L9, "recovery attempts / documents", sum(retries) / n if n else None, n),
        value(f"average_retries_per_field[{tag}]", L9, "recovery attempts / targeted fields",
              sum(retries) / len(tgt) if tgt else None, n),
        proportion(f"vlm_invocation_rate[{tag}]", L9, "documents with at least one VLM call / documents",
                   sum(1 for v in vlm if v), n, n),
        value(f"additional_latency_seconds[{tag}]", L9, f"mean seconds per document of {final_name} minus {base_name}",
              (sum(secs(final_preds)) - sum(secs(base_preds))) / n if n else None, n),
        not_evaluated(f"additional_gpu_memory[{tag}]", L9, "extra peak VRAM", "no GPU in this run"),
        not_evaluated(f"additional_inference_cost[{tag}]", L9, "extra cost per document", "no cost inputs configured"),
    ]
    return out, rows


# ---- level 11: review and business risk ---------------------------------------------------------

def business_metrics(docs: list[dict], breakdown: str = "all") -> tuple[list[Metric], list[dict]]:
    n = len(docs)
    if not n:
        return [], []
    auto = [d for d in docs if d["status"] == "ready" and not d["failed"]]
    review = [d for d in docs if d not in auto]
    correct = [d for d in docs if d["document_exact"]]
    out = [
        proportion("straight_through_processing", L11, "documents accepted without review / eligible submitted documents "
                   "(failed documents stay in the denominator)", len(auto), n, n, breakdown=breakdown),
        proportion("human_review_rate", L11, "documents routed to review or failed / eligible submitted documents",
                   len(review), n, n, breakdown=breakdown),
        proportion("false_acceptance_rate", L11, "auto-accepted documents with any wrong value / auto-accepted documents",
                   sum(not d["document_exact"] for d in auto), len(auto), n, breakdown=breakdown),
        proportion("critical_false_acceptance_rate", L11, "auto-accepted documents with a critical error / auto-accepted "
                   "documents", sum(not d["critical_document_exact"] for d in auto), len(auto), n, breakdown=breakdown),
        proportion("false_rejection_rate", L11, "fully correct documents sent to review / fully correct documents",
                   sum(1 for d in correct if d in review), len(correct), n, breakdown=breakdown),
        value("incorrect_documents_routed_to_review", L11, "count", sum(1 for d in review if not d["document_exact"]), n,
              breakdown=breakdown),
        value("correct_documents_routed_to_review", L11, "count of fully correct documents sent to review",
              sum(1 for d in review if d["document_exact"]), n, breakdown=breakdown),
        value("review_queue_size", L11, "documents waiting for review at the end of the run", len(review), n, breakdown=breakdown),
        value("critical_errors_per_1000_documents", L11, "wrong critical values (NIK, name, birth date, relationship, "
              "Nomor KK) x 1000 / documents, before review", 1000 * sum(d["critical_errors"] for d in docs) / n, n,
              breakdown=breakdown),
        value("released_critical_errors_per_1000_documents", L11, "wrong critical values in auto-accepted documents x 1000 "
              "/ documents", 1000 * sum(d["critical_errors"] for d in auto) / n, n, breakdown=breakdown),
    ]
    for name in ("average_human_correction_time", "average_corrections_per_document", "average_review_time_per_member",
                 "review_completion_time"):
        out.append(not_evaluated(name, L11, name.replace("_", " "), "needs timed human review logs; none in this run"))
    return out, risk_coverage(docs)


def risk_coverage(docs: list[dict]) -> list[dict]:
    """Coverage and risk if documents with confidence >= t were accepted, for every observed t."""
    scored = [d for d in docs if d.get("confidence") is not None]
    if not scored:
        return []
    out = []
    for t in sorted({d["confidence"] for d in scored} | {0.0, 1.01}):
        accepted = [d for d in scored if d["confidence"] >= t]
        out.append({"threshold": round(t, 4), "coverage": len(accepted) / len(scored),
                    "risk": ratio(sum(not d["document_exact"] for d in accepted), len(accepted)),
                    "critical_risk": ratio(sum(not d["critical_document_exact"] for d in accepted), len(accepted)),
                    "accepted": len(accepted), "documents": len(scored)})
    return out
