"""Local Qwen readiness, independent of Docker, model downloads and GPU access."""
from __future__ import annotations

import hashlib
import os
from types import SimpleNamespace

import pytest

from app.config import settings
from app.structured import qwen
from app.worker_status import worker_status
from deploy import prepare_qwen, runtime


def test_qwen_setup_resumes_and_checks_files_before_reuse(monkeypatch, tmp_path):
    artifact = b"synthetic model bytes"
    digest = hashlib.sha256(artifact).hexdigest()
    monkeypatch.setattr(prepare_qwen, "DIRECTORY", tmp_path)
    offsets = []

    def part(name, size, start):
        offsets.append(start)
        return artifact[start:size]

    monkeypatch.setattr(prepare_qwen, "part", part)
    target = tmp_path / qwen.WEIGHTS
    partial = target.with_suffix(".gguf.partial")
    partial.write_bytes(artifact[:5])
    prepare_qwen.provision(target.name, len(artifact), digest)
    prepare_qwen.provision(target.name, len(artifact), digest)
    assert target.read_bytes() == artifact and not partial.exists() and offsets == [5]
    target.write_bytes(b"x" * len(artifact))
    with pytest.raises(ValueError, match="Integrity"):
        prepare_qwen.provision(target.name, len(artifact), digest)
    assert target.read_bytes() == b"x" * len(artifact) and offsets == [5]


def listing():
    return {"data": [{"id": qwen.MODEL}],
            "models": [{"name": qwen.MODEL, "capabilities": ["completion", "multimodal"]}]}


@pytest.fixture
def installed(monkeypatch, tmp_path):
    assert {qwen.WEIGHTS, qwen.PROJECTOR} == set(prepare_qwen.ARTIFACTS)
    monkeypatch.setattr(qwen, "DIRECTORY", tmp_path)
    for name in prepare_qwen.ARTIFACTS:
        (tmp_path / name).write_bytes(b"test")
    monkeypatch.setattr(settings, "qwen_vl_enabled", True)
    monkeypatch.setattr(runtime, "REPORT", tmp_path / "worker.json")
    monkeypatch.setenv("DOCINTEL_WORKER_STATUS", str(runtime.REPORT))
    monkeypatch.setenv("DOCINTEL_SELECTION", "cpu")
    monkeypatch.setattr("app.ocr.loaded_ocr_precision", lambda: "fp32")
    return tmp_path


def test_worker_refreshes_model_status_without_probing_from_api(monkeypatch, installed):
    requests = []

    def local(method, path, deadline, payload=None):
        requests.append((method, path, payload))
        return listing()

    monkeypatch.setattr(qwen, "_request", local)
    assert qwen.runtime_status(None)["status"] == "worker_unavailable"
    runtime.report_device()
    worker = worker_status()
    assert worker and qwen.runtime_status(worker) == {
        "model": qwen.MODEL, "enabled": True, "weights": True, "projector": True, "status": "ready"}
    assert qwen.runtime_status(worker.model_copy(update={"qwen_probe": None}))["status"] == "unverified"
    os.utime(runtime.REPORT, (0, 0))
    assert qwen.runtime_status(worker_status())["status"] == "worker_unavailable"
    monkeypatch.setattr(settings, "qwen_vl_enabled", False)
    runtime.report_device()
    assert qwen.runtime_status(worker_status())["status"] == "disabled"
    assert requests == [("GET", "/v1/models", None)]


@pytest.mark.parametrize("name,missing", [(qwen.WEIGHTS, "weights"), (qwen.PROJECTOR, "projector")])
def test_missing_or_empty_file_never_counts_as_ready(monkeypatch, installed, name, missing):
    monkeypatch.setattr(qwen, "_request", lambda *_: listing())
    runtime.report_device()
    for empty in (True, False):
        path = installed / name
        if empty:
            path.write_bytes(b"")
        else:
            path.unlink()
        report = qwen.runtime_status(worker_status())
        assert report["status"] == "missing_files" and report[missing] is False


@pytest.mark.parametrize("response,status", [
    ({"data": [{"id": "other"}]}, "wrong_model"),
    ({"data": [{"id": qwen.MODEL}]}, "vision_unavailable"),
    ({"data": [{"id": qwen.MODEL}], "models": [{"name": qwen.MODEL, "capabilities": ["completion"]}]},
     "vision_unavailable"),
    (None, "unavailable"), (TimeoutError(), "unavailable"), (ConnectionError(), "unavailable"),
])
def test_probe_failure_never_stops_ocr_or_sends_images(monkeypatch, installed, response, status):
    def request(method, *args):
        assert method == "GET"
        if isinstance(response, Exception):
            raise response
        return response

    monkeypatch.setattr(qwen, "_request", request)
    runtime.report_device()
    worker = worker_status()
    assert worker and qwen.runtime_status(worker)["status"] == status
    with pytest.raises((qwen.InvalidResponse, TimeoutError, ConnectionError)):
        qwen.select_fields(SimpleNamespace(rendered_image=object()), "ktp", 1)
