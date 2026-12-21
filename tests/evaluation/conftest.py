"""Fixtures for the evaluation tests: fictional KK ground truth and a perfect prediction built from it.

The oracle exists only to test the evaluator: a perturbed oracle has a known right answer.
"""

from __future__ import annotations

import copy

import pytest

from scripts.evaluation import dataset as D
from scripts.evaluation.entities import TABLE_A_FIELDS
from scripts.evaluation.layout import CLASSES


def render(scenario: str = "members_3", template: str = "kk-2016", seed: int = 0) -> tuple[bytes, dict]:
    return D.render_source(f"kk-test-{scenario}-{template}-{seed}", scenario, template, seed)


def oracle(truth: dict) -> dict:
    """A prediction equal to the ground truth: words, header, members, rows, tables and regions."""
    ev = truth["evidence"]

    def evidence(key: str) -> dict | None:
        e = ev.get(key)
        return {"page": e["page"], "bbox": e["bbox"]} if e else None

    header = {f: {"value": v, "status": "ditemukan", "confidence": 0.99, "evidence": evidence(f"{scope}.{f}")}
              for scope in ("header", "footer") for f, v in truth[scope].items()}
    rows = {r["row_id"]: (t, r) for t in truth["tables"] for r in t["rows"]}
    members = []
    for k, m in enumerate(truth["members"]):
        prow = {}
        for tid in ("A", "B"):
            if m["rows"].get(tid):
                t, r = rows[m["rows"][tid]]
                prow[tid] = {"page": t["page"], "bbox": r["bbox"], "printed_number": r["printed_number"]}
        fields = {f: {"value": v, "status": "ditemukan", "source": "A" if f in TABLE_A_FIELDS else "B",
                      "evidence": evidence(f"{m['member_id']}.{f}") if v is not None else None}
                  for f, v in m["fields"].items()}
        members.append({"pred_id": f"P{k + 1}", "page": prow["A"]["page"], "bbox": prow["A"]["bbox"], "status": "ditemukan",
                        "confidence": 0.99, "rows": prow, "fields": fields})
    tables = [{"table_id": t["table_id"], "page": t["page"], "bbox": t["bbox"], "detected": True,
               "rows": [{"bbox": r["bbox"], "cells": [{k: c[k] for k in ("column", "field", "text", "bbox")} for c in r["cells"]]}
                        for r in t["rows"] if not r["empty"]]} for t in truth["tables"]]
    return {"document_id": truth["document_id"], "configuration": "oracle", "status": "ready", "confidence": 0.99,
            "words": [{"page": ln["page"], "bbox": ln["bbox"], "text": ln["text"], "confidence": 0.99} for ln in truth["text_lines"]],
            "header": header, "members": members, "tables": tables,
            "regions": [{**r, "score": 1.0} for r in truth["regions"]], "region_classes": list(CLASSES),
            "recovery": None, "timings": {"total": 0.01}, "failed": False, "error": None}


@pytest.fixture
def kk():
    """kk(scenario) -> (truth, oracle prediction, pdf bytes); each call is a fresh copy."""
    def make(scenario: str = "members_3", template: str = "kk-2016", seed: int = 0):
        pdf, truth = render(scenario, template, seed)
        return truth, copy.deepcopy(oracle(truth)), pdf
    return make
