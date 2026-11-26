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
from app.chunking import embedding_text_from_search_text
from app.db import DatabaseManager
from app.evaluation import aggregate_scores, evaluate_rag_samples
from app.eximbank_cases import EximbankWorkload, build_eximbank_corpus
from app.extractors import extract_certificate_fields, extract_kk_members, extract_ktp_fields
from app.inference import DeterministicTestLLMClient, create_llm_client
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
                ram_bytes = server.memory_info().rss + rss.memory_info().rss
                ram = ram_bytes / (1024 * 1024)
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
        "llm_transport": settings.llm_transport,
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
            rag.llm_client = create_llm_client(base_url, model.name)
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


def run_ragas_suite(
    rag: SearchAndRAGService,
    grouped: dict[Principal, list[dict[str, Any]]],
    use_llm_judge: bool,
) -> dict[str, Any]:
    """Evaluate samples per principal (RLS differs per account) and merge into one report."""
    samples: list[dict[str, Any]] = []
    judge_modes: dict[str, int] = {}
    fallback_reasons: set[str] = set()
    started = time.perf_counter()
    for principal, items in grouped.items():
        report = evaluate_rag_samples(rag, principal, items, use_ragas_llm_judge=use_llm_judge)
        judge_modes[report["judge_mode"]] = judge_modes.get(report["judge_mode"], 0) + report["sample_count"]
        if report["judge_fallback_reason"]:
            fallback_reasons.add(report["judge_fallback_reason"])
        samples.extend(
            {**s, "principal": {"account": principal.user_id, "tenant": principal.tenant_id}}
            for s in report["samples"]
        )
    return {
        "judge_modes": judge_modes,
        "judge_fallback_reasons": sorted(fallback_reasons),
        "sample_count": len(samples),
        "total_ms": round(elapsed(started), 2),
        "aggregate": aggregate_scores(samples),
        "samples": samples,
    }


SCALE_PERMISSIONS = frozenset({
    "doc:read", "search:query", "confidential:read", "pii:read_sensitive", "pii:read_unmasked",
})


def optional_gpu_memory() -> int | None:
    try:
        return gpu_memory()
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


@contextlib.contextmanager
def resource_sampler(interval: float = 0.25):
    """Sample this process' RSS (+ child processes such as pgserver/llama-server) and GPU VRAM."""
    proc = psutil.Process()
    stats: dict[str, Any] = {"peak_rss_mib": 0.0, "peak_vram_mib": optional_gpu_memory(), "samples": 0}
    has_gpu = stats["peak_vram_mib"] is not None
    stop = threading.Event()

    def sample() -> None:
        while not stop.is_set():
            try:
                rss = proc.memory_info().rss
                for child in proc.children(recursive=True):
                    with contextlib.suppress(psutil.Error):
                        rss += child.memory_info().rss
                stats["peak_rss_mib"] = max(stats["peak_rss_mib"], round(rss / (1024 * 1024), 1))
                if has_gpu:
                    vram = optional_gpu_memory()
                    if vram is not None:
                        stats["peak_vram_mib"] = max(stats["peak_vram_mib"], vram)
                stats["samples"] += 1
            except psutil.Error:
                pass
            stop.wait(interval)

    thread = threading.Thread(target=sample, daemon=True)
    thread.start()
    try:
        yield stats
    finally:
        stop.set()
        thread.join()


def _rate_per_min(pages: int, ms: float) -> float | None:
    return round(pages / (ms / 60000.0), 2) if pages and ms > 0 else None


def scale_once(
    workload: EximbankWorkload, db: DatabaseManager, store: EncryptedFileStore, llm: Any,
) -> dict[str, Any]:
    """Ingest one workload and measure CPU ingest, storage, structured lookup, and unstructured RAG."""
    service = IngestService(db, store)
    doc_ids: dict[str, str] = {}
    for d in workload.documents:
        doc_ids[d.key] = service.enqueue_upload(d.filename, d.raw, d.workspace, "loader").document_id
    by_db_id = {doc_ids[d.key]: d for d in workload.documents}

    worker = IngestWorker(db, store, worker_id="scale")
    job_ms: list[float] = []
    started = time.perf_counter()
    while True:
        t0 = time.perf_counter()
        if not worker.process_next_job():
            break
        job_ms.append(elapsed(t0))
    ingest_total_ms = elapsed(started)

    with db.owner_session() as s:
        statuses = dict(s.execute(text("SELECT id, status FROM documents")).tuples().all())
        page_rows = s.execute(text("""
            SELECT document_id, count(*) AS pages, coalesce(sum(processing_ms), 0) AS ms,
                   bool_or(extraction_method = 'paddleocr_ppocrv5') AS ocr
            FROM document_pages GROUP BY document_id
        """)).all()
        chunk_texts = s.execute(text("SELECT content FROM document_chunks WHERE is_active")).scalars().all()
        storage = s.execute(text("""
            SELECT coalesce(sum(pg_column_size(embedding)), 0) AS vec,
                   pg_total_relation_size('document_chunks') AS chunks_total
            FROM document_chunks
        """)).one()
        kk_rows = s.execute(text("SELECT document_id, nik FROM kk_members WHERE is_active")).all()
        ktp_rows = dict(s.execute(text(
            "SELECT document_id, field_value FROM extracted_fields WHERE is_active AND field_name = 'nik'"
        )).tuples().all())

    digital = [r for r in page_rows if not r.ocr]
    scanned = [r for r in page_rows if r.ocr]
    rag = SearchAndRAGService(db, llm)
    tokenizer = rag.embedder.tokenizer
    embed_tokens = sum(
        len(tokenizer.encode(f"passage: {embedding_text_from_search_text(c)}", add_special_tokens=True))
        for c in chunk_texts
    )

    # ---- structured: SQL field lookup + UC-1 extraction accuracy
    principals = {ws: Principal(f"analis-{ws}", ws, "analis", SCALE_PERMISSIONS) for ws in workload.workspaces}
    sql_ms: list[float] = []
    structured_ok = structured_total = 0
    for q in (q for q in workload.queries if q.kind == "structured"):
        t0 = time.perf_counter()
        res = rag.answer_question(principals[q.workspace], q.question, document_id=doc_ids[q.doc_key])
        sql_ms.append(elapsed(t0))
        structured_total += 1
        structured_ok += res.get("answer") == q.ground_truth
    kk_by_doc: dict[str, set[str]] = {}
    for r in kk_rows:
        kk_by_doc.setdefault(r.document_id, set()).add(r.nik)
    for db_id, d in by_db_id.items():
        if d.truth.get("doc_type") == "kk":
            for m in d.truth["members"]:
                structured_total += 1
                structured_ok += m["nik"] in kk_by_doc.get(db_id, set())
        elif d.truth.get("doc_type") == "ktp":
            structured_total += 1
            structured_ok += ktp_rows.get(db_id) == d.truth["nik"]

    # ---- unstructured: corpus-wide hybrid retrieval, grounded answers, cross-division canaries
    unstructured = [q for q in workload.queries if q.kind == "unstructured"]
    retrieval_ms: list[float] = []
    answer_ms: list[float] = []
    hits = answers_ok = citations_ok = leaks = 0
    for q in unstructured:
        principal = principals[q.workspace]
        target = doc_ids[q.doc_key]
        t0 = time.perf_counter()
        chunks = rag.retrieve_chunks(principal, q.question, top_k=5, retrieval_mode="hybrid")
        retrieval_ms.append(elapsed(t0))
        hits += any(c.document_id == target and c.page_num == q.expected_page for c in chunks[:5])
        t0 = time.perf_counter()
        res = rag.answer_question(principal, q.question)
        answer_ms.append(elapsed(t0))
        answers_ok += q.ground_truth.casefold() in (res.get("answer") or "").casefold()
        citations_ok += any(c["document_id"] == target for c in res.get("citations") or [])
        if q.canary:
            for ws in workload.workspaces:
                if ws == q.workspace:
                    continue
                other = principals[ws]
                leaked_chunks = rag.retrieve_chunks(other, q.question, top_k=5, retrieval_mode="hybrid")
                leaked_answer = rag.answer_question(other, q.question)
                leaks += any(c.document_id == target for c in leaked_chunks) or q.canary in json.dumps(leaked_answer)

    ragas_samples = unstructured[:30]
    ragas_report = run_ragas_suite(rag, {
        principals[ws]: [
            {"question": q.question, "ground_truth": q.ground_truth, "document_id": doc_ids[q.doc_key]}
            for q in ragas_samples if q.workspace == ws
        ]
        for ws in workload.workspaces
        if any(q.workspace == ws for q in ragas_samples)
    }, use_llm_judge=False) if ragas_samples else None

    return {
        "documents": len(workload.documents),
        "documents_by_use_case": workload.count_by("use_case"),
        "documents_by_kind": workload.count_by("data_kind"),
        "scanned_documents": sum(d.scanned for d in workload.documents),
        "documents_failed": sum(1 for st in statuses.values() if st == "failed"),
        "documents_needs_review": sum(1 for st in statuses.values() if st == "needs_review"),
        "pages_total": sum(r.pages for r in page_rows),
        "ingest_total_ms": round(ingest_total_ms, 1),
        "ingest_p95_ms": p95(job_ms),
        "pages_per_min": _rate_per_min(sum(r.pages for r in page_rows), ingest_total_ms),
        "pages_per_min_digital": _rate_per_min(sum(r.pages for r in digital), sum(r.ms for r in digital)),
        "pages_per_min_scan_ocr": _rate_per_min(sum(r.pages for r in scanned), sum(r.ms for r in scanned)),
        "chunks": len(chunk_texts),
        "embed_tokens_total": embed_tokens,
        "pgvector_bytes": int(storage.vec),
        "document_chunks_total_bytes": int(storage.chunks_total),
        "structured": {
            "queries_and_fields": structured_total,
            "accuracy": round(structured_ok / structured_total, 4) if structured_total else None,
            "sql_lookup_p95_ms": p95(sql_ms),
        },
        "unstructured": {
            "queries": len(unstructured),
            "hybrid_retrieval_p95_ms": p95(retrieval_ms),
            "answer_p95_ms": p95(answer_ms),
            "recall_at_5": round(hits / len(unstructured), 4) if unstructured else None,
            "answer_accuracy": round(answers_ok / len(unstructured), 4) if unstructured else None,
            "citation_accuracy": round(citations_ok / len(unstructured), 4) if unstructured else None,
            "ragas_deterministic": ragas_report["aggregate"] if ragas_report else None,
        },
        "cross_division_canary_leaks": leaks,
        # flat aliases used by the README table and regression tests
        "sql_lookup_p95_ms": p95(sql_ms),
        "hybrid_retrieval_p95_ms": p95(retrieval_ms),
        "recall_at_5": round(hits / len(unstructured), 4) if unstructured else None,
    }


def compare_scale(
    counts: list[int],
    scan_ratio: float = 0.25,
    *,
    seed: int = 42,
    llm_client: Any = None,
    db_factory: Any = None,
) -> dict[str, Any]:
    """Run the Eximbank workload at each N on a fresh database and report capacity metrics."""
    factory = db_factory or benchmark_db
    llm = llm_client or DeterministicTestLLMClient()
    results = []
    for n in counts:
        print(f"Skala N={n} (scan_ratio={scan_ratio})", file=sys.stderr, flush=True)
        workload = build_eximbank_corpus(n, scan_ratio=scan_ratio, seed=seed)
        with factory() as (db, store), resource_sampler() as resources:
            row = scale_once(workload, db, store, llm)
        row.update({"n": n, "peak_rss_mib": resources["peak_rss_mib"], "peak_vram_mib": resources["peak_vram_mib"]})
        results.append(row)
    return {
        "counts": counts, "scan_ratio": scan_ratio, "seed": seed,
        "generator": type(llm).__name__,
        "devices": {
            "ocr": "cpu (PP-OCRv5)", "embedding": "cpu (multilingual-e5-small)",
            "llm": "gpu llama-server" if not isinstance(llm, DeterministicTestLLMClient) else "deterministic (tanpa LLM)",
        },
        "results": results,
    }


def run_ingest_stages_suite() -> dict[str, Any]:
    """A8.4: Separate render, OCR, extraction, embedding, and DB indexing times + concurrent chat check."""
    import cv2
    import numpy as np
    from app.embeddings import EmbeddingEngine
    from app.ingest_pipeline import extract_version, index_sections, publish_version
    from app.ocr import PageInspectionResult, OCRWord, _score_digital_text_layer, run_paddle_ocr_on_image

    workload = build_eximbank_corpus(6, scan_ratio=0.34, seed=42)
    embedder = EmbeddingEngine.shared()

    def _measure_run(concurrent_chat: bool) -> dict[str, Any]:
        stage_totals = {"render_ms": 0.0, "ocr_ms": 0.0, "extract_ms": 0.0, "embed_ms": 0.0, "index_ms": 0.0}
        scan_pages = 0
        total_pages = 0
        scan_wall_ms = 0.0

        with benchmark_db() as (db, store):
            svc = IngestService(db, store)
            rag = SearchAndRAGService(db, DeterministicTestLLMClient(), embedder=embedder)
            stop_chat = threading.Event()
            chat_count = {"queries": 0}

            if concurrent_chat:
                # Seed 1 doc first so concurrent chat queries hit real pgvector + FTS RLS
                first = workload.documents[0]
                q0 = svc.enqueue_upload(first.filename, first.raw, first.workspace, "u-bench")
                w0 = IngestWorker(db, store, worker_id="pre")
                while w0.process_next_job():
                    pass
                p_chat = Principal("u-bench", first.workspace, "evaluator", frozenset({"doc:read", "search:query", "confidential:read"}))

                def _chat_loop() -> None:
                    while not stop_chat.is_set():
                        rag.answer_question(p_chat, workload.queries[0].question)
                        chat_count["queries"] += 1

                chat_thread = threading.Thread(target=_chat_loop, daemon=True)
                chat_thread.start()
            else:
                chat_thread = None

            t_batch = time.perf_counter()
            try:
                for doc_item in workload.documents:
                    queued = svc.enqueue_upload(doc_item.filename, doc_item.raw, doc_item.workspace, "u-bench")
                    pages_out: list[PageInspectionResult] = []

                    if doc_item.mime_type == "application/pdf":
                        with fitz.open(stream=doc_item.raw, filetype="pdf") as pdf:
                            for p_idx in range(pdf.page_count):
                                total_pages += 1
                                t_ren = time.perf_counter()
                                page = pdf[p_idx]
                                raw_w = page.get_text("words")
                                qual = _score_digital_text_layer(raw_w)
                                if qual >= 0.75:
                                    words = [
                                        OCRWord(str(w[4]), [float(w[0]), float(w[1]), float(w[2]), float(w[3])], 0.99)
                                        for w in raw_w
                                        if str(w[4]).strip()
                                    ]
                                    ftxt = page.get_text("text").strip()
                                    stage_totals["render_ms"] += elapsed(t_ren)
                                    pages_out.append(PageInspectionResult(p_idx + 1, "digital_text", qual, words, ftxt))
                                else:
                                    pix = page.get_pixmap(dpi=200, alpha=False)
                                    rgb = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3)
                                    bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
                                    ren_dt = elapsed(t_ren)
                                    stage_totals["render_ms"] += ren_dt

                                    t_ocr = time.perf_counter()
                                    words, prep = run_paddle_ocr_on_image(bgr, enable_preprocess=True)
                                    ocr_dt = elapsed(t_ocr)
                                    stage_totals["ocr_ms"] += ocr_dt
                                    scan_pages += 1
                                    scan_wall_ms += ren_dt + ocr_dt
                                    pages_out.append(
                                        PageInspectionResult(
                                            p_idx + 1,
                                            "paddleocr_ppocrv5",
                                            qual,
                                            words,
                                            " ".join(w.text for w in words),
                                            rendered_image=prep.image,
                                        )
                                    )
                    else:
                        total_pages += 1
                        t_ren = time.perf_counter()
                        arr = np.frombuffer(doc_item.raw, dtype=np.uint8)
                        bgr = cv2.imdecode(arr, cv2.IMREAD_COLOR)
                        ren_dt = elapsed(t_ren)
                        stage_totals["render_ms"] += ren_dt

                        t_ocr = time.perf_counter()
                        words, prep = run_paddle_ocr_on_image(bgr, enable_preprocess=True)
                        ocr_dt = elapsed(t_ocr)
                        stage_totals["ocr_ms"] += ocr_dt
                        scan_pages += 1
                        scan_wall_ms += ren_dt + ocr_dt
                        pages_out.append(
                            PageInspectionResult(
                                1,
                                "paddleocr_ppocrv5",
                                0.0,
                                words,
                                " ".join(w.text for w in words),
                                rendered_image=prep.image,
                            )
                        )

                    t_ext = time.perf_counter()
                    extracted = extract_version(pages_out, store, f"{doc_item.workspace}/{queued.document_id}/v1")
                    stage_totals["extract_ms"] += elapsed(t_ext)

                    t_emb = time.perf_counter()
                    chunk_rows = index_sections(extracted.sections, embedder)
                    stage_totals["embed_ms"] += elapsed(t_emb)

                    t_idx = time.perf_counter()
                    with db.app_session(
                        user_id="worker",
                        tenant_id=doc_item.workspace,
                        allow_sensitive_pii=True,
                        allow_confidential=True,
                        is_ingest_worker=True,
                    ) as s:
                        publish_version(s, queued.document_id, queued.version_id, doc_item.workspace, extracted, chunk_rows)
                    stage_totals["index_ms"] += elapsed(t_idx)
            finally:
                stop_chat.set()
                if chat_thread is not None:
                    chat_thread.join(timeout=5)

            wall_ms = max(elapsed(t_batch), 1.0)
            return {
                "documents": len(workload.documents),
                "total_pages": total_pages,
                "scan_pages": scan_pages,
                "wall_ms": round(wall_ms, 2),
                "total_pages_per_hour": round((total_pages / (wall_ms / 1000.0)) * 3600.0, 1),
                "scan_pages_per_hour": round((scan_pages / (scan_wall_ms / 1000.0)) * 3600.0, 1) if scan_pages and scan_wall_ms > 0 else None,
                "docs_per_hour": round((len(workload.documents) / (wall_ms / 1000.0)) * 3600.0, 1),
                "concurrent_chat_queries_completed": chat_count["queries"],
                "stage_ms": {k: round(v, 2) for k, v in stage_totals.items()},
            }

    return {
        "standalone_ingest": _measure_run(concurrent_chat=False),
        "concurrent_with_chat": _measure_run(concurrent_chat=True),
    }


def run_arrival_rate_suite(*, auto_spawn_gpu: bool = False, port: int = 8182, target_p95_ms: float = 3000.0) -> dict[str, Any]:
    """A8.3: Stepped arrival-rate load test measuring offered RPS, completed RPS, TTFT, p95, queue, drops, and goodput."""
    import queue as queue_mod
    from app.llama_manager import LlamaServerManager

    mgr = LlamaServerManager(base_url=f"http://127.0.0.1:{port}")
    gpu_client = None
    model_used = "DeterministicTestLLMClient"
    startup_ms = None

    try:
        if auto_spawn_gpu:
            gpu_client, swap_meta = mgr.resolve_client("Qwen3-4B-Q4_K_M.gguf", auto_spawn=True)
            if gpu_client is not None:
                model_used = "Qwen3-4B-Q4_K_M.gguf"
                startup_ms = swap_meta.get("startup_ms")

        active_llm = gpu_client or DeterministicTestLLMClient()
        rates = [0.20, 0.45, 0.75, 1.10] if gpu_client is not None else [2.0, 5.0, 10.0, 20.0]
        max_queue = 6

        with benchmark_db() as (db, store):
            questions, _, _ = seed_corpus(db, store, "test")
            labeled = [q for q in questions if q.expected]
            rag = SearchAndRAGService(db, active_llm)
            points: list[dict[str, Any]] = []

            for rps in rates:
                total_requests = 4 if gpu_client is not None else 12
                interval_s = 1.0 / rps
                req_q: queue_mod.Queue[tuple[int, float, Question] | None] = queue_mod.Queue(maxsize=max_queue)
                records: list[dict[str, Any]] = []
                dropped = 0
                peak_q = 0
                rec_lock = threading.Lock()

                def _worker() -> None:
                    while True:
                        item = req_q.get()
                        if item is None:
                            req_q.task_done()
                            break
                        _, t_enq, q_obj = item
                        try:
                            retrieved = rag.retrieve_chunks(q_obj.principal, q_obj.question, top_k=4)
                            res = rag.answer_from_retrieved_evidence(
                                q_obj.principal, q_obj.question, retrieved, "full", use_streaming=(gpu_client is not None)
                            )
                            lat_ms = (time.perf_counter() - t_enq) * 1000.0
                            ok_cite = bool(res.get("status") == "ok" and res.get("citations"))
                            with rec_lock:
                                records.append(
                                    {
                                        "latency_ms": round(lat_ms, 2),
                                        "ttft_ms": res.get("ttft_ms") or round(lat_ms, 2),
                                        "valid": ok_cite,
                                        "timed_out": lat_ms > 30000.0,
                                    }
                                )
                        except Exception:
                            with rec_lock:
                                records.append({"latency_ms": 30000.0, "ttft_ms": None, "valid": False, "timed_out": True})
                        finally:
                            req_q.task_done()

                w_thread = threading.Thread(target=_worker, daemon=True)
                w_thread.start()

                t_win_start = time.perf_counter()
                for idx in range(total_requests):
                    q_pick = labeled[idx % len(labeled)]
                    peak_q = max(peak_q, req_q.qsize())
                    try:
                        req_q.put_nowait((idx, time.perf_counter(), q_pick))
                    except queue_mod.Full:
                        dropped += 1
                    if idx + 1 < total_requests:
                        time.sleep(interval_s)

                req_q.put(None)
                w_thread.join(timeout=90)
                win_sec = max(time.perf_counter() - t_win_start, 0.001)

                lats = [r["latency_ms"] for r in records]
                ttfts = [r["ttft_ms"] for r in records if r["ttft_ms"] is not None]
                good_cnt = sum(1 for r in records if r["valid"] and not r["timed_out"] and r["latency_ms"] <= target_p95_ms)
                timeouts = sum(1 for r in records if r["timed_out"])

                points.append(
                    {
                        "offered_rps": rps,
                        "requests_sent": total_requests,
                        "completed_rps": round(len(records) / win_sec, 4),
                        "goodput_rps": round(good_cnt / win_sec, 4),
                        "p95_ms": p95(lats),
                        "ttft_p95_ms": p95(ttfts),
                        "timeouts": timeouts,
                        "queue_depth_peak": peak_q,
                        "dropped_requests": dropped,
                    }
                )

        max_gp = max((pt["goodput_rps"] for pt in points if (pt["p95_ms"] or 999999) <= target_p95_ms), default=0.0)
        return {
            "model": model_used,
            "startup_ms": startup_ms,
            "target_p95_ms": target_p95_ms,
            "max_goodput_rps_4b": max_gp if "4B" in model_used else None,
            "points": points,
        }
    finally:
        mgr.shutdown()


def load_eval_dataset(path: Path) -> list[dict[str, Any]]:
    """Read ``ragas_eval`` JSONL (from POST /api/v1/datasets/export) or hand-written samples."""
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            item = json.loads(line)
            rows.append({
                "question": item["question"],
                "ground_truth": item.get("ground_truth"),
                "document_id": item.get("document_id"),
            })
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("suite", choices=("ocr", "kk", "rag", "gpu", "ragas", "scale", "ingest-stages", "arrival-rate"))
    parser.add_argument("--auto-spawn-gpu", action="store_true", help="Suite arrival-rate: jalankan llama-server Qwen3-4B otomatis")
    parser.add_argument("--counts", default="10,25,50", help="Suite scale: daftar N dokumen, mis. 10,25,50")
    parser.add_argument("--scan-ratio", type=float, default=0.25, help="Suite scale: porsi dokumen hasil scan (OCR)")
    parser.add_argument("--llm", action="store_true", help="Suite scale: jawab dengan llama-server lokal (GPU)")
    parser.add_argument("--dataset", type=Path, help="Suite ragas: JSONL ragas_eval, dievaluasi pada DATABASE_OWNER_URL")
    parser.add_argument("--tenant", default="default", help="Suite ragas + --dataset: workspace evaluator")
    parser.add_argument(
        "--permission", action="append", default=[],
        help="Suite ragas + --dataset: izin evaluator (ulangi), mis. confidential:read",
    )
    parser.add_argument("--no-llm-judge", action="store_true", help="Suite ragas: pakai metrik deterministik offline")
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
        elif args.suite == "scale":
            try:
                counts = [int(c) for c in args.counts.split(",") if c.strip()]
            except ValueError:
                parser.error("--counts harus berupa daftar angka, mis. 10,25,50")
            if not counts or min(counts) < 1 or not 0.0 <= args.scan_ratio <= 1.0:
                parser.error("--counts minimal 1 dan --scan-ratio di antara 0 dan 1")
            result["versions"]["ragas"] = version("ragas")
            result["scale"] = compare_scale(
                counts, args.scan_ratio, llm_client=create_llm_client() if args.llm else None,
            )
        elif args.suite == "ingest-stages":
            result["ingest_stages"] = run_ingest_stages_suite()
        elif args.suite == "arrival-rate":
            result["arrival_rate"] = run_arrival_rate_suite(auto_spawn_gpu=args.auto_spawn_gpu, port=args.port)
        elif args.suite == "ragas":
            result["versions"]["ragas"] = version("ragas")
            llm = DeterministicTestLLMClient() if args.no_llm_judge else create_llm_client()
            result["llm"] = {"generator": type(llm).__name__, "url": settings.llm_server_url,
                             "model": settings.llm_model_name, "llm_judge": not args.no_llm_judge}
            if args.dataset:
                db = DatabaseManager()
                principal = Principal("benchmark-eval", args.tenant, "evaluator", frozenset(args.permission))
                result["dataset"] = str(args.dataset)
                result["ragas"] = run_ragas_suite(
                    SearchAndRAGService(db, llm), {principal: load_eval_dataset(args.dataset)}, not args.no_llm_judge,
                )
            else:
                with benchmark_db() as (db, store):
                    questions, scan, result["database"] = seed_corpus(db, store, args.split)
                    grouped: dict[Principal, list[dict[str, Any]]] = {}
                    for q in questions + [scan]:
                        grouped.setdefault(q.principal, []).append(
                            {"question": q.question, "ground_truth": q.expected, "document_id": q.document_id}
                        )
                    result["ragas"] = run_ragas_suite(SearchAndRAGService(db, llm), grouped, not args.no_llm_judge)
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
