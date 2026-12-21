"""Level 2: layout regions, scored per class.

A predicted region is a true positive when it overlaps a ground-truth region of the same class and
page with IoU >= 0.5, one to one. Average precision needs a score on every predicted region of the
class; without scores mAP is N/A. A class the predictor declares it never produces is NOT_EVALUATED,
so a missing detector is not reported as a measured recall of 0.
"""

from __future__ import annotations

from scripts.evaluation.geometry import greedy_match, iou
from scripts.evaluation.records import Metric, not_evaluated, proportion, value

LEVEL = "L2 layout detection"
CLASSES = ("header", "identity_table", "relationship_table", "footer", "signature", "qr_code")
MATCH_IOU = 0.5
COCO_THRESHOLDS = tuple(round(0.5 + 0.05 * k, 2) for k in range(10))


def _regions(doc: dict, cls: str) -> list[dict]:
    return [r for r in doc.get("regions", []) if r["class"] == cls]


def _match(truth: list[dict], pred: list[dict], threshold: float) -> list[tuple[int, int, float]]:
    return greedy_match(truth, pred, lambda t, p: iou(t["bbox"], p["bbox"]) if t["page"] == p["page"] else 0.0, threshold)


def average_precision(pairs: list[tuple[list[dict], list[dict]]], threshold: float) -> float | None:
    """COCO 101-point interpolated AP over documents. None without scores or without ground truth."""
    total = sum(len(t) for t, _ in pairs)
    preds = [(p["score"], d, p) for d, (_, ps) in enumerate(pairs) for p in ps]
    if not total or any(score is None for score, _, _ in preds):
        return None
    preds.sort(key=lambda x: -x[0])
    used: list[set[int]] = [set() for _ in pairs]
    tp, fp, points = 0, 0, []
    for _, d, p in preds:
        best, best_i = 0.0, None
        for i, t in enumerate(pairs[d][0]):
            if i in used[d] or t["page"] != p["page"]:
                continue
            o = iou(t["bbox"], p["bbox"])
            if o > best:
                best, best_i = o, i
        if best_i is not None and best >= threshold:
            used[d].add(best_i)
            tp += 1
        else:
            fp += 1
        points.append((tp / total, tp / (tp + fp)))
    ap = 0.0
    for k in range(101):
        r = k / 100
        ap += max((p for rec, p in points if rec >= r), default=0.0)
    return ap / 101


def metrics(docs: list[tuple[dict, dict]], breakdown: str = "all") -> list[Metric]:
    out: list[Metric] = []
    n = len(docs)
    maps50, maps = [], []
    for cls in CLASSES:
        if not any(_regions(t, cls) for t, _ in docs):
            out.append(not_evaluated(f"layout_{cls}_f1", LEVEL, "region F1 at IoU 0.5", "no ground-truth regions of this class"))
            continue
        if any(cls not in p.get("region_classes", ()) for _, p in docs):
            out.append(not_evaluated(f"layout_{cls}_f1", LEVEL, "region F1 at IoU 0.5",
                                     "the predictor does not produce this region class"))
            continue
        tp = fp = fn = 0
        ious, per_doc = [], []
        for truth, pred in docs:
            t, p = _regions(truth, cls), _regions(pred, cls)
            m = _match(t, p, MATCH_IOU)
            tp, fp, fn = tp + len(m), fp + len(p) - len(m), fn + len(t) - len(m)
            ious += [s for _, _, s in m]
            per_doc.append((len(m), len(t), len(p)))
        out += [
            proportion(f"layout_{cls}_precision", LEVEL, "matched predicted regions / predicted regions (IoU >= 0.5)",
                       tp, tp + fp, n, unit="region", clusters=[(a, c) for a, _, c in per_doc], breakdown=breakdown),
            proportion(f"layout_{cls}_recall", LEVEL, "region detection recall = matched ground-truth regions / ground-truth regions",
                       tp, tp + fn, n, unit="region", clusters=[(a, b) for a, b, _ in per_doc], breakdown=breakdown),
            proportion(f"layout_{cls}_f1", LEVEL, "2 TP / (2 TP + FP + FN)", 2 * tp, 2 * tp + fp + fn, n, unit="region",
                       clusters=[(2 * a, a + b + c) for a, b, c in per_doc], breakdown=breakdown),
            proportion(f"layout_{cls}_missing_rate", LEVEL, "unmatched ground-truth regions / ground-truth regions",
                       fn, tp + fn, n, unit="region", breakdown=breakdown),
            proportion(f"layout_{cls}_false_rate", LEVEL, "unmatched predicted regions / predicted regions",
                       fp, tp + fp, n, unit="region", breakdown=breakdown),
            value(f"layout_{cls}_mean_iou", LEVEL, "mean IoU of matched region pairs", sum(ious) / len(ious) if ious else None,
                  n, unit="region", breakdown=breakdown),
        ]
        pairs = [(_regions(t, cls), _regions(p, cls)) for t, p in docs]
        ap50 = average_precision(pairs, 0.5)
        aps = [average_precision(pairs, th) for th in COCO_THRESHOLDS]
        maps50.append(ap50)
        known = [a for a in aps if a is not None]
        maps.append(sum(known) / len(known) if len(known) == len(aps) else None)
    for name, values, definition in (("layout_map_50", maps50, "mean over classes of AP at IoU 0.50"),
                                     ("layout_map_50_95", maps, "mean over classes of AP averaged over IoU 0.50:0.05:0.95")):
        known = [v for v in values if v is not None]
        if not values or len(known) < len(values):
            out.append(not_evaluated(name, LEVEL, definition, "prediction scores or region annotations unavailable"))
        else:
            out.append(value(name, LEVEL, definition, sum(known) / len(known), n, unit="region", breakdown=breakdown))
    return out
