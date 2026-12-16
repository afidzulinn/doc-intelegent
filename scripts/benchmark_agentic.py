"""Paired ablation on in-memory synthetic PDFs or the existing labelled pool, CPU only."""

from __future__ import annotations

import argparse
import copy
import json
import time
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory

import fitz

from app.agentic.graph import run_agent
from app.agentic.persistence import apply_decision
from app.agentic.policy import Strategy
from app.certificate_samples import all_samples, render_pdf
from app.config import settings
from app.ingest_pipeline import ExtractedVersion, extract_version
from app.ocr import inspect_pdf_page_or_ocr
from app.security import EncryptedFileStore, enable_offline_network_guard
from scripts.reading_benchmark.agent_metrics import Measurement, aggregate
from scripts.reading_benchmark.samples import LabelledDocument, TruthValue, labelled_documents
from scripts.reading_benchmark.scoring import squeezed
from scripts.reading_benchmark.summary import sizes_for

EXPERIMENTS = {
    "E0": None,
    "E1": Strategy(capability=False, memory=False, regions=False, adaptive_stop=False),
    "E2": Strategy(memory=False, regions=False, adaptive_stop=False),
    "E3": Strategy(capability=False, regions=False, adaptive_stop=False),
    "E4": Strategy(regions=False, adaptive_stop=False),
    "E5": Strategy(),
}


def digital_pool() -> list[tuple[LabelledDocument, str]]:
    cases = []
    for sample in all_samples():
        values = tuple(TruthValue(k, v, None) for k, v in sample.expected.items())
        # Both SHM and SHGB samples have Indonesian titles, labels and values. The generator's
        # 'en' switch selects the second title deed, not a translation (see SPECS).
        language = "id" if sample.schema_key == "shm_shgb" else sample.language
        cases.append((LabelledDocument(sample.name, "sertifikat", ".pdf", render_pdf(sample), values), language))
    # A second page gives a bilingual packet without altering the certificate's reference fields.
    for doc, lang in cases[:2]:
        with fitz.open(stream=doc.payload, filetype="pdf") as pdf:
            pdf.new_page().insert_text((60, 60), "This is the company statement for payment by the account holder.")
            cases.append((LabelledDocument(doc.name, doc.kind, doc.suffix, pdf.tobytes(), doc.values), "mixed"))
    # A lone field label lacks enough cues to establish the document type and language.
    for i in range(2):
        number = "00" * 3 + "010101" + str(1000 + i)
        with fitz.open() as pdf:
            page = pdf.new_page()
            page.insert_text((50, 50), "NIK : " + number)
            page.insert_text((50, 99), "AA BB CC DD EE FF")
            values = (TruthValue("nik", number, None, is_identity_number=True),)
            cases.append((LabelledDocument("numeric", "ktp", ".pdf", pdf.tobytes(), values), "unknown"))
    return cases


def matches(doc: LabelledDocument, result: ExtractedVersion) -> tuple[int, int]:
    # Fixed row indices intentionally penalize swapped KK relationships.
    rows = {row.row_index: row for row, _ in result.members}
    found = right = 0
    for label in doc.values:
        value = None
        if label.row is not None:
            value = getattr(rows.get(label.row), label.field, None)
        elif label.field in result.fields:
            value = result.fields[label.field][0].field_value
        if value:
            found += 1
            right += squeezed(value) == squeezed(label.expected)
    return found, right


def measure(doc: LabelledDocument, language: str, group: int, store: EncryptedFileStore) -> dict[str, Measurement]:
    if doc.private or not doc.values:
        raise ValueError("Only synthetic labelled data is eligible")
    mime, count = "image/png", 1
    if doc.suffix == ".pdf":
        mime = "application/pdf"
        with fitz.open(stream=doc.payload, filetype="pdf") as pdf:
            count = len(pdf)
    started = time.perf_counter()
    pages = [inspect_pdf_page_or_ocr(doc.payload, i, mime) for i in range(count)]
    baseline = extract_version(pages, store, "synthetic")
    prefix_ms = 1000 * (time.perf_counter() - started)
    rows = {}
    cfg = settings.model_copy(update={"agentic_ocr_enabled": True, "agentic_ocr_mode": "active",
                                      "agent_max_alternative_ocr_runs": 3, "agent_local_vlm_enabled": False,
                                      "agent_learned_policy_enabled": False})
    for key, strategy in EXPERIMENTS.items():
        result = copy.deepcopy(baseline)
        history, candidate, detected = (), None, None
        overhead = 0.
        if strategy:
            start = time.perf_counter()
            run = run_agent(result, pages, tenant_id="benchmark", document_id=str(group),
                            version_id=str(group), config=cfg, strategy=strategy)
            apply_decision(result, run.state)
            overhead = 1000 * (time.perf_counter() - start)
            history, candidate, detected = run.state.history, run.best, run.state.language
        found, right = matches(doc, result)
        gain = regression = 0
        if candidate and "nik" in result.fields:
            # Score a proposed substitution only in the isolated copy. Never change E0 or the worker.
            result.fields["nik"][0].field_value = candidate.normalized
            _, proposed = matches(doc, result)
            gain, regression = int(proposed > right), int(proposed < right)
        rows[key] = Measurement(
            group, language, detected, count, len(doc.values), right, found, result.status == "ready",
            len(history), int(bool(candidate)), gain, regression,
            len(history) - len({r.plan.fingerprint for r in history}), prefix_ms + overhead, overhead,
        )
    return rows


def benchmark(pool: list[tuple[LabelledDocument, str]]) -> dict:
    if settings.ocr_device != "cpu" or not settings.offline_mode:
        raise ValueError("Set OCR_DEVICE=cpu and OFFLINE_MODE=true")
    if not pool:
        raise ValueError("Empty pool")
    # Reference-equivalent variants are one conservative group, never serialize the grouping keys.
    groups = {}
    results = {key: [] for key in EXPERIMENTS}
    with enable_offline_network_guard(), TemporaryDirectory() as root:
        store = EncryptedFileStore(Path(root))
        for doc, language in pool:
            signature = tuple((v.field, v.row, v.expected) for v in doc.values)
            group = groups.setdefault(signature, len(groups))
            for key, row in measure(doc, language, group, store).items():
                results[key].append(row)
    return {
        "version": "paired-2", "device": "cpu", "prefix": "shared_read_and_extract",
        "experiments": {k: asdict(s) if s else None for k, s in EXPERIMENTS.items()},
        "unavailable": {"E6": "no_approved_calibration_or_policy", "E7": "requires_E6_and_approved_visual_reader"},
        "summary": {k: aggregate(rows) for k, rows in results.items()},
        "by_size": {k: {n: aggregate(rows[:n]) for n in sizes_for(len(rows))} for k, rows in results.items()},
        "by_language": {k: {lang: aggregate([r for r in rows if r.language == lang])
                             for lang in sorted({r.language for r in rows})} for k, rows in results.items()},
        "transcription_metrics": None, "transcription_status": "no_reference_transcripts",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", choices=["digital", "labelled"], default="digital")
    parser.add_argument("--size", type=int, default=60)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    pool = digital_pool() if args.source == "digital" else [(doc, "unlabelled") for doc in labelled_documents()]
    if not 1 <= args.size <= len(pool):
        parser.error("Sample size out of range")
    report = {"source": args.source, **benchmark(pool[:args.size])}
    if args.output:
        with args.output.open("x", encoding="utf-8") as stream:
            json.dump(report, stream, indent=2)
    print(json.dumps(report["summary"], indent=2))


if __name__ == "__main__":
    main()
