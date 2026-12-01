"""Compare OCR engines and backends on the same 56 degraded certificate scans.

Usage:
    .\\.venv\\Scripts\\python.exe -m scripts.compare_ocr_engines [--only ppocrv6_small:onnxruntime ...]

Each engine is loaded once per process, so every configuration runs the certificate benchmark
(`scripts.evaluate_certificate_schemas`) in its own subprocess with OCR_ENGINE and OCR_BACKEND set.
Only the scan half differs between configurations; the digital half never touches OCR. The result
holds counts and timings only.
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
from app.ocr_engines import ENGINES, is_installed
from app.ocr_runtime import onnx_available

DEFAULT_CONFIGS = ("ppocrv5_mobile:paddle", "ppocrv5_mobile:onnxruntime", "ppocrv6_small:onnxruntime", "ppocrv6_medium:onnxruntime")
KEPT = ("samples", "fields", "benar_otomatis", "benar_tapi_review", "salah_lolos", "salah_masuk_review", "docs_ready", "docs_needs_review",
        "avg_processing_s", "max_processing_s", "batch_wall_seconds")


def _skip_reason(engine_key: str, backend: str) -> str | None:
    engine = ENGINES.get(engine_key)
    if engine is None:
        return "mesin tidak dikenal"
    if not is_installed(engine):
        return "berkas model belum ada"
    if backend == "onnxruntime" and not onnx_available(engine):
        return "berkas inference.onnx belum ada"
    return None


def run_config(engine_key: str, backend: str) -> dict[str, Any]:
    reason = _skip_reason(engine_key, backend)
    if reason:
        return {"engine": engine_key, "backend": backend, "skipped": reason}
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "result.json"
        env = {**os.environ, "OCR_ENGINE": engine_key, "OCR_BACKEND": backend}
        done = subprocess.run(
            [sys.executable, "-m", "scripts.evaluate_certificate_schemas", "--output", str(out)],
            cwd=REPO_ROOT, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        if done.returncode != 0 or not out.is_file():
            return {"engine": engine_key, "backend": backend, "failed": done.stderr.strip().splitlines()[-1:] or ["tanpa pesan"]}
        result = json.loads(out.read_text(encoding="utf-8"))
    scan = result["summary"]["scan"]
    return {
        "engine": engine_key,
        "backend": backend,
        **{key: scan[key] for key in KEPT},
        "silent_wrong_fields": {k: v for k, v in result["silent_wrong_fields"].items() if k.startswith("scan:")},
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Bandingkan mesin OCR pada pindaian sertifikat yang sama.")
    parser.add_argument("--only", nargs="*", default=list(DEFAULT_CONFIGS), help="Daftar mesin:backend yang dijalankan.")
    parser.add_argument("--output", default="benchmarks/results/ocr-engines.json")
    args = parser.parse_args()

    rows = []
    for config in args.only:
        engine_key, _, backend = config.partition(":")
        row = run_config(engine_key, backend or "auto")
        rows.append(row)
        print(json.dumps(row, ensure_ascii=False), flush=True)

    out = REPO_ROOT / args.output
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"suite": "ocr-engines", "source": "56 pindaian sertifikat sintetis, 150 DPI, diputar, diburamkan, JPEG", "runs": rows}, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
