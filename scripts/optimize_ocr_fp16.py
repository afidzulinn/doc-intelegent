"""Convert installed PP-OCRv5 / PP-OCRv6 ONNX models to gated mixed-precision FP16 for GPU Tensor Cores.

Usage:
    .\\.venv\\Scripts\\python.exe -m scripts.optimize_ocr_fp16 [--force]

Keeps original FP32 `inference.onnx` untouched and writes `inference_fp16.onnx` beside it
only when GPU numerical parity checks pass (zero NaN/Inf, cosine >= 0.995, argmax >= 0.985).
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from app.config import REPO_ROOT
from app.ocr_engines import ENGINES, model_path
from app.ocr_fp16 import FP32_FILENAME, convert_and_gate_model


def main() -> None:
    parser = argparse.ArgumentParser(description="Konversi model ONNX PP-OCRv5/v6 ke mixed-precision FP16 dengan uji paritas GPU.")
    parser.add_argument("--force", action="store_true", help="Konversi ulang meski inference_fp16.onnx sudah ada.")
    parser.add_argument("--output", default="benchmarks/results/ocr-fp16-parity.json")
    args = parser.parse_args()

    unique_models: list[str] = []
    for engine in ENGINES.values():
        if engine.kind != "paddle":
            continue
        for name in engine.models:
            if name not in unique_models and (model_path(name) / FP32_FILENAME).is_file():
                unique_models.append(name)

    reports = []
    for name in unique_models:
        mdir = model_path(name)
        rep = convert_and_gate_model(mdir, force=args.force)
        reports.append(rep.to_dict())
        status = "PASS" if rep.passed else f"FAIL ({rep.reason})"
        print(
            f"[{status}] {rep.model_name} ({rep.strategy}, casts={rep.cast_nodes}): "
            f"{rep.fp32_mb:.1f} MB -> {rep.fp16_mb:.1f} MB | "
            f"{rep.fp32_ms:.2f} ms -> {rep.fp16_ms:.2f} ms ({rep.kernel_speedup:.2f}x) | "
            f"cos={rep.cosine_similarity:.6f} argmax={rep.argmax_match_rate}"
        )

    out_path = Path(args.output)
    if not out_path.is_absolute():
        out_path = REPO_ROOT / out_path
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps({"models": reports}, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Saved report -> {out_path}")


if __name__ == "__main__":
    main()
