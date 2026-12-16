import json

from app.config import settings
from scripts.benchmark_agentic import benchmark, digital_pool


def test_paired_runs_report_only_aggregates(monkeypatch):
    monkeypatch.setattr(settings, "ocr_device", "cpu")
    pool = digital_pool()
    report = benchmark(pool[:3])
    assert set(report["summary"]) == {f"E{i}" for i in range(6)}
    assert set(report["unavailable"]) == {"E6", "E7"}
    baseline = report["summary"]["E0"]
    assert baseline["documents"] == 3 and baseline["groups"] < 3
    for row in report["summary"].values():
        assert row["fields"] == baseline["fields"] and row["pages"] == baseline["pages"]
        assert row["actions"] == 0 and row["correct_fields"] == baseline["correct_fields"]
    assert "expected" not in json.dumps(report)
    assert report["transcription_metrics"] is None
