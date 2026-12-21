"""Document intelligence evaluation: build the fictional KK dataset, run configurations, write a report.

  python scripts/evaluate_document_intelligence.py build [--variants digital scan photo] [--relock]
  python scripts/evaluate_document_intelligence.py run --split test --variants digital --configs A,B,D,E,F --workers 1,2

Every configuration predicts all documents first; ground truth is read only afterwards. Results on
this dataset are synthetic-data results and never real-world accuracy. Configurations C and H, and G
without --qwen, are reported as NOT_EVALUATED with the reason.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import psutil

from scripts.evaluation import EVALUATION_VERSION
from scripts.evaluation import dataset as D
from scripts.evaluation import entities as E
from scripts.evaluation import fields as F
from scripts.evaluation import layout as LAY
from scripts.evaluation import performance as P
from scripts.evaluation import predict as R
from scripts.evaluation import report as REP
from scripts.evaluation import risk as K
from scripts.evaluation import tables as TB
from scripts.evaluation import text as T
from scripts.evaluation.records import BOOTSTRAP_REPS, BOOTSTRAP_SEED, TARGETS, Metric, judge_targets, not_evaluated, value

DATA = ROOT / "datasets" / "kk"
STRUCTURED = ("D", "E", "F", "G")
HEADLINE = ("char_error_rate_raw", "field_exact_match", "member_count_accuracy", "linking_f1", "member_exact_match",
            "document_exact_match", "human_review_rate")
BREAKDOWNS = ("input_source", "document_quality", "template_version", "member_bucket", "scenario")
ERROR_COLUMNS = ("document_id", "scope", "owner", "field", "cause", "truth", "pred", "status", "source")


def member_bucket(n: int) -> str:
    return "1" if n <= 1 else "2-3" if n <= 3 else "4-6" if n <= 6 else "7-10"


def load(split: str, variants: list[str], limit: int | None) -> tuple[dict, list[dict]]:
    manifest = json.loads((DATA / "metadata" / "dataset_manifest.json").read_text(encoding="utf-8"))
    ids = set(json.loads((DATA / "splits" / f"{split}.json").read_text(encoding="utf-8")))
    docs = sorted((d for d in manifest["documents"] if d["document_id"] in ids and d["variant"] in variants),
                  key=lambda d: d["document_id"])
    for d in docs:  # reproducibility: the files must be the ones the manifest names
        if D.sha256((DATA / d["file"]).read_bytes()) != d["sha256_file"] or \
                D.sha256((DATA / d["ground_truth"]).read_bytes()) != d["sha256_ground_truth"]:
            raise SystemExit(f"{d['document_id']}: file or ground truth differs from the manifest; rebuild the dataset")
    return manifest, docs[:limit] if limit else docs


def predict_all(docs: list[dict], configuration: str, qwen: bool) -> tuple[list[dict], float, R.Sampler]:
    preds = []
    with R.Sampler() as sampler:
        start = time.perf_counter()
        for d in docs:
            raw = (DATA / d["file"]).read_bytes()
            preds.append(R.predict(raw, Path(d["file"]).suffix, configuration, d["document_id"], qwen_ready=qwen))
        wall = time.perf_counter() - start
    return preds, wall, sampler


def _one(job: tuple[str, str, str]) -> tuple[float, bool]:
    path, document_id, configuration = job
    start = time.perf_counter()
    pred = R.predict(Path(path).read_bytes(), Path(path).suffix, configuration, document_id)
    return time.perf_counter() - start, pred["failed"]


def scaling(docs: list[dict], configuration: str, workers: list[int]) -> list[dict]:
    """Same documents through a pool of 1, 2, ... processes. Each pool starts cold, so all runs pay the same start-up."""
    runs: dict[int, dict[str, Any]] = {}
    for count in workers:
        jobs = [(str(DATA / d["file"]), d["document_id"], configuration) for d in docs]
        peak, start = 0, time.perf_counter()
        with ProcessPoolExecutor(max_workers=count) as pool:
            futures = [pool.submit(_one, job) for job in jobs]
            while not all(f.done() for f in futures):
                rss = 0
                for child in psutil.Process().children(recursive=True):
                    try:
                        rss += child.memory_info().rss
                    except psutil.Error:
                        pass
                peak = max(peak, rss)
                time.sleep(0.2)
            results, crashes = [], 0
            for f in futures:
                try:
                    results.append(f.result())
                except BrokenProcessPool:  # a killed worker; out of memory is the usual cause, not confirmed here
                    crashes += 1
        wall = time.perf_counter() - start
        runs[count] = {"wall": wall, "documents": len(jobs), "failed": sum(r[1] for r in results) + crashes,
                       "p95_s": P.percentile([r[0] for r in results], 0.95), "peak_rss_mb": peak / 1024**2,
                       "worker_process_crashes": crashes, "configuration": configuration}
    return P.scaling_rows(runs.get(1, {}).get("wall"), runs)


def evaluate(ids: list[str], truths: dict, preds: dict, structured: bool, label: str = "all") -> tuple[dict, dict]:
    """Every metric of one configuration on the given documents, and the detail rows behind them."""
    groups: dict[str, list[Metric]] = {"L1 text": T.metrics([T.document_text(truths[i], preds[i]) for i in ids], label)}
    rows: dict[str, list[dict]] = {"fields": [], "members": [], "documents": [], "links": [], "hallucination": [], "risk": []}
    if not structured:
        return groups, rows
    table_rows, identity = [], [0, 0]
    for i in ids:
        truth, pred = truths[i], preds[i]
        ev = E.evaluate_document(truth, pred)
        table_rows.append(TB.document_tables(truth, pred))
        rows["fields"] += ev["fields"]
        rows["members"] += ev["members"]
        rows["documents"].append(ev["document"])
        rows["links"] += [{"document_id": i, **link} for link in ev["match"]["links"]]
        rows["hallucination"] += K.hallucination_rows(truth, pred, ev["fields"])
        fabricated, total = K.fabricated_identity(pred, ev["fields"])
        identity = [identity[0] + fabricated, identity[1] + total]
    annotated = all(truths[i].get("evidence") for i in ids)
    groups["L2 layout"] = LAY.metrics([(truths[i], preds[i]) for i in ids], label)
    groups["L3 tables"] = TB.metrics(table_rows, label)
    groups["L4 fields"] = F.metrics(rows["fields"], label)
    groups["L5-L8 entities"] = E.metrics(rows["documents"], rows["members"], label)
    groups["Hallucination"] = K.hallucination_metrics(rows["hallucination"], rows["documents"], (identity[0], identity[1]), annotated, label)
    groups["L11 review and risk"], rows["risk"] = K.business_metrics(rows["documents"], label)
    return groups, rows


def flat(groups: dict[str, list[Metric]]) -> dict[str, Metric]:
    """Metrics by name. The Breakdowns group reuses the overall names, so it is left out."""
    return {m.name: m for group, ms in groups.items() if group != "Breakdowns" for m in ms}


def breakdowns(docs: list[dict], truths: dict, preds: dict, structured: bool) -> list[Metric]:
    out = []
    for key in BREAKDOWNS:
        buckets: dict[str, list[str]] = {}
        for d in docs:
            values = d["scenarios"] if key == "scenario" else [member_bucket(d["members"]) if key == "member_bucket" else d[key]]
            for v in values:
                buckets.setdefault(str(v), []).append(d["document_id"])
        for v, ids in sorted(buckets.items()):
            found = flat(evaluate(ids, truths, preds, structured, f"{key}={v}")[0])
            out += [found[name] for name in HEADLINE if name in found]
    return out


def git_version() -> str:
    try:
        head = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=False).stdout.strip()
        dirty = subprocess.run(["git", "status", "--porcelain", "--", "app"], cwd=ROOT, capture_output=True, text=True,
                               check=False).stdout.strip()
        return f"{head}{'+uncommitted app changes' if dirty else ''}"
    except OSError:
        return "unknown"


def cmd_build(args: argparse.Namespace) -> None:
    manifest = D.build(DATA, wanted=tuple(args.variants), relock=args.relock)
    counts: dict[str, int] = {}
    for d in manifest["documents"]:
        counts[d["split"]] = counts.get(d["split"], 0) + 1
    print(f"dataset {manifest['dataset_version']}: {len(manifest['documents'])} documents {counts}")


def cmd_run(args: argparse.Namespace) -> Path:
    manifest, docs = load(args.split, args.variants, args.limit)
    if not docs:
        raise SystemExit("no documents match the split and variants; run build first")
    run_dir = ROOT / args.out / f"run_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"
    ids = [d["document_id"] for d in docs]
    hardware = P.hardware_profile()
    metrics: dict[str, list[Metric]] = {}
    tables: dict[str, list[dict]] = {k: [] for k in ("field_metrics", "member_metrics", "document_metrics", "linking_metrics",
                                                     "recovery_metrics", "performance_metrics", "error_analysis")}
    preds_by: dict[str, dict] = {}
    rows_by: dict[str, dict] = {}
    found_by: dict[str, dict[str, Metric]] = {}
    blocked = {c: R.NOT_RUNNABLE[c] for c in ("C", "H")}
    for configuration in args.configs:
        if configuration in blocked:
            continue
        print(f"[{configuration}] {R.CONFIGURATIONS[configuration]}: {len(docs)} documents", flush=True)
        try:
            preds, wall, sampler = predict_all(docs, configuration, args.qwen)
        except R.Blocked as exc:
            blocked[configuration] = str(exc)
            print(f"[{configuration}] NOT_EVALUATED: {exc}", flush=True)
            continue
        # Ground truth is opened only now, after every prediction of this configuration exists.
        truths = {d["document_id"]: json.loads((DATA / d["ground_truth"]).read_text(encoding="utf-8")) for d in docs}
        by_id = {p["document_id"]: p for p in preds}
        structured = configuration in STRUCTURED
        groups, rows = evaluate(ids, truths, by_id, structured)
        first_s = sum(preds[0]["timings"].values())
        warm, warm_docs = (preds[1:], docs[1:]) if len(preds) > 1 else (preds, docs)
        groups["L10 performance"] = [value(
            f"first_document_seconds[{configuration}]", P.LEVEL, "first document of this configuration in this process, "
            "including imports and model loading (cold only for the first configuration of a run)", first_s, 1)]
        groups["L10 performance"] += P.latency_metrics(
            warm, {d["document_id"]: d["members"] for d in warm_docs}, {d["document_id"]: d["pages"] for d in warm_docs},
            wall - first_s if len(preds) > 1 else wall, configuration, sampler.peak, sampler.cpu)
        groups["Breakdowns"] = breakdowns(docs, truths, by_id, structured)
        for name, ms in groups.items():
            metrics[f"{configuration}: {name}"] = ms
        preds_by[configuration], rows_by[configuration], found_by[configuration] = by_id, rows, flat(groups)
        tables["field_metrics"] += [{"configuration": configuration, **m.as_dict()} for m in groups.get("L4 fields", [])]
        tables["member_metrics"] += [{"configuration": configuration, **r} for r in rows["members"]]
        tables["document_metrics"] += [{"configuration": configuration, **r} for r in rows["documents"]]
        tables["linking_metrics"] += [{"configuration": configuration, **r} for r in rows["links"]]
        tables["performance_metrics"] += [{"kind": "document", "configuration": configuration, "document_id": p["document_id"],
                                           "failed": p["failed"], "error": p["error"], "total_s": sum(p["timings"].values()),
                                           **{f"{k}_s": v for k, v in p["timings"].items()}} for p in preds]
        for r in rows["hallucination"]:
            if r["cause"]:
                row = {"configuration": configuration, **{k: r.get(k) for k in ERROR_COLUMNS}}
                if not args.unmasked:
                    row["truth"], row["pred"] = REP.mask(r["field"], r["truth"]), REP.mask(r["field"], r["pred"])
                tables["error_analysis"].append(row)
        head = found_by[configuration]
        print("   " + ", ".join(f"{n}={REP.fmt(head[n].score) if n in head else 'N/A'}" for n in HEADLINE), flush=True)
    for configuration, reason in blocked.items():
        metrics[f"{configuration}: not evaluated"] = [not_evaluated(
            f"configuration_{configuration}", "Configuration", R.CONFIGURATIONS[configuration], reason)]
    comparisons = [(a, b) for a, b in (("D", "E"), ("E", "F"), ("F", "G")) if a in rows_by and b in rows_by]
    for base, final in comparisons:
        recovery, detail = K.recovery_metrics(rows_by[base]["fields"], rows_by[final]["fields"], preds_by[base],
                                              preds_by[final], base, final)
        metrics[f"Recovery {base}->{final}"] = recovery
        tables["recovery_metrics"] += [{"comparison": f"{base}->{final}", **r} for r in detail]
    primary = next((c for c in ("F", "E", "D") if c in found_by), None)
    scale: list[dict] = []
    if args.workers and primary:
        print(f"[scaling] {primary} with workers {args.workers}", flush=True)
        scale = scaling(docs, primary, args.workers)
        tables["performance_metrics"] += [{"kind": "scaling", **r} for r in scale]
        metrics["Scalability"] = [value(f"speedup[{primary},{r['workers']} workers]", P.LEVEL, "1-worker wall time / "
                                        f"{r['workers']}-worker wall time", r["speedup"], len(docs)) for r in scale] + [
            value(f"parallel_efficiency[{primary},{r['workers']} workers]", P.LEVEL, "speedup / workers",
                  r["parallel_efficiency"], len(docs)) for r in scale]
    targets = judge_targets(found_by[primary] if primary else {})
    config = {"evaluation_version": EVALUATION_VERSION, "generator_version": D.GENERATOR_VERSION, "code_version": git_version(),
              "split": args.split, "variants": args.variants, "configurations": args.configs, "primary_configuration": primary,
              "limit": args.limit, "workers": args.workers, "masked": not args.unmasked, "qwen": args.qwen,
              "thresholds": {"member_row_vertical_iou": E.ROW_IOU, "table_iou": TB.TABLE_IOU, "table_row_vertical_iou": TB.ROW_IOU,
                             "layout_iou": LAY.MATCH_IOU, "review_threshold": R.REVIEW_THRESHOLD},
              "critical_member_fields": list(E.CRITICAL_MEMBER_FIELDS), "critical_header_fields": list(E.CRITICAL_HEADER_FIELDS),
              "bootstrap": {"reps": BOOTSTRAP_REPS, "seed": BOOTSTRAP_SEED}, "targets": {k: list(v) for k, v in TARGETS.items()},
              "hardware": hardware, "not_evaluated": blocked}
    run_manifest = {k: v for k, v in manifest.items() if k != "documents"} | {"split": args.split, "documents": docs}
    REP.write_run(run_dir, config=config, manifest=run_manifest, metrics=metrics, tables=tables, targets=targets,
                  charts=build_charts(found_by, preds_by, rows_by, primary, comparisons, scale, metrics),
                  summary_md=summary(config, run_manifest, found_by, targets, blocked, scale, hardware))
    print(f"report: {(run_dir / 'evaluation_report.html').as_posix()}")
    return run_dir


def _score(found: dict[str, Metric], name: str) -> float | None:
    return found[name].score if name in found else None


def _by(metrics: dict, primary: str, key: str, name: str) -> list[tuple[str, float | None]]:
    return [(m.breakdown.split("=", 1)[1], m.score) for m in metrics.get(f"{primary}: Breakdowns", [])
            if m.breakdown.startswith(f"{key}=") and m.name == name]


def build_charts(found_by, preds_by, rows_by, primary, comparisons, scale, metrics) -> list[str]:
    if not primary:
        return ["<p>No structured configuration ran: no charts.</p>"]
    found, docs = found_by[primary], rows_by[primary]["documents"]
    charts = [
        REP.bars(f"Field exact match per field ({primary})", [(f, _score(found, f"field_exact_match_{f}")) for f in F.REPORTED]),
        REP.bars(f"Member count accuracy by number of members ({primary})", _by(metrics, primary, "member_bucket", "member_count_accuracy")),
        REP.bars(f"Member exact match by number of members ({primary})", _by(metrics, primary, "member_bucket", "member_exact_match")),
        REP.bars(f"Entity linking errors, counts ({primary})", [(name, float(sum(d[key] for d in docs))) for name, key in (
            ("wrong links", "links_wrong"), ("unmatched links", "links_unmatched"), ("row-shift links", "links_row_shift"),
            ("ambiguous links", "links_ambiguous"), ("contaminated members", "contaminated"))], pct=False),
        REP.bars(f"Field exact match by document quality ({primary})", _by(metrics, primary, "document_quality", "field_exact_match")),
    ]
    if comparisons:
        base, final = comparisons[-1]
        names = ("field_exact_match", "member_exact_match", "document_exact_match", "linking_f1")
        charts.append(REP.bars(f"Baseline {base} versus recovered {final}", [], series=[(base, ""), (final, "")],
                               groups=[(n, [_score(found_by[base], n), _score(found_by[final], n)]) for n in names]))
    causes: dict[str, int] = {}
    for r in rows_by[primary]["hallucination"]:
        if r["cause"]:
            causes[r["cause"]] = causes.get(r["cause"], 0) + 1
    charts += [
        REP.histogram(f"End-to-end seconds per document ({primary})", [sum(p["timings"].values()) for p in preds_by[primary].values()]),
        REP.line("Throughput versus workers", [(r["workers"], r["documents_per_minute"]) for r in scale],
                 "workers", "documents per minute", pct_y=False),
        REP.bars("Mean process CPU percent per configuration (100 = one core)",
                 [(c, _score(f, f"average_cpu_percent[{c}]")) for c, f in found_by.items()], pct=False),
        "<p><b>GPU utilization and VRAM</b>: N/A. No NVIDIA GPU was detected on this machine.</p>",
        REP.bars(f"Error categories, counts ({primary})", [(k, float(v)) for k, v in sorted(causes.items())], pct=False),
        REP.line(f"Document error rate versus automation coverage ({primary})",
                 [(r["coverage"], r["risk"]) for r in rows_by[primary]["risk"]], "coverage", "risk"),
    ]
    return charts


def summary(config, manifest, found_by, targets, blocked, scale, hardware) -> str:
    lines = ["# Document intelligence evaluation", "",
             (f"- Data: {manifest['data_kind']}, dataset version `{manifest['dataset_version']}`, split `{config['split']}`, "
              f"{len(manifest['documents'])} documents, variants {', '.join(config['variants'])}."),
             "- These are synthetic-data results. They are not real-world accuracy and do not support a production claim.",
             f"- Code `{config['code_version']}`, evaluation {config['evaluation_version']}, generator {config['generator_version']}.",
             (f"- Hardware: {hardware['cpu_model']}, {hardware['cpu_cores_physical']} cores / {hardware['cpu_cores_logical']} "
              f"threads, {hardware['ram_gb']} GB RAM, {P.device_label(hardware)}."), "",
             "| Configuration | " + " | ".join(HEADLINE) + " |", "|---|" + "---|" * len(HEADLINE)]
    for c, found in found_by.items():
        lines.append(f"| {c} {R.CONFIGURATIONS[c]} | " + " | ".join(REP.fmt(_score(found, n)) for n in HEADLINE) + " |")
    for c, reason in blocked.items():
        lines.append(f"| {c} {R.CONFIGURATIONS[c]} | NOT_EVALUATED: {reason} |" + " |" * (len(HEADLINE) - 1))
    lines += ["", f"## Targets ({config['primary_configuration']})", "",
              "| Metric | Target | Score | 95% CI | Status |", "|---|---|---|---|---|"]
    for t in targets:
        ci = "" if t["ci_low"] is None else f"[{REP.fmt(t['ci_low'])}, {REP.fmt(t['ci_high'])}]"
        lines.append(f"| {t['metric']} | {t['operator']} {t['target']} | {REP.fmt(t['score'])} | {ci} | {t['status']} |")
    if scale:
        lines += ["", "## Scaling", "", "| Workers | Wall s | Docs/min | Speedup | Efficiency | Peak RSS MB | Failed |",
                  "|---|---|---|---|---|---|---|"]
        for r in scale:
            sp = "N/A" if r["speedup"] is None else f"{r['speedup']:.2f}"
            eff = "N/A" if r["parallel_efficiency"] is None else f"{r['parallel_efficiency']:.2f}"
            lines.append(f"| {r['workers']} | {r['wall']:.2f} | {r['documents_per_minute']:.2f} | {sp} | {eff} | "
                         f"{r['peak_rss_mb']:.0f} | {r['failed']} |")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    b = sub.add_parser("build", help="write datasets/kk from the fictional generator")
    b.add_argument("--variants", nargs="+", default=list(D.VARIANTS), choices=list(D.VARIANTS))
    b.add_argument("--relock", action="store_true", help="rewrite the frozen test lock (only on purpose)")
    r = sub.add_parser("run", help="predict, evaluate and write reports/evaluation/run_<timestamp>")
    r.add_argument("--split", default="test", choices=("train", "validation", "test"))
    r.add_argument("--variants", nargs="+", default=["digital"], choices=list(D.VARIANTS))
    r.add_argument("--configs", type=lambda s: s.split(","), default=["A", "B", "D", "E", "F", "G"])
    r.add_argument("--workers", type=lambda s: [int(x) for x in s.split(",")], default=[])
    r.add_argument("--limit", type=int, default=None)
    r.add_argument("--qwen", action="store_true", help="configuration G: the local Qwen3-VL server is reachable")
    r.add_argument("--unmasked", action="store_true", help="write raw values in error_analysis.csv (fictional data only)")
    r.add_argument("--out", default="reports/evaluation")
    args = parser.parse_args(argv)
    (cmd_build if args.command == "build" else cmd_run)(args)


if __name__ == "__main__":
    main()
