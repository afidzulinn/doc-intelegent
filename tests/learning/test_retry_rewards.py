"""Simulated crop results and real tenant-scoped storage. Not a measure of OCR accuracy."""
import io
import json

import pytest
from PIL import Image
from sqlalchemy import text

from app import ocr
from app.agentic.contracts import Capability
from app.agentic.tools import Reading
from app.config import settings
from app.learning.retry_rewards import compare_actions
from test_local_workflow import enter, workspace  # noqa: F401


def test_compare_actions_only_nominates_a_separate_offline_test():
    def arm(action, matches, n=100, contrast=False):
        return dict(kind="dokumen_umum", field="total", engine="ppocrv5_mobile", low_contrast=contrast,
                    action=action, observations=n, matches=matches)
    assert compare_actions([])["status"] == "insufficient_data"
    assert compare_actions([arm("region_pad", 80), arm("region_contrast", 83)])["status"] == "insufficient_data"
    assert compare_actions([arm("region_pad", 5), arm("region_contrast", 99, contrast=True)])["status"] == "insufficient_data"
    report = compare_actions([arm("region_pad", 5), arm("region_contrast", 99)])
    assert report["status"] == "offline_only"
    assert report["contexts"][0]["candidate_for_test"] == "region_contrast"


@pytest.mark.parametrize(("split", "demo", "agree"), [
    ("train", False, True), ("train", False, False), ("golden_holdout", False, True), ("train", True, True),
])
def test_damaged_total_to_first_review_reward_and_revocation(workspace, pg_db, monkeypatch, split, demo, agree):
    client, worker = workspace
    enter(client)
    monkeypatch.setattr(settings, "require_human_review", True)
    monkeypatch.setattr("app.ml_loop.deterministic_label_split", lambda *_: split)
    monkeypatch.setattr("app.ingest_worker.prepare_ocr_for_page", lambda *_: None)
    monkeypatch.setattr(ocr, "preprocess_document_image", lambda image: ocr.PreprocessResult(image))
    monkeypatch.setattr("app.agentic.graph.capabilities", lambda *_: (
        Capability(action="region_pad", device="cpu", engine="ppocrv5_mobile", available=True),))
    monkeypatch.setattr("app.agentic.graph.local_reader", lambda *_: lambda *_: Reading("Total: Rp5.000.000", .92))

    def scan(image, **_):
        words = [ocr.OCRWord("PERJANJIAN EKSPOR", [20, 15, 310, 45], .98),
                 ocr.OCRWord("Total: Rp5.OOO.OOO", [21, 85, 260, 110], .5)]
        return words, ocr.PreprocessResult(image)

    monkeypatch.setattr(ocr, "run_paddle_ocr_on_image", scan)
    payload = io.BytesIO()
    Image.new("RGB", (640, 440), "white").save(payload, format="PNG")
    res = client.post("/api/v1/documents/batch", files={"files": ("retry.png", payload.getvalue(), "image/png")},
                      data={"is_demo_data": str(demo).lower()})
    item = res.json()["documents"][0]
    assert worker.process_next_job()
    doc = "/api/v1/documents/" + item["document_id"]
    field = next(f for f in client.get(doc).json()["fields"] if f["field_name"] == "total")
    assert field["field_value"] is None and field["status"] == "perlu_verifikasi"
    run = client.get(doc + "/agent-runs").json()["runs"][0]
    assert run["decision"]["recovered"] == 1 and run["history"][0]["plan"]["area_ratio"] < .05
    assert "Rp5" not in json.dumps(run)
    url = doc + "/workflow/" + item["version_id"] + "/approve"
    performance = "/api/v1/learning/strategy-performance"
    assert client.post(url).status_code == 409
    body = dict(target_type="field", target_id=field["id"], reason="checked",
                new_value="Rp5.000.000" if agree else "Rp6.000.000")
    assert client.patch(doc + "/review", json=body).status_code == 200
    assert client.get(performance).json()["feedback"]["contexts"] == []
    assert client.post(url).status_code == 200
    stats = client.get(performance).json()["feedback"]
    assert "Rp5" not in json.dumps(stats) and "Rp6" not in json.dumps(stats)
    eligible = split == "train" and not demo
    if eligible:
        arm = stats["contexts"][0]["actions"][0]
        assert arm["matches"] == int(agree) and arm["observations"] == 1
        assert stats["status"] == "insufficient_data"
    else:
        assert not stats["contexts"]
    with pg_db.owner_session() as s:
        logs = list(s.scalars(text("SELECT metadata_safe_json FROM audit_events WHERE action='agent.retry_review'")))
        assert len(logs) == int(eligible) and "Rp5" not in json.dumps(logs)
    assert client.patch(doc + "/review", json=body).status_code == 200
    assert client.post(url).status_code == 200
    assert not client.get(performance).json()["feedback"]["contexts"]
