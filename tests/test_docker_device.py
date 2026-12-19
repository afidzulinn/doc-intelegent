"""Exercise device selection without loading any GPU driver or connecting to Docker."""
from __future__ import annotations

import ctypes
import os
from pathlib import Path
import shutil
import subprocess
import sys
from types import SimpleNamespace

import numpy as np
import pytest

from app import ocr, ocr_gpu
from app.config import settings
from app.worker_status import MAX_AGE_SECONDS, WorkerStatus, worker_status
from deploy import gpu_probe, runtime
from deploy.requirements import check_runtime, requirements


def test_wheels_are_exclusive():
    cpu = requirements("onnxruntime")
    gpu = requirements("onnxruntime", "gpu")
    assert [x for x in cpu if x.startswith("onnxruntime")] == ["onnxruntime==1.22.1"]
    assert [x for x in gpu if x.startswith("onnxruntime")] == ["onnxruntime-gpu[cuda,cudnn]==1.22.0"]
    with pytest.raises(ValueError):
        requirements("paddle", "gpu")


def test_transitive_cpu_runtime_breaks_gpu_build(monkeypatch):
    packages = [SimpleNamespace(name="onnxruntime-gpu")]
    monkeypatch.setattr("importlib.metadata.distributions", lambda: packages)
    check_runtime("onnxruntime", "gpu")
    packages.append(SimpleNamespace(name="onnxruntime"))
    with pytest.raises(RuntimeError, match="ONNX"):
        check_runtime("onnxruntime", "gpu")


@pytest.mark.parametrize("arch,code,count,detected", [
    ("x86_64", 0, 1, True), ("x86_64", 0, 0, False), ("x86_64", 35, 1, False),
    ("aarch64", 0, 1, False), ("x86_64", None, 1, False),
])
def test_driver_probe(monkeypatch, arch, code, count, detected):
    def driver(_):
        if code is None:
            raise OSError("no driver")

        def get_count(pointer):
            ctypes.cast(pointer, ctypes.POINTER(ctypes.c_int))[0] = count
            return 0

        return SimpleNamespace(cuInit=lambda flags: code, cuDeviceGetCount=get_count)

    monkeypatch.setenv("OCR_BACKEND", "onnxruntime")
    monkeypatch.setattr(gpu_probe.platform, "machine", lambda: arch)
    monkeypatch.setattr(ocr_gpu.ctypes, "CDLL", driver)
    assert gpu_probe.cuda_available() is detected
    monkeypatch.setenv("OCR_BACKEND", "paddle")
    assert not gpu_probe.cuda_available()


def test_worker_checks_driver_before_entering_native_code(monkeypatch):
    fake = SimpleNamespace(get_available_providers=lambda: [ocr_gpu.CUDA_PROVIDER],
                           InferenceSession=lambda *a, **kw: pytest.fail("unsafe native call"))
    monkeypatch.setitem(sys.modules, "onnxruntime", fake)
    monkeypatch.setattr(ocr_gpu, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setattr(ocr_gpu, "linux_cuda_available", lambda: False)
    with pytest.raises(ocr_gpu.CudaDriverUnavailable):
        ocr_gpu.require_gpu(Path("model.onnx"))
    with pytest.raises(ocr_gpu.CudaDriverUnavailable):
        ocr_gpu.cuda_session(Path("model.onnx"), None, 128)


def test_cuda_session_rejects_silent_cpu_fallback(monkeypatch):
    monkeypatch.setattr(ocr_gpu, "linux_cuda_available", lambda: True)
    calls = []
    providers = [ocr_gpu.CPU_PROVIDER]
    session = SimpleNamespace(get_providers=lambda: providers, disable_fallback=lambda: calls.append(True))
    fake = SimpleNamespace(InferenceSession=lambda *args, **opts: session)
    monkeypatch.setitem(sys.modules, "onnxruntime", fake)
    monkeypatch.setattr(ocr_gpu, "expose_cuda_libraries", lambda: None)
    with pytest.raises(RuntimeError, match="CUDA"):
        ocr_gpu.cuda_session(Path("model.onnx"), None, 128)
    providers.insert(0, ocr_gpu.CUDA_PROVIDER)
    assert ocr_gpu.cuda_session(Path("model.onnx"), None, 128) is session
    assert calls == [True]


def test_synthetic_probe_must_run_before_claim(monkeypatch):
    scores = []
    pipeline = SimpleNamespace(predict=lambda image: [{"res": {"rec_scores": scores}}])
    monkeypatch.setattr(ocr, "_OCR_INSTANCE", SimpleNamespace(pipeline=pipeline, device="gpu"))
    monkeypatch.setattr(settings, "ocr_device", "gpu")
    monkeypatch.setattr(runtime.signal, "signal", lambda *_: None)
    monkeypatch.setattr("app.ingest_worker.IngestWorker", lambda **kwargs: pytest.fail("job claim before warm-up"))
    with pytest.raises(SystemExit, match="CUDA"):
        runtime.start_worker(None, None)
    scores.append(1)
    ocr.warm_up_gpu()


def test_page_oom_retries_on_cpu_once_and_keeps_gpu_for_next_page(monkeypatch):
    class Pipeline:
        def predict_page(self, *args, **kwargs):
            raise RuntimeError("CUDA out of memory")

    result = ({}, 0.0, False)
    fallback = SimpleNamespace(predict_page=lambda *args, **kwargs: result)
    loaded = SimpleNamespace(device="gpu", pipeline=Pipeline(), cpu_fallback=None)
    monkeypatch.setattr(ocr, "_OCR_INSTANCE", loaded)
    monkeypatch.setattr(ocr, "_GPU_FALLBACK_PAGES", 0)
    monkeypatch.setattr(ocr, "load_cpu_copy", lambda inst: fallback)
    assert ocr._predict_page(np.zeros((32, 64, 3), np.uint8)) == result
    assert ocr.gpu_fallback_pages() == 1 and loaded.device == "gpu"


@pytest.mark.parametrize("selected,device,mode,reason", [
    ("cpu", "cpu", "cpu", None), ("gpu", "gpu", "gpu", None), ("auto", "gpu", "auto", None),
    ("gpu_unavailable", "cpu", "auto", "gpu_unavailable"),
    ("gpu_start_failed", "cpu", "auto", "gpu_start_failed"),
])
def test_report_is_live_and_does_not_relabel_old_jobs(monkeypatch, tmp_path, selected, device, mode, reason):
    path = tmp_path / "worker-device.json"
    monkeypatch.setattr(runtime, "REPORT", path)
    monkeypatch.setattr(settings, "ocr_device", device)
    monkeypatch.setenv("DOCINTEL_SELECTION", selected)
    monkeypatch.setenv("DOCINTEL_WORKER_STATUS", str(path))
    monkeypatch.setattr(ocr, "_OCR_INSTANCE", None)
    monkeypatch.setattr(ocr, "loaded_ocr_precision", lambda: "fp32")
    assert worker_status() is None
    runtime.report_device()
    monkeypatch.setattr(settings, "ocr_device", "cpu")  # API
    status = worker_status()
    assert status and (status.device, status.device_mode, status.fallback_reason) == (device, mode, reason)
    assert ocr.reader_configuration() == (device, "fp32")
    assert ocr.reader_configuration("cpu-old") == ("cpu", "fp32")
    assert ocr.reader_configuration("gpu-fp16-old") == ("gpu", "fp16")
    os.utime(path, (0, 0))
    assert worker_status() is None
    path.write_text("{}", encoding="utf-8")
    assert worker_status() is None


def test_worker_status_uses_exact_file_time_at_freshness_boundaries(monkeypatch, tmp_path):
    path = tmp_path / "worker.json"
    monkeypatch.setenv("DOCINTEL_WORKER_STATUS", str(path))
    report = WorkerStatus(engine=settings.ocr_engine, backend=settings.ocr_backend, device="cpu",
                          precision="fp32", device_mode="cpu", fallback_reason=None, gpu_fallback_pages=0)
    report.publish(path)
    modified_ns = path.stat().st_mtime_ns
    limit = MAX_AGE_SECONDS * 1_000_000_000
    for age, expected in ((-1, None), (0, report), (limit, report), (limit + 1, None)):
        clock = SimpleNamespace(time_ns=lambda now=modified_ns + age: now)
        monkeypatch.setattr("app.worker_status.time", clock)
        assert worker_status() == expected


@pytest.mark.parametrize("mode,probe,gpu,expected,success", [
    ("auto", 0, 0, ["api", "probe", "gpu"], True),
    ("auto", 1, 0, ["api", "probe", "cpu"], True),
    ("auto", 0, 1, ["api", "probe", "gpu", "cpu"], True),
    ("cpu", 0, 0, ["api", "cpu"], True),
    ("gpu", 1, 0, ["api", "probe"], False),
    ("gpu", 0, 1, ["api", "probe", "gpu"], False),
])
@pytest.mark.parametrize("qwen", ["0", "1"])
def test_offline_launcher(monkeypatch, mode, probe, gpu, expected, success, qwen):
    shell = shutil.which("sh")
    if not shell and os.name == "nt" and shutil.which("git"):
        shell = Path(shutil.which("git")).parents[1] / "bin/sh.exe"
    if not shell or not Path(shell).is_file():
        pytest.skip("POSIX shell missing")
    monkeypatch.setenv("PROBE_CODE", str(probe))
    monkeypatch.setenv("GPU_CODE", str(gpu))
    # Do not let the presence of downloaded weights change what this test covers.
    monkeypatch.setenv("DOCINTEL_QWEN", qwen)
    # Only a shell function handles the docker command. No socket, images or volumes.
    script = r"""
    docker() {
        case "$DOCINTEL_QWEN:$*" in
            1:*compose.qwen.yaml*) ;;
            0:*compose.qwen.yaml*) exit 12 ;;
            0:*) ;;
            *) exit 13 ;;
        esac
        case "$*" in
            *--build*) exit 9 ;;
            *--pull\ never*) ;;
            *) exit 10 ;;
        esac
        case "$*" in
            *gpu-check*) echo call:probe; return "$PROBE_CODE" ;;
            *compose.gpu.yaml*worker) echo call:gpu; return "$GPU_CODE" ;;
            *worker) echo call:cpu ;;
            *"db api qwen") test "$DOCINTEL_QWEN" = 1 || exit 14; echo call:api ;;
            *"db api") test "$DOCINTEL_QWEN" = 0 || exit 15; echo call:api ;;
            *) exit 11 ;;
        esac
    }
    . ./start.sh
    """
    run = subprocess.run([str(shell), "-c", script, "start.sh", mode, "--offline"],
                         capture_output=True, text=True, timeout=20)
    assert (run.returncode == 0) == success, run.stderr
    assert [x[5:] for x in run.stdout.splitlines() if x.startswith("call:")] == expected
