"""Head-to-head GPU benchmark for the machine-optimized OCR pipeline on 60 labelled docs.

Compares `ppocrv5_mobile` (cascade off vs auto), `ppocrv6_small`, and `ppocrv6_medium`, each in a
clean child process so GPU arenas and caches do not interfere. Writes results to
`benchmarks/results/ocr-machine-opt-gpu.json`.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from app.config import REPO_ROOT

DEFAULT_CONFIGS: tuple[tuple[str, str, str], ...] = (
    ("ppocrv5_mobile", "fp16", "off"),
    ("ppocrv5_mobile", "fp16", "auto"),
    ("ppocrv6_small", "fp16", "off"),
    ("ppocrv6_medium", "fp16", "off"),
)


def _run_worker(engine: str, precision: str, cascade: str, out_file: Path) -> None:
    from app.ocr import loaded_ocr_device, loaded_ocr_precision
    from scripts.reading_benchmark.runs import read_with_ocr
    from scripts.reading_benchmark.samples import labelled_documents

    docs = labelled_documents()
    res = read_with_ocr(docs)
    total_s = round(sum(r["seconds"] for r in res["documents"]), 2)
    terbaca = sum(r["outcomes"].get("terbaca", 0) for r in res["documents"])
    total_vals = sum(sum(r["outcomes"].values()) for r in res["documents"])
    by_kind: dict[str, dict[str, Any]] = {}
    for kind in ("ktp", "kk", "sertifikat"):
        sub = [r for r in res["documents"] if r["kind"] == kind]
        by_kind[kind] = {
            "documents": len(sub),
            "seconds": round(sum(r["seconds"] for r in sub), 2),
            "ms_per_doc": round(1000.0 * sum(r["seconds"] for r in sub) / max(len(sub), 1)),
            "terbaca": sum(r["outcomes"].get("terbaca", 0) for r in sub),
            "values": sum(sum(r["outcomes"].values()) for r in sub),
        }
    missed = [
        {"doc": r["name"], "kind": r["kind"], "field": v["field"], "expected": v["expected"]}
        for r in res["documents"]
        for v in r.get("values", [])
        if v["outcome"] != "terbaca"
    ]
    summary = {
        "engine": engine,
        "precision": loaded_ocr_precision(),
        "cascade_rec": cascade,
        "device": loaded_ocr_device(),
        "warmup_seconds": res["warmup_seconds"],
        "seconds_total": total_s,
        "ms_per_document": round(1000.0 * total_s / max(len(docs), 1)),
        "terbaca": terbaca,
        "values": total_vals,
        "by_kind": by_kind,
        "missed": missed,
    }
    out_file.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print(
        f"{engine} (prec={summary['precision']}, cascade={cascade}): "
        f"{total_s:.2f}s ({summary['ms_per_document']} ms/doc), "
        f"terbaca={terbaca}/{total_vals}, missed={len(missed)}",
        flush=True,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmark machine-optimized GPU OCR on 60 labelled docs.")
    parser.add_argument("--worker", nargs=4, metavar=("ENGINE", "PRECISION", "CASCADE", "OUT_FILE"))
    parser.add_argument(
        "--output",
        type=Path,
        default=REPO_ROOT / "benchmarks" / "results" / "ocr-machine-opt-gpu.json",
    )
    args = parser.parse_args()

    if args.worker:
        engine, precision, cascade, out_file = args.worker
        _run_worker(engine, precision, cascade, Path(out_file))
        return

    runs: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory() as td:
        for engine, precision, cascade in DEFAULT_CONFIGS:
            out_f = Path(td) / f"{engine}_{precision}_{cascade}.json"
            env = dict(os.environ)
            env["OCR_ENGINE"] = engine
            env["OCR_DEVICE"] = "gpu"
            env["OCR_PRECISION"] = precision
            env["OCR_CASCADE_REC"] = cascade
            subprocess.run(
                [sys.executable, "-m", "scripts.benchmark_ocr_machine", "--worker", engine, precision, cascade, str(out_f)],
                env=env,
                check=True,
            )
            runs.append(json.loads(out_f.read_text(encoding="utf-8")))

    payload = {"suite": "ocr-machine-opt-gpu", "documents": 60, "runs": runs}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Saved: {args.output}")


if __name__ == "__main__":
    main()
