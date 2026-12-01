"""Head-to-head GPU benchmark comparing FP32 vs gated FP16 across PP-OCRv5 and PP-OCRv6 on 60 labelled docs.

Usage:
    .\\.venv\\Scripts\\python.exe -m scripts.benchmark_ocr_fp16

Each (engine, precision) pair runs in a fresh child process so GPU arenas and caches do not interfere.
Results are written to benchmarks/results/ocr-fp16-vs-fp32.json.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from app.config import REPO_ROOT

DEFAULT_ENGINES = ("ppocrv5_mobile", "ppocrv6_small", "ppocrv6_medium")


def _worker(engine: str, precision: str, out_file: Path) -> None:
    from app.ocr import loaded_ocr_device, loaded_ocr_precision
    from scripts.reading_benchmark.runs import read_with_ocr
    from scripts.reading_benchmark.samples import labelled_documents

    docs = labelled_documents()
    result = read_with_ocr(docs)
    total_s = round(sum(r["seconds"] for r in result["documents"]), 2)
    terbaca = sum(r["outcomes"].get("terbaca", 0) for r in result["documents"])
    total_vals = sum(sum(r["outcomes"].values()) for r in result["documents"])
    by_kind: dict[str, dict[str, Any]] = {}
    for kind in ("ktp", "kk", "sertifikat"):
        sub = [r for r in result["documents"] if r["kind"] == kind]
        by_kind[kind] = {
            "documents": len(sub),
            "seconds": round(sum(r["seconds"] for r in sub), 2),
            "ms_per_doc": round(1000.0 * sum(r["seconds"] for r in sub) / max(len(sub), 1)),
            "terbaca": sum(r["outcomes"].get("terbaca", 0) for r in sub),
            "values": sum(sum(r["outcomes"].values()) for r in sub),
        }

    summary = {
        "engine": engine,
        "requested_precision": precision,
        "loaded_precision": loaded_ocr_precision(),
        "loaded_device": loaded_ocr_device(),
        "warmup_seconds": result["warmup_seconds"],
        "seconds_total": total_s,
        "ms_per_document": round(1000.0 * total_s / max(len(docs), 1)),
        "terbaca": terbaca,
        "values": total_vals,
        "by_kind": by_kind,
    }
    out_file.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmark head-to-head FP32 vs FP16 pada 60 dokumen di GPU.")
    parser.add_argument("--engines", nargs="+", default=list(DEFAULT_ENGINES))
    parser.add_argument("--output", default="benchmarks/results/ocr-fp16-vs-fp32.json")
    parser.add_argument("--_worker", nargs=3, default=None, help=argparse.SUPPRESS)
    args = parser.parse_args()

    if args._worker:
        eng, prec, out_p = args._worker
        _worker(eng, prec, Path(out_p))
        return

    out_path = Path(args.output)
    if not out_path.is_absolute():
        out_path = REPO_ROOT / out_path
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_file = out_path.with_suffix(".tmp.json")

    rows: list[dict[str, Any]] = []
    for engine in args.engines:
        pair: dict[str, dict[str, Any]] = {}
        for precision in ("fp32", "fp16"):
            env = {
                **os.environ,
                "OCR_ENGINE": engine,
                "OCR_BACKEND": "onnxruntime",
                "OCR_DEVICE": "gpu",
                "OCR_PRECISION": precision,
            }
            subprocess.run(
                [sys.executable, "-m", "scripts.benchmark_ocr_fp16", "--_worker", engine, precision, str(tmp_file)],
                env=env,
                check=True,
            )
            row = json.loads(tmp_file.read_text(encoding="utf-8"))
            pair[precision] = row
            rows.append(row)
            print(
                f"{engine:16s} | {row['loaded_precision']:4s} | {row['seconds_total']:5.2f} s "
                f"({row['ms_per_document']:4d} ms/dok) | {row['terbaca']}/{row['values']} terbaca"
            )
        t32 = pair["fp32"]["seconds_total"]
        t16 = pair["fp16"]["seconds_total"]
        gain = (t32 - t16) / max(t32, 1e-6) * 100.0
        delta_acc = pair["fp16"]["terbaca"] - pair["fp32"]["terbaca"]
        print(f"  => {engine}: {t32:.2f} s -> {t16:.2f} s ({t32 / max(t16, 1e-6):.2f}x, {gain:+.1f}%), delta akurasi {delta_acc:+d} nilai")

    tmp_file.unlink(missing_ok=True)
    out_path.write_text(json.dumps({"suite": "ocr-fp16-vs-fp32-gpu", "documents": 60, "runs": rows}, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Saved -> {out_path}")


if __name__ == "__main__":
    main()
