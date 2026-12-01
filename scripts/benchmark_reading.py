"""Reading benchmark by sample size: n documents take how long, with which model, and how accurate.

Usage:
    .\\.venv\\Scripts\\python.exe -m scripts.benchmark_reading [--dir dataset/raw_data_sample_1] [--runs teks:ppocrv5_mobile aplikasi:ppocrv5_mobile ...] [--limit 60]

Without --dir the benchmark reads 60 made-up documents that have an answer key
(scripts/reading_benchmark/samples.py), so accuracy is measured.

With --dir it reads every PDF and picture in that folder, one sample per file, in file-name order,
and reports each sample size up to the number of files. Such folders hold real scans: the result
file carries counts and timings only, never a value, a file name or a picture. They have no answer
key, so instead of accuracy the benchmark reports how much each reader agrees with the reference
reader, and what the application did with each file. An optional `kunci-jawaban.csv` in the folder
(columns berkas,nama_data,nilai) adds a real count of values read right.

A run is `mode:model` or `mode:model:limit`. An OCR engine reads on the graphics card when `@gpu`
is added to its key, as in `teks:ppocrv5_mobile@gpu` (see app/ocr_gpu.py for what that needs).
- mode `teks`: the model turns each page into text; a value counts as read when its characters
  appear in that text. Models: an OCR engine key from app.ocr_engines, or a vision reader: `paddleocr_vl` (1.5) or `paddleocr_vl_1_6` (graphics card). Add `+layout` to a
  vision reader to cut pages that hold a table into regions with PP-DocLayoutV3 first.
- mode `aplikasi`: the full ingest path with that OCR engine; a value counts as right when the
  application stored it in the right field, and is reported apart when it was held for a person.

Each run is a separate process because an OCR engine is loaded once per process. Runs already in
the output file are kept unless they are run again. The graphics card must be free for a vision reader.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import secrets
import subprocess
import sys
import tempfile
from datetime import date
from pathlib import Path
from typing import Any

import psutil

from app.config import REPO_ROOT
from scripts.reading_benchmark.agreement import note_agreement
from scripts.reading_benchmark.summary import by_kind, by_sample_size, examples
from scripts.resource_usage.vision import VISION_READERS

DEFAULT_RUNS = (
    "teks:ppocrv5_mobile", "teks:ppocrv6_small", "teks:ppocrv6_medium:30", "teks:paddleocr_vl",
    "aplikasi:ppocrv5_mobile", "aplikasi:ppocrv6_small",
)
REFERENCE = ("teks", "ppocrv5_mobile")  # the reader the others are compared with when there is no answer key
MODES = ("teks", "aplikasi")
LAYOUT_SUFFIX = "+layout"  # a vision reader that gets pages with tables cut into regions by PP-DocLayoutV3
POOL_SOURCE = "60 dokumen buatan berkunci jawaban: 30 KTP dummy yang dirusak, 10 pindaian KK, 20 pindaian sertifikat; urutan tetap dan campur"


def _vision_key(model: str) -> str:
    return model.removesuffix(LAYOUT_SUFFIX)


def _parse(run: str) -> tuple[str, str, int | None]:
    mode, model, *rest = run.split(":")
    if mode not in MODES or (mode == "aplikasi" and _vision_key(model) in VISION_READERS):
        raise SystemExit(f"Run tidak dikenal: {run}")
    return mode, model, int(rest[0]) if rest else None


def _documents(folder: Path | None, limit: int | None) -> list[Any]:
    from scripts.reading_benchmark.folder import folder_documents
    from scripts.reading_benchmark.samples import labelled_documents

    return (folder_documents(folder) if folder else labelled_documents())[:limit]


def _work(mode: str, model: str, limit: int | None, port: int, folder: Path | None, output: Path) -> None:
    """Runs inside the child process: one mode, one model."""
    from app.security import enable_offline_network_guard
    from scripts.reading_benchmark import runs

    documents = _documents(folder, limit)

    def progress(index: int, row: dict[str, Any]) -> None:
        print(f"  {index}/{len(documents)} {row['kind']} {row['seconds']:.1f} s {row['outcomes'] or row['counts']}", flush=True)

    with enable_offline_network_guard():
        if _vision_key(model) in VISION_READERS:
            result = runs.read_with_vision_model(documents, reader=_vision_key(model), port=port, with_layout=model.endswith(LAYOUT_SUFFIX), progress=progress)
        elif mode == "teks":
            result = runs.read_with_ocr(documents, progress)
        else:
            result = runs.read_with_application(documents, progress)
    output.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")


def _run_in_child(mode: str, model: str, limit: int | None, port: int, folder: Path | None, secret: str | None) -> dict[str, Any]:
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "run.json"
        engine, _, device = model.partition("@")
        env = dict(os.environ) if _vision_key(model) in VISION_READERS else {**os.environ, "OCR_ENGINE": engine, "OCR_DEVICE": device or "cpu"}
        if secret:
            env["READING_BENCHMARK_SECRET"] = secret
        command = [sys.executable, "-m", "scripts.benchmark_reading", "--child", mode, model, str(limit or 0), str(out), "--port", str(port)]
        done = subprocess.run(command + (["--dir", str(folder)] if folder else []), cwd=REPO_ROOT, env=env)
        if done.returncode != 0 or not out.is_file():
            return {"failed": f"proses berhenti dengan kode {done.returncode}"}
        return json.loads(out.read_text(encoding="utf-8"))


def _summarised(mode: str, key: str, result: dict[str, Any]) -> dict[str, Any]:
    if "failed" in result:
        return {"mode": mode, "key": key, **result}
    rows = result.pop("documents")
    return {
        "mode": mode,
        "key": key,
        **result,
        "documents_read": len(rows),
        "by_sample_size": by_sample_size(rows),
        "by_kind": by_kind(rows),
        "examples": examples(rows),
        "per_document": [{k: v for k, v in row.items() if k not in ("values", "marks")} for row in rows],
    }


def _machine() -> dict[str, Any]:
    return {"processor": platform.processor(), "cores": psutil.cpu_count(logical=False), "threads": psutil.cpu_count(), "ram_gb": round(psutil.virtual_memory().total / 2**30, 1)}


def _save(out: Path, source: str, runs: list[dict[str, Any]]) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    report = {"suite": "reading-by-sample-size", "date": date.today().isoformat(), "machine": _machine(), "source": source, "runs": runs}
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")


def _source(folder: Path | None) -> str:
    if folder is None:
        return POOL_SOURCE
    from scripts.reading_benchmark.folder import has_answer_key

    key = "dengan kunci jawaban" if has_answer_key(folder) else "tanpa kunci jawaban"
    return f"{len(_documents(folder, None))} berkas pindaian dari folder {folder.name}, {key}; hanya hitungan dan waktu yang disimpan"


def main() -> None:
    parser = argparse.ArgumentParser(description="Ukur waktu dan ketepatan membaca n dokumen untuk tiap model.")
    parser.add_argument("--dir", default=None, help="Folder pindaian yang diuji. Tanpa ini: 60 dokumen buatan berkunci jawaban.")
    parser.add_argument("--runs", nargs="*", default=list(DEFAULT_RUNS), help="Daftar mode:model[:batas].")
    parser.add_argument("--limit", type=int, default=None, help="Batas jumlah dokumen untuk semua run.")
    parser.add_argument("--port", type=int, default=8095)
    parser.add_argument("--output", default=None)
    parser.add_argument("--child", nargs=4, metavar=("MODE", "MODEL", "LIMIT", "OUT"), help=argparse.SUPPRESS)
    args = parser.parse_args()
    folder = (Path(args.dir) if Path(args.dir).is_absolute() else REPO_ROOT / args.dir) if args.dir else None

    if args.child:
        mode, model, limit, out = args.child
        _work(mode, model, int(limit) or None, args.port, folder, Path(out))
        return

    default_output = f"benchmarks/results/reading-{folder.name}.json" if folder else "benchmarks/results/reading-by-sample-size.json"
    out = Path(args.output or default_output)
    out = out if out.is_absolute() else REPO_ROOT / out
    kept = json.loads(out.read_text(encoding="utf-8"))["runs"] if out.is_file() else []
    secret = secrets.token_hex(32) if folder else None  # lives only for this invocation
    reference_marks: list[list[str]] | None = None
    for run in args.runs:
        mode, model, limit = _parse(run)
        limit = min(filter(None, (limit, args.limit)), default=None)
        print(f"== {mode} / {model}" + (f" / {limit} dokumen" if limit else ""), flush=True)
        result = _run_in_child(mode, model, limit, args.port, folder, secret)
        rows = result.get("documents", [])
        if (mode, model) == REFERENCE:
            reference_marks = [row.get("marks", []) for row in rows]
        elif mode == "teks" and reference_marks is not None:
            note_agreement(rows, reference_marks)
        row = _summarised(mode, model, result)
        kept = [r for r in kept if (r["mode"], r["key"]) != (mode, model)] + [row]
        _save(out, _source(folder), kept)
        for line in row.get("by_sample_size", [{"failed": row.get("failed")}]):
            print(json.dumps(line, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
