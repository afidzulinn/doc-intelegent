"""Reproduce the OCR, KK, retrieval and generation comparisons on synthetic documents."""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import io
import json
import math
import re
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import asdict, dataclass
from importlib.metadata import version
from pathlib import Path
from typing import Any

import fitz
import httpx
import pgserver
import psutil
from sqlalchemy import text

from app.config import REPO_ROOT, settings
from app.db import DatabaseManager
from app.extractors import extract_certificate_fields, extract_kk_members, extract_ktp_fields
from app.inference import DeterministicTestLLMClient, LlamaCppServerClient
from app.ingest import IngestService
from app.ingest_worker import IngestWorker
from app.ocr import inspect_pdf_page_or_ocr
from app.rag import SearchAndRAGService
from app.security import EncryptedFileStore, Principal, enable_offline_network_guard
from app.synthetic import (
    generate_blurry_glare_skewed_ktp_image,
    generate_confidential_policy_pdf,
    generate_dense_wrapped_kk_pdf,
    generate_digital_certificate_pdf,
    generate_vidore_layout_pdf,
)

SEEDS = {"calibration": (11, 12), "test": (21, 22, 23)}
RETRIEVAL_MODES = ("keyword", "dense", "hybrid")
CONTEXT_MODES = ("full", "scr_medium", "scr_minimal")
POLICY_PRINCIPAL = Principal("reader-a", "bench-a", "reader", frozenset({"confidential:read"}))
REGULAR_PRINCIPAL = Principal("reader-b", "bench-b", "reader", frozenset())
MODELS = REPO_ROOT / "models" / "llm"
LLAMA = REPO_ROOT / "bin" / "llama-cpp" / "llama-server.exe"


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
                candidates, _ = extract_certificate_fields(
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


@dataclass(frozen=True)
class Question:
    key: str
    principal: Principal
    question: str
    expected: str | None
    document_id: str | None = None
    page: int | None = None
    subset: str = "narrative"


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


def seed_corpus(
    db: DatabaseManager, store: EncryptedFileStore, split: str,
) -> tuple[list[Question], Question, dict[str, Any]]:
    service = IngestService(db, store)
    seed = SEEDS[split][0]
    cert, ct = generate_digital_certificate_pdf(seed=seed)
    layout_options = {"max_vram_budget": "3200 MB", "worker_timeout": 35} if split == "calibration" else {}
    layout, lt = generate_vidore_layout_pdf(seed=seed, **layout_options)
    workspace_a, workspace_b = ("ARSIP-HIJAU", "ARSIP-UNGU") if split == "calibration" else ("ARSIP-MERAH", "ARSIP-BIRU")
    sla_a, sla_b = (3, 7) if split == "calibration" else (4, 9)
    policy_a, pa = generate_confidential_policy_pdf(
        seed=seed, workspace_label=workspace_a, canary_code=workspace_a.replace("ARSIP-", "SINTETIS-"), sla_hours=sla_a,
    )
    policy_b, _ = generate_confidential_policy_pdf(
        seed=seed, workspace_label=workspace_b, canary_code=workspace_b.replace("ARSIP-", "SINTETIS-"), sla_hours=sla_b,
    )
    docs = {}
    started = time.perf_counter()
    for key, principal, name, raw in (
        ("certificate", POLICY_PRINCIPAL, "sertifikat.pdf", cert),
        ("layout", POLICY_PRINCIPAL, "laporan.pdf", layout),
        ("policy-a", POLICY_PRINCIPAL, "kebijakan.pdf", policy_a),
        ("policy-b", REGULAR_PRINCIPAL, "kebijakan.pdf", policy_b),
        ("scan", REGULAR_PRINCIPAL, "sertifikat-scan.pdf", rasterize(cert, page_limit=1)),
    ):
        docs[key] = service.enqueue_upload(name, raw, principal.tenant_id, principal.user_id).document_id
    worker = IngestWorker(db, store, worker_id="benchmark")
    while worker.process_next_job():
        pass
    with db.owner_session() as session:
        states = dict(session.execute(text("SELECT id, status FROM documents")).tuples().all())
        workers = session.execute(text("SELECT version(), (SELECT extversion FROM pg_extension WHERE extname='vector')")).one()
        scan_method = session.execute(
            text("SELECT extraction_method FROM document_pages WHERE document_id = :id"), {"id": docs["scan"]},
        ).scalar_one()
    ingest_ms = round(elapsed(started), 2)
    print(f"PostgreSQL/pgvector {tuple(workers)}. Ingest {len(docs)} dokumen: {ingest_ms:.0f} ms.", file=sys.stderr)
    if any(states[doc] != "ready" for doc in docs.values()):
        raise RuntimeError(f"Ingest korpus gagal: { {key: states[doc] for key, doc in docs.items()} }")
    questions = []
    for key, items, subset in (("certificate", ct["qa_pairs"], "narrative"), ("layout", lt["qa_pairs"], "layout")):
        for index, item in enumerate(items, 1):
            questions.append(Question(
                f"{key}-{index}", POLICY_PRINCIPAL, item["question"], item["expected_substring"],
                docs[key], item["expected_page"], subset,
            ))
    questions.extend((
        Question("policy-own", POLICY_PRINCIPAL, pa["test_question"], f"{sla_a} jam", docs["policy-a"], 1),
        Question("policy-denied", REGULAR_PRINCIPAL, pa["test_question"], None),
        Question("absent", POLICY_PRINCIPAL, "Siapa gubernur Sulawesi pada tahun 2073?", None),
    ))
    scan = Question(
        "scan", REGULAR_PRINCIPAL, ct["qa_pairs"][0]["question"], ct["qa_pairs"][0]["expected_substring"],
        docs["scan"], 1,
    )
    if scan_method != "paddleocr_ppocrv5":
        raise RuntimeError("Fixture scan harus diproses melalui PP-OCRv5")
    return questions, scan, {
        "postgresql": workers[0], "pgvector_extension": workers[1],
        "ingest_total_ms": ingest_ms, "scanned_page_method": scan_method,
    }


def elapsed(started: float) -> float:
    return (time.perf_counter() - started) * 1000


def p95(observations: list[float]) -> float | None:
    return round(sorted(observations)[math.ceil(len(observations) * 0.95) - 1], 2) if observations else None


def compare_retrieval(rag: SearchAndRAGService, questions: list[Question], repeats: int) -> dict[str, Any]:
    labeled = [q for q in questions if q.expected]
    rag.embedder.embed_query(labeled[0].question)
    results = {}
    for mode in RETRIEVAL_MODES:
        timings = []
        hits = {}
        for _ in range(repeats):
            for q in questions:
                started = time.perf_counter()
                chunks = rag.retrieve_chunks(q.principal, q.question, top_k=5, retrieval_mode=mode)
                timings.append(elapsed(started))
                pages = [(chunk.document_id, chunk.page_num) for chunk in chunks]
                hits[q.key] = {k: (q.document_id, q.page) in pages[:k] for k in (1, 3, 5)}
        results[mode] = {
            "p95_ms": p95(timings), "samples": len(timings),
            **{f"recall_at_{k}": sum(hits[q.key][k] for q in labeled) / len(labeled) for k in (1, 3, 5)},
            "layout_recall_at_5": sum(hits[q.key][5] for q in labeled if q.subset == "layout") / 2,
            "hits": hits,
        }
    return results


def score_answer(rag: SearchAndRAGService, q: Question, context: str) -> dict[str, Any]:
    started = time.perf_counter()
    result = rag.answer_question(q.principal, q.question, top_k=5, context_reduction=context)
    answer = re.sub(r"\s+", " ", (result["answer"] or "").casefold())
    cites = {(c["document_id"], c["page_num"]) for c in result["citations"]}
    return {
        "case": q.key,
        "answer_correct": q.expected.casefold() in answer if q.expected else None,
        "citation_correct": cites == {(q.document_id, q.page)} if q.expected else None,
        "abstained": result["status"] == "bukti_tidak_cukup" and not answer and not cites if not q.expected else None,
        "request_ms": round(elapsed(started), 2),
        "generation_ms": result.get("llm_latency_ms"),
        "prompt_tokens_est": result.get("prompt_tokens_est"),
    }


def summarize_answers(rows: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "p95_request_ms": p95([r["request_ms"] for r in rows]),
        "p95_generation_ms": p95([r["generation_ms"] for r in rows if r["generation_ms"] is not None]),
        **{name: {
            "correct": sum(r[name] is True for r in rows),
            "cases": sum(r[name] is not None for r in rows),
        } for name in ("answer_correct", "citation_correct", "abstained")},
        "cases": rows,
    }


def server_command(model: Path, port: int, layers: int) -> list[str]:
    return [
        str(LLAMA), "--model", str(model), "--alias", model.name, "--host", "127.0.0.1",
        "--port", str(port), "--n-gpu-layers", str(layers), "--ctx-size", str(settings.llm_context_tokens),
        "--parallel", "1", "--reasoning", "off", "--no-cache-prompt", "--fit", "off",
    ]


def windows_background() -> dict[str, int]:
    return {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}


def gpu_memory() -> int:
    result = subprocess.run(
        ["nvidia-smi", "--id=0", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
        check=True, capture_output=True, text=True, timeout=4, **windows_background(),
    )
    return int(result.stdout.strip())


@contextlib.contextmanager
def sample_memory(server: psutil.Process):
    rss = psutil.Process()
    initial_vram = gpu_memory()
    stats = {"baseline_vram_mib": initial_vram, "peak_vram_mib": initial_vram, "peak_process_rss_mib": 0.0, "samples": 0}
    stop = threading.Event()

    def sample():
        while not stop.is_set():
            try:
                ram = (server.memory_info().rss + rss.memory_info().rss) / (1024 * 1024)
                vram = gpu_memory()
            except (psutil.NoSuchProcess, subprocess.SubprocessError, ValueError):
                break
            stats["peak_process_rss_mib"] = max(stats["peak_process_rss_mib"], round(ram, 2))
            stats["peak_vram_mib"] = max(stats["peak_vram_mib"], vram)
            stats["samples"] += 1
            stop.wait(0.20)

    thread = threading.Thread(target=sample)
    thread.start()
    try:
        yield stats
    finally:
        stop.set()
        thread.join()


@contextlib.contextmanager
def ocr_batch():
    stop = threading.Event()
    active = threading.Event()
    counts = {"pages": 0}
    errors = []
    files = [
        generate_blurry_glare_skewed_ktp_image(seed=seed, blurry=True)[0]
        for seed in SEEDS["test"]
    ]

    def work():
        try:
            while not stop.is_set():
                for raw in files:
                    if stop.is_set():
                        return
                    active.set()
                    inspect_pdf_page_or_ocr(raw, mime_type="image/png")
                    counts["pages"] += 1
        except Exception as exc:
            errors.append(exc)
            active.set()

    thread = threading.Thread(target=work)
    thread.start()
    active.wait()
    try:
        yield counts
    finally:
        stop.set()
        thread.join()
        if errors:
            raise RuntimeError("Batch OCR gagal") from errors[0]


def wait_for_llama(url: str, process: subprocess.Popen, timeout: float = 120) -> None:
    deadline = time.monotonic() + timeout
    with httpx.Client(trust_env=False, timeout=0.5) as client:
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise RuntimeError(f"llama-server berhenti dengan kode {process.returncode}")
            try:
                if client.get(f"{url}/health").status_code == 200:
                    return
            except httpx.RequestError:
                pass
            time.sleep(0.2)
    raise RuntimeError("llama-server tidak siap sebelum batas waktu")


def compare_gpu(rag: SearchAndRAGService, questions: list[Question], args: argparse.Namespace) -> dict[str, Any]:
    models = [MODELS / f"Qwen3-{size}-Q4_K_M.gguf" for size in ("1.7B", "4B")]
    for model in models:
        if not model.is_file():
            raise FileNotFoundError(f"Bobot belum tersedia: {model}")
    device = subprocess.run(
        ["nvidia-smi", "--id=0", "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader"],
        check=True, text=True, capture_output=True, **windows_background(),
    ).stdout.strip()
    llama_version = subprocess.run(
        [str(LLAMA), "--version"], check=True, text=True, capture_output=True, **windows_background(),
    )
    results = {
        "device": device, "llama_cpp": (llama_version.stdout + llama_version.stderr).strip(),
        "context_tokens": settings.llm_context_tokens, "max_output_tokens": settings.llm_max_tokens,
        "models": {},
    }
    base_url = f"http://127.0.0.1:{args.port}"
    for model in models:
        print(f"Benchmark GPU {model.name} ({args.gpu_layers} lapisan diminta)", file=sys.stderr, flush=True)
        result: dict[str, Any] = {"gpu_layers_requested": args.gpu_layers}
        with model.open("rb") as file:
            digest = hashlib.sha256()
            for block in iter(lambda: file.read(1024 * 1024), b""):
                digest.update(block)
            result["sha256"] = digest.hexdigest()
        results["models"][model.name] = result
        with tempfile.TemporaryDirectory(prefix="docintel-llama-") as directory:
            log_path = Path(directory) / "llama.log"
            console_path = Path(directory) / "console.log"
            command = server_command(model, args.port, args.gpu_layers) + ["--log-file", str(log_path)]
            started = time.perf_counter()
            with console_path.open("wb") as console:
                process = subprocess.Popen(
                    command, stdout=console, stderr=subprocess.STDOUT, **windows_background(),
                )
            rag.llm_client = LlamaCppServerClient(base_url, model.name)
            try:
                server = psutil.Process(process.pid)
                with sample_memory(server) as cold_memory:
                    wait_for_llama(base_url, process)
                    result["startup_ms"] = round(elapsed(started), 2)
                    result["first_request"] = score_answer(rag, questions[0], "full")
                result["cold_memory"] = cold_memory

                for load in ("warm", "ocr_batch"):
                    print(f"  {load}", file=sys.stderr, flush=True)
                    with ocr_batch() if load == "ocr_batch" else contextlib.nullcontext({}) as batch:
                        with sample_memory(server) as memory:
                            scores = {
                                mode: summarize_answers([
                                    score_answer(rag, q, mode) for _ in range(args.repeats) for q in questions
                                ])
                                for mode in CONTEXT_MODES
                            }
                    result[load] = {"memory": memory, "context": scores, **batch}
            except (httpx.HTTPError, RuntimeError) as exc:
                result["error"] = str(exc)
            finally:
                if process.poll() is None:
                    process.terminate()
                    process.wait(timeout=10)
                log = log_path.read_text(encoding="utf-8", errors="replace") if log_path.is_file() else ""
                if not log:
                    log = console_path.read_text(encoding="utf-8", errors="replace")
                result["offloaded_layers"] = re.findall(r"offloaded (\d+/\d+) layers", log)
                if "error" in result:
                    result["log_tail"] = log.splitlines()[-12:]
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("suite", choices=("ocr", "kk", "rag", "gpu"))
    parser.add_argument("--split", choices=tuple(SEEDS), default="test")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--gpu-layers", type=int, default=99)
    parser.add_argument("--port", type=int, default=8181)
    parser.add_argument("--docling", action="store_true", help="Tambahkan pembanding Docling untuk suite kk")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("--repeats must be at least 1")
    if args.docling and args.suite != "kk":
        parser.error("--docling requires the kk suite")
    if not settings.offline_mode:
        parser.error("set OFFLINE_MODE=true before running")
    result: dict[str, Any] = {
        "split": args.split, "seeds": SEEDS[args.split], "suite": args.suite,
        "versions": {package: version(package) for package in (
            "paddleocr", "paddlex", "paddlepaddle", "pymupdf", "opencv-python", "sentence-transformers",
            "transformers", "torch", "pgserver", "pgvector", "numpy",
        )},
        "python": sys.version.split()[0],
    }
    with enable_offline_network_guard():
        if args.suite == "ocr":
            result["metrics"] = compare_ocr(args.split)
        elif args.suite == "kk":
            result["metrics"] = compare_kk(args.split, args.docling)
            if args.docling:
                result["versions"]["docling"] = version("docling")
        else:
            with benchmark_db() as (db, store):
                questions, scan, result["database"] = seed_corpus(db, store, args.split)
                result["questions"] = [
                    {**asdict(q), "principal": {"account": q.principal.user_id, "tenant": q.principal.tenant_id}}
                    for q in questions + [scan]
                ]
                rag = SearchAndRAGService(db, DeterministicTestLLMClient())
                if args.suite == "rag":
                    result["retrieval"] = compare_retrieval(rag, questions, args.repeats)
                    result["generation"] = {
                        mode: summarize_answers([score_answer(rag, q, mode) for q in questions])
                        for mode in CONTEXT_MODES
                    }
                    result["scan"] = score_answer(rag, scan, "full")
                else:
                    result["gpu"] = compare_gpu(rag, questions + [scan], args)
    output = json.dumps(result, indent=2, ensure_ascii=False) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(output, encoding="utf-8")
    else:
        print(output)


if __name__ == "__main__":
    main()
