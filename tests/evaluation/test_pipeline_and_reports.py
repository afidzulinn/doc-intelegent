"""Integration tests: the real KK pipeline on fictional digital PDFs, the dataset build and a full report run.

Covered elsewhere: human correction persistence (20) by tests/test_structured_results.py::
test_kk_members_have_distinct_rows_and_correction_revokes_approval, cross-tenant isolation (21) by
tests/test_db_rls_and_migrations.py, and the recovery retry bound (19) by tests/agentic/test_graph.py.
"""

from __future__ import annotations

import argparse
import csv
import json
import re

import pytest

from scripts import evaluate_document_intelligence as CLI
from scripts.evaluation import dataset as D
from scripts.evaluation import entities as E
from scripts.evaluation import predict as R
from tests.evaluation.conftest import render


def run_pipeline(scenario: str, configuration: str = "E") -> dict:
    pdf, truth = render(scenario)
    with R.configured(ocr_device="cpu"):  # 26: CPU only
        pred = R.predict(pdf, ".pdf", configuration, truth["document_id"])
    assert not pred["failed"], pred["error"]
    return E.evaluate_document(truth, pred) | {"truth": truth}


@pytest.mark.parametrize("scenario, members", [("members_3", 3), ("members_1", 1), ("members_10", 10), ("broken_lines", 5)])
def test_pipeline_finds_and_links_every_member(scenario, members):  # 1, 2, 3, 14, 26
    doc = run_pipeline(scenario)["document"]
    assert doc["member_tp"] == doc["members_predicted"] == members
    assert doc["links_correct"] == doc["links_truth"] == members and doc["contaminated"] == 0


def test_pipeline_reads_a_name_printed_on_two_lines():  # 15
    ev = run_pipeline("long_name")
    long_member = max(ev["truth"]["members"], key=lambda m: len(m["fields"]["nama_lengkap"]))
    record = next(r for r in ev["fields"] if r["owner"] == long_member["member_id"] and r["field"] == "nama_lengkap")
    assert len(long_member["fields"]["nama_lengkap"]) > 24 and record["correct"]


@pytest.mark.xfail(strict=True, reason="known gap: the KK reader does not pair table B printed on a later page")
def test_pipeline_pairs_table_b_on_the_next_page():  # 27
    doc = run_pipeline("multi_page")["document"]
    assert doc["links_correct"] == doc["links_truth"] == 6


def test_dataset_build_is_reproducible(tmp_path):  # 25, 38
    first = D.build(tmp_path / "a", wanted=("digital",), splits=("test",))
    second = D.build(tmp_path / "b", wanted=("digital",), splits=("test",))
    assert first["dataset_version"] == second["dataset_version"] and first["documents"]
    assert all(d["split"] == "test" for d in first["documents"])
    assert (tmp_path / "a" / "metadata" / "test_lock.json").exists()


def test_run_writes_every_report_file_with_masked_values(tmp_path, monkeypatch):  # 22, 41
    root = tmp_path / "kk"
    D.build(root, wanted=("digital",), splits=("test",))
    monkeypatch.setattr(CLI, "DATA", root)
    args = argparse.Namespace(split="test", variants=["digital"], configs=["A", "C", "D"], workers=[], limit=2, qwen=False,
                              unmasked=False, out=str(tmp_path / "reports"))
    run = CLI.cmd_run(args)
    names = {p.name for p in run.iterdir()}
    for name in ("config.yaml", "dataset_manifest.json", "metrics.json", "field_metrics.csv", "member_metrics.csv",
                 "document_metrics.csv", "linking_metrics.csv", "recovery_metrics.csv", "performance_metrics.csv",
                 "error_analysis.csv", "benchmark_summary.md", "evaluation_report.html", "charts"):
        assert name in names, name
    metrics = json.loads((run / "metrics.json").read_text(encoding="utf-8"))
    assert metrics["C: not evaluated"][0]["note"].startswith("NOT_EVALUATED")
    assert {t["status"] for t in metrics["targets"]} <= {"PASS", "FAIL", "INSUFFICIENT_DATA", "NOT_EVALUATED"}
    errors = list(csv.DictReader((run / "error_analysis.csv").open(encoding="utf-8")))
    assert not any(re.fullmatch(r"\d{16}", r[k] or "") for r in errors for k in ("truth", "pred"))
    assert "not real-world accuracy" in (run / "benchmark_summary.md").read_text(encoding="utf-8")
    assert json.loads((run / "config.yaml").read_text(encoding="utf-8"))["masked"] is True
