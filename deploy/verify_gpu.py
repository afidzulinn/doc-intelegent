"""Read-only installation checks, without a login, job, document, or external request."""
from __future__ import annotations

import hashlib
import http.client
import json
import os
import sys


def check_models() -> None:
    # Only in the isolated setup service. Never call the download functions.
    from deploy import prepare_onnx, prepare_qwen

    for directory, (_, weights, config) in prepare_onnx.MODELS.items():
        for name, digest in (("inference.onnx", weights), ("inference.yml", config)):
            path = prepare_onnx.ROOT / directory / name
            with path.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                    raise SystemExit(f"SHA-256 tidak cocok untuk {directory}/{name}.")
    for name, (size, digest) in prepare_qwen.ARTIFACTS.items():
        prepare_qwen.verify(prepare_qwen.DIRECTORY / name, size, digest)
    print("SHA-256 OK: PP-OCRv5 mobile + Qwen3-VL-4B-Instruct.")


def local_json(port: int, path: str) -> dict:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=8)
    try:
        conn.request("GET", path)
        res = conn.getresponse()
        if res.status != 200:
            raise SystemExit(f"{path} HTTP {res.status}. Periksa status kontainer.")
        data = json.loads(res.read(65536))
        if not isinstance(data, dict):
            raise ValueError
        return data
    finally:
        conn.close()


def check_api(*, require_gpu: bool = True) -> None:
    if local_json(8080, "/health").get("offline_mode") is not True:
        raise SystemExit("API tidak dalam mode luring.")
    ready = local_json(8080, "/ready")
    expected = {"status": "ok", "worker_status": "ready", "ocr_files": "present"}
    if require_gpu:
        expected.update(backend="onnxruntime", device="gpu", fallback_reason=None)
    failed = [key for key, value in expected.items() if key not in ready or ready[key] != value]
    if not require_gpu and ready.get("device") not in ("gpu", "cpu"):
        failed.append("device")
    qwen = ready.get("qwen")
    if not isinstance(qwen, dict) or qwen.get("status") != "ready":
        failed.append("qwen.status")
    if failed:
        raise SystemExit("Periksa /ready. Pemeriksaan gagal pada " + ", ".join(failed))
    print(f"API luring. OCR siap di {ready['device'].upper()}. Qwen3-VL siap untuk gambar dan teks.")


def check_worker() -> None:
    if os.environ.get("OCR_DEVICE") != "gpu":
        raise SystemExit("Worker aktif tidak dikonfigurasi untuk GPU.")
    models = local_json(18086, "/v1/models").get("data")
    if not isinstance(models, list) or len(models) != 1 or not isinstance(models[0], dict):
        raise SystemExit("Daftar model Qwen tidak sesuai.")
    if models[0].get("id") != "Qwen3-VL-4B-Instruct":
        raise SystemExit("Periksa model Qwen yang dimuat.")
    print("Worker OK: Qwen3-VL-4B-Instruct terhubung melalui loopback.")


def main(mode: str) -> None:
    if mode in ("api", "worker", "qwen") and os.getenv("QWEN_VL_ENABLED") != "true":
        raise SystemExit("Qwen belum aktif pada " + mode + ".")
    try:
        if mode == "qwen":
            check_api(require_gpu=False)
        else:
            {"models": check_models, "api": check_api, "worker": check_worker}[mode]()
    except (OSError, ValueError, http.client.HTTPException) as exc:
        raise SystemExit(f"Pemeriksaan {mode} gagal ({type(exc).__name__}). Baca docs/instalasi-gpu.md.") from None


if __name__ == "__main__":
    main(sys.argv[1])
