"""OCR and family-card (KK) comparisons on synthetic documents, plus the throwaway benchmark database.

Usage:
    .\.venv\Scripts\python.exe -m scripts.benchmark ocr|kk [--split test] [--docling] [--output path]

`benchmark_db()` is shared by the other evaluation scripts: a private PostgreSQL in a temporary
folder under benchmarks/, migrated and removed again afterwards.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import math
import re
import sys
import tempfile
import time
from importlib.metadata import version
from pathlib import Path
from typing import Any

import fitz
import pgserver

from app.config import REPO_ROOT, settings
from app.db import DatabaseManager
from app.extractors import extract_certificate_fields, extract_kk_members, extract_ktp_fields
from app.ocr import inspect_pdf_page_or_ocr
from app.security import EncryptedFileStore, enable_offline_network_guard
from app.synthetic import generate_blurry_glare_skewed_ktp_image, generate_dense_wrapped_kk_pdf, generate_digital_certificate_pdf

SEEDS = {"calibration": (11, 12), "test": (21, 22, 23)}


def rasterize(raw: bytes, page_limit: int | None = None) -> bytes:
    with fitz.open(stream=raw, filetype="pdf") as source, fitz.open() as scanned:
        for page in list(source)[:page_limit]:
            dest = scanned.new_page(width=page.rect.width, height=page.rect.height)
            dest.insert_image(dest.rect, pixmap=page.get_pixmap(dpi=150))
        return scanned.tobytes(garbage=4, deflate=True)


def field_metrics(rows: list[dict[str, Any]]) -> dict[str, Any]:
    accepted = [row for row in rows if row["accepted"]]
    return {
        "cases": len(rows),
        "exact": sum(row["exact"] for row in rows),
        "automatic": len(accepted),
        "automatic_exact": sum(row["exact"] for row in accepted),
        "automatic_accuracy": sum(row["exact"] for row in accepted) / len(accepted) if accepted else None,
        "review_rate": (len(rows) - len(accepted)) / len(rows),
        "p95_ms": p95([row["ms"] for row in rows]),
    }


def compare_ocr(split: str) -> dict[str, Any]:
    variants = ((False, False), (True, False), (True, True))
    conditions = {
        "bersih": {"blurry": False, "glare": False, "skew_deg": 0},
        "miring_silau": {"blurry": False, "glare": True, "skew_deg": 4},
        "buram_ambigu": {"blurry": True, "ambiguous_nik": True, "skew_deg": 0},
    }
    images = {}
    for seed in SEEDS[split]:
        for condition, distortions in conditions.items():
            raw, truth = generate_blurry_glare_skewed_ktp_image(seed=seed, **distortions)
            images[("nik", condition, seed)] = raw, "image/png", truth["nik"]
        raw, truth = generate_digital_certificate_pdf(seed=seed)
        images[("nomor_sertifikat", "scan_pdf_150dpi", seed)] = (
            rasterize(raw, page_limit=1), "application/pdf", truth["nomor_sertifikat"],
        )

    rows = []
    for preprocessing, crop in variants:
        for (field, condition, seed), (raw, mime, gold) in images.items():
            started = time.perf_counter()
            page = inspect_pdf_page_or_ocr(raw, mime_type=mime, enable_preprocess=preprocessing)
            if field == "nik":
                candidates = extract_ktp_fields(page.words, page_image=page.rendered_image, enable_crop_reocr=crop)
            else:
                candidates = extract_certificate_fields(
                    page.words, page.full_text, page_image=page.rendered_image, enable_crop_reocr=crop,
                )
            candidate = next(c for c in candidates if c.field_name == field)
            rows.append({
                "field": field, "condition": condition, "seed": seed,
                "preprocess": preprocessing, "crop_reocr": crop,
                "accepted": candidate.status == "ditemukan", "exact": candidate.field_value == gold,
                "ms": elapsed(started),
            })
    return {
        "metrics": [
            {
                "preprocess": preprocessing, "crop_reocr": crop, "field": field, "condition": condition,
                **field_metrics([
                    row for row in rows if (
                        row["preprocess"], row["crop_reocr"], row["field"], row["condition"]
                    ) == (preprocessing, crop, field, condition)
                ]),
            }
            for preprocessing, crop in variants
            for field, condition in sorted({(key[0], key[1]) for key in images})
        ],
        "cases": rows,
    }


def docling_converter():
    import torch

    torch.set_num_threads(4)

    from docling.datamodel.accelerator_options import AcceleratorDevice, AcceleratorOptions
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import PdfPipelineOptions
    from docling.document_converter import DocumentConverter, PdfFormatOption

    artifacts = REPO_ROOT / "models" / "docling"
    heron = artifacts / "ds4sd--docling-layout-heron" / "model.safetensors"
    tableformer = artifacts / "ds4sd--docling-models" / "model_artifacts" / "tableformer" / "accurate" / "tm_config.json"
    if not heron.is_file() or not tableformer.is_file():
        raise FileNotFoundError("Jalankan scripts/prepare_models.py --only docling terlebih dahulu")
    options = PdfPipelineOptions(
        artifacts_path=artifacts, do_ocr=False, do_table_structure=True, enable_remote_services=False,
        accelerator_options=AcceleratorOptions(device=AcceleratorDevice.CPU, num_threads=4),
    )
    return DocumentConverter(format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)})


def docling_members(converter, raw: bytes) -> list[tuple[int, str, str]]:
    from docling_core.types.io import DocumentStream

    document = converter.convert(DocumentStream(name="keluarga.pdf", stream=io.BytesIO(raw))).document
    rows = []
    for table in document.tables:
        page = table.prov[0].page_no
        for line in table.data.grid:
            if len(line) < 3:
                continue
            name = " ".join(line[1].text.split())
            nik = "".join(line[2].text.split())
            if re.fullmatch(r"[0-9]{16}", nik):
                rows.append((page, name, nik))
    return rows


def compare_kk(split: str, use_docling: bool) -> list[dict[str, Any]]:
    results = []
    converter = docling_converter() if use_docling else None
    modes = ("position_naive", "structure_grid", "docling") if converter else ("position_naive", "structure_grid")
    for mode in modes:
        for multi_page in (False, True):
            missing = wrong_associations = wrong_names = total = 0
            timings = []
            for seed in SEEDS[split]:
                raw, truth = generate_dense_wrapped_kk_pdf(seed=seed, member_count=5, multi_page=multi_page)
                started = time.perf_counter()
                if mode == "docling":
                    rows = docling_members(converter, raw)
                else:
                    rows = []
                    for index in range(2 if multi_page else 1):
                        page = inspect_pdf_page_or_ocr(raw, index)
                        rows.extend(
                            (member.page_num, member.nama_lengkap, member.nik)
                            for member in extract_kk_members(page.words, page_num=index + 1, mode=mode)
                        )
                timings.append(elapsed(started))
                names_by_nik = {row["nik"]: row["nama_lengkap"] for row in truth}
                for expected in truth:
                    total += 1
                    ordinal = expected["row_index"]
                    page = 2 if multi_page and ordinal > 3 else 1
                    row = rows[ordinal - 1] if ordinal <= len(rows) else None
                    if row is not None and row[0] != page:
                        row = None
                    missing += row is None
                    if row is None:
                        continue
                    expected_name = expected["nama_lengkap"]
                    _, name, nik = row
                    wrong_names += name != expected_name
                    wrong_associations += nik != expected["nik"] or (
                        name != expected_name and name in names_by_nik.values()
                    )
            results.append({
                "mode": mode, "multi_page": multi_page, "expected_rows": total,
                "missing_rows": missing, "wrong_name_nik_associations": wrong_associations,
                "wrong_or_truncated_names": wrong_names, "p95_ms": p95(timings),
            })
    return results


@contextlib.contextmanager
def benchmark_db():
    workspace = REPO_ROOT / "benchmarks"
    workspace.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="docintel-bench-", dir=workspace) as run_dir:
        root = Path(run_dir)
        server = pgserver.get_server(str(root / "postgres"))
        db = DatabaseManager(owner_url=server.get_uri().replace("postgresql://", "postgresql+psycopg://", 1))
        try:
            db.run_migrations_and_bootstrap()
            yield db, EncryptedFileStore(root / "storage")
        finally:
            if db.app_engine is not None:
                db.app_engine.dispose()
            db.owner_engine.dispose()
            server.cleanup()



def elapsed(started: float) -> float:
    return (time.perf_counter() - started) * 1000


def p95(observations: list[float]) -> float | None:
    return round(sorted(observations)[math.ceil(len(observations) * 0.95) - 1], 2) if observations else None



def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("suite", choices=("ocr", "kk"))
    parser.add_argument("--split", choices=tuple(SEEDS), default="test")
    parser.add_argument("--docling", action="store_true", help="Tambahkan pembanding Docling untuk suite kk")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.docling and args.suite != "kk":
        parser.error("--docling requires the kk suite")
    if not settings.offline_mode:
        parser.error("set OFFLINE_MODE=true before running")
    result: dict[str, Any] = {
        "split": args.split, "seeds": SEEDS[args.split], "suite": args.suite,
        "versions": {package: version(package) for package in ("paddleocr", "paddlex", "paddlepaddle", "pymupdf", "opencv-python", "pgserver", "numpy")},
        "python": sys.version.split()[0],
    }
    with enable_offline_network_guard():
        if args.suite == "ocr":
            result["metrics"] = compare_ocr(args.split)
        else:
            result["metrics"] = compare_kk(args.split, args.docling)
            if args.docling:
                result["versions"]["docling"] = version("docling")
    output = json.dumps(result, indent=2, ensure_ascii=False) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(output, encoding="utf-8")
    else:
        print(output)


if __name__ == "__main__":
    main()
