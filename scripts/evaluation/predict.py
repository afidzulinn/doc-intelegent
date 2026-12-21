"""Run the real pipeline on one file and write the prediction in the evaluation format.

The predictor receives the file bytes and nothing else: ground truth is never passed in, so it cannot
steer reading or recovery. Configurations (section 34):
  A  OCR or text layer only, without image preprocessing          (words only)
  B  OCR with image preprocessing                                 (words only)
  C  OCR + layout detection                                       not separable in this pipeline
  D  B + table and member readers (extract_version)
  E  D + header label rules and coverage reading: the full deterministic pipeline
  F  E + adaptive recovery agent (assisted)
  G  F + local Qwen3-VL for unread lines and header fields        needs the llama-server
  H  human-verified output                                        needs review logs
Every box is mapped back to the frame of the file as given (inverse of the preprocessing transform)
and normalised to 0..1, the frame of the ground truth.
"""

from __future__ import annotations

import contextlib
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

import fitz
import numpy as np
import psutil

from scripts.evaluation import PRED_SCHEMA
from scripts.evaluation.entities import MEMBER_FIELDS, TABLE_A_FIELDS
from scripts.evaluation.geometry import normalise, project, union

CONFIGURATIONS = {
    "A": "OCR or text layer, no preprocessing", "B": "OCR with preprocessing", "C": "OCR + layout detection",
    "D": "OCR + table and member readers", "E": "full deterministic pipeline", "F": "E + adaptive recovery",
    "G": "F + local VLM", "H": "human-verified output",
}
NOT_RUNNABLE = {"C": "the KK path has no separate layout detector to switch on or off",
                "H": "needs reviewed documents from the review queue"}
HEADER = ("nomor_kk", "nama_kepala_keluarga", "alamat", "desa_kelurahan", "kecamatan", "kabupaten_kota", "kode_pos",
          "provinsi", "tanggal_terbit")
REVIEW_THRESHOLD = 0.82  # get_active_live_threshold() without a live model
MIME = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}


class Blocked(RuntimeError):
    """A configuration this machine cannot run (missing model, server or hardware)."""


@contextlib.contextmanager
def configured(**overrides):
    from app.config import settings
    saved = {k: getattr(settings, k) for k in overrides}
    for k, v in overrides.items():
        setattr(settings, k, v)
    try:
        yield settings
    finally:
        for k, v in saved.items():
            setattr(settings, k, v)


class Sampler:
    """Peak resident memory and mean CPU of this process while a block runs."""

    def __init__(self, every: float = 0.1):
        self.every, self.peak = every, 0
        self.cpu: list[float] = []
        self._stop = threading.Event()
        self._proc = psutil.Process()

    def __enter__(self):
        self._proc.cpu_percent(None)
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        return self

    def _run(self):
        while not self._stop.wait(self.every):
            self.peak = max(self.peak, self._proc.memory_info().rss)
            self.cpu.append(self._proc.cpu_percent(None))

    def __exit__(self, *exc):
        self._stop.set()
        self._thread.join()
        self.peak = max(self.peak, self._proc.memory_info().rss)


def _frames(raw: bytes, suffix: str, pages: list) -> dict[int, tuple]:
    """page number -> (inverse transform or None, input size) to map boxes into the input frame."""
    from app.ocr import OCR_RENDER_DPI
    out = {}
    if suffix == ".pdf":
        with fitz.open(stream=raw, filetype="pdf") as doc:
            sizes = [(p.rect.width, p.rect.height) for p in doc]
    else:
        import cv2
        img = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
        sizes = [(img.shape[1], img.shape[0])]
    for page in pages:
        w, h = sizes[page.page_num - 1]
        if page.transform_matrix is None:
            out[page.page_num] = (None, page.page_size or (w, h))
        else:
            scale = OCR_RENDER_DPI / 72 if suffix == ".pdf" else 1.0
            out[page.page_num] = (np.linalg.inv(np.asarray(page.transform_matrix, dtype=np.float64)), (w * scale, h * scale))
    return out


def _mapper(frames: dict[int, tuple]):
    def to_norm(page: int, box) -> list[float] | None:
        if not box:
            return None
        inverse, size = frames[page]
        return normalise(box if inverse is None else project(box, inverse), size)
    return to_norm


def load_pages(raw: bytes, suffix: str, preprocess: bool) -> list:
    from app.ocr import inspect_pdf_page_or_ocr
    mime = MIME[suffix]
    count = 1
    if suffix == ".pdf":
        with fitz.open(stream=raw, filetype="pdf") as doc:
            count = len(doc)
    return [inspect_pdf_page_or_ocr(raw, i, mime, preprocess) for i in range(count)]


def _evidence(page: int, box, to_norm) -> dict | None:
    norm = to_norm(page, box) if box else None
    return {"page": page, "bbox": norm} if norm else None


def _header(document, to_norm) -> dict:
    out = {}
    for name, (fc, _) in document.fields.items():
        entry = {"value": fc.field_value, "status": fc.status, "confidence": fc.confidence,
                 "evidence": _evidence(fc.page_num, fc.bbox, to_norm)}
        if name == "rt_rw":
            parts = (fc.field_value or "").replace(" ", "").split("/")
            rt, rw = (parts + [None])[:2] if len(parts) == 2 else (fc.field_value, None)
            out["rt"], out["rw"] = dict(entry, value=rt), dict(entry, value=rw)
        else:
            out[name] = entry
    return out


def _members(document, to_norm) -> tuple[list[dict], list[dict]]:
    members: list[dict] = []
    tables: dict[tuple[str, int], dict] = {}
    for k, (mc, _) in enumerate(document.members):
        rows, cells_of = {}, {}
        for src in mc.source_rows:
            if src["table"] in rows:
                continue
            rows[src["table"]] = {"page": src["page"], "bbox": to_norm(src["page"], src["box"])}
            cells_of[src["table"]] = src
            table = tables.setdefault((src["table"], src["page"]), {"table_id": src["table"], "page": src["page"], "rows": [],
                                                                     "detected": False})
            first = 1 if src["table"] == "A" else 10
            names = MEMBER_FIELDS[:9] if src["table"] == "A" else MEMBER_FIELDS[9:]
            table["rows"].append({"bbox": rows[src["table"]]["bbox"], "cells": [
                {"column": first + i, "field": n, "text": getattr(mc, n) or "",
                 "bbox": to_norm(src["page"], src["cells"].get(n))} for i, n in enumerate(names) if src["cells"].get(n)]})
        fields = {}
        for name in MEMBER_FIELDS:
            value = getattr(mc, name)
            side = "A" if name in TABLE_A_FIELDS else "B"
            src = cells_of.get(side)
            box = (src["cells"].get(name) if src else None) or (mc.bbox if side == "A" else None)
            fields[name] = {"value": value, "status": mc.status, "confidence": mc.confidence,
                            "source": side if src else None,
                            "evidence": _evidence(src["page"] if src else mc.page_num, box, to_norm) if value else None}
        members.append({"pred_id": f"P{k + 1}", "page": mc.page_num, "bbox": to_norm(mc.page_num, mc.bbox),
                        "status": mc.status, "confidence": mc.confidence, "row_valid": mc.row_valid,
                        "rows": rows, "fields": fields})
    out_tables = []
    for table in tables.values():
        boxes = [r["bbox"] for r in table["rows"] if r["bbox"]]
        table["bbox"] = union(boxes) if boxes else None
        if table["bbox"]:
            out_tables.append(table)
    return members, out_tables


def _confidence(header: dict, members: list[dict]) -> float | None:
    values = [e["confidence"] for e in header.values() if e.get("value") and e.get("confidence") is not None]
    values += [m["confidence"] for m in members if m.get("confidence") is not None]
    return round(min(values), 4) if values else None


def predict(raw: bytes, suffix: str, configuration: str, document_id: str, qwen_ready: bool = False) -> dict:
    """One prediction. Failures are returned (failed=True), never dropped."""
    if configuration in NOT_RUNNABLE:
        raise Blocked(NOT_RUNNABLE[configuration])
    if configuration == "G" and not qwen_ready:
        raise Blocked("the local Qwen3-VL server is not reachable from this process")
    timings: dict[str, float] = {}
    out: dict[str, Any] = {"schema": PRED_SCHEMA, "document_id": document_id, "configuration": configuration, "failed": False,
           "error": None, "words": [], "header": {}, "members": [], "tables": [], "regions": [], "region_classes": [],
           "status": "needs_review", "confidence": None, "recovery": None, "timings": timings}
    agent = configuration in ("F", "G")
    overrides = {"workflow_enabled": configuration in ("E", "F", "G"), "require_human_review": False,
                 "qwen_vl_enabled": configuration == "G", "agentic_ocr_enabled": agent,
                 "agentic_ocr_mode": "assisted" if agent else "shadow", "agent_local_vlm_enabled": configuration == "G"}
    try:
        with configured(**overrides) as settings, tempfile.TemporaryDirectory() as tmp:
            t = time.perf_counter()
            pages = load_pages(raw, suffix, preprocess=configuration != "A")
            timings["ocr_and_preprocessing"] = time.perf_counter() - t
            to_norm = _mapper(_frames(raw, suffix, pages))
            out["words"] = [{"page": p.page_num, "bbox": to_norm(p.page_num, w.bbox), "text": w.text,
                             "confidence": w.confidence} for p in pages for w in p.words]
            out["extraction_method"] = sorted({p.extraction_method for p in pages})
            if configuration in ("A", "B"):
                return out
            from app.ingest_pipeline import extract_version
            from app.security import EncryptedFileStore
            store = EncryptedFileStore(Path(tmp))
            t = time.perf_counter()
            document = extract_version(pages, store, f"eval/{document_id}", review_threshold=REVIEW_THRESHOLD,
                                        requested_types=("kk",))
            timings["tables_and_members"] = time.perf_counter() - t
            if configuration != "D":
                from app.readers.dynamic import read_dynamic
                from app.structured.planner import apply_plan, plan_pages
                t = time.perf_counter()
                plan = plan_pages(pages, settings, lambda: False, document=document)
                apply_plan(plan, document, pages, store, f"eval/{document_id}")
                timings["header_rules"] = time.perf_counter() - t
                open_reader = None
                if configuration == "G":
                    from app.structured.qwen import read_open

                    def open_reader(page, rows, kind):
                        lines = [" ".join(w.text for w in row) for row in rows]
                        return read_open(page, lines, kind, time.monotonic() + settings.qwen_vl_timeout_seconds)
                t = time.perf_counter()
                read_dynamic(document, pages, review_threshold=REVIEW_THRESHOLD, target=settings.reading_coverage_target,
                             open_reader=open_reader, max_model_pages=settings.qwen_vl_max_pages, cancelled=lambda: False)
                timings["coverage_reading"] = time.perf_counter() - t
                if agent:
                    from app.agentic.graph import failed_run, run_agent
                    from app.agentic.persistence import apply_decision
                    t = time.perf_counter()
                    try:
                        result = run_agent(document, pages, tenant_id="eval", document_id=document_id, version_id="eval",
                                           config=settings, cancelled=lambda: False)
                    except Exception as exc:  # noqa: BLE001 - the worker fails closed the same way
                        out["error"] = f"agent: {type(exc).__name__}"
                        result = failed_run(document, "eval", document_id, "eval", settings)
                    apply_decision(document, result.state)
                    timings["recovery"] = time.perf_counter() - t
                    out["recovery"] = {
                        "targeted": sorted({h.plan.field for h in result.state.history}),
                        "retries": len(result.state.history),
                        "vlm_calls": sum(h.plan.action == "local_visual" for h in result.state.history),
                        "route": result.state.route, "seconds": timings["recovery"],
                    }
                from app.workflow.agents import extract_layout, validate
                from app.workflow.policy import Rule
                t = time.perf_counter()
                reasons = validate(document, extract_layout(pages, document), Rule())
                timings["validation"] = time.perf_counter() - t
                if reasons:
                    document.status = "needs_review"
            t = time.perf_counter()
            out["header"] = _header(document, to_norm)
            out["members"], out["tables"] = _members(document, to_norm)
            # The KK path has no region or table detector: its table boxes are unions of member rows, so it
            # emits no layout regions and its tables are marked as not detected.
            out["status"] = document.status
            out["confidence"] = _confidence(out["header"], out["members"])
            timings["serialization"] = time.perf_counter() - t
    except Blocked:
        raise
    except Exception as exc:  # noqa: BLE001 - a failed document stays in every denominator
        out.update(failed=True, error=type(exc).__name__, status="needs_review")
    return out
