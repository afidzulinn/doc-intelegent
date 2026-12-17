"""Explicit Docker smoke test. Adds synthetic files only to the selected development stack."""
from __future__ import annotations

from pathlib import Path
import time

import fitz
import httpx


def sample() -> tuple[bytes, bytes]:
    with fitz.open() as document:
        page = document.new_page()
        for n in range(7):
            page.insert_text((50, 75 + n * 38), "Dokumen uji untuk pemeriksaan sistem lokal dan antrean pemrosesan.", fontsize=13)
        return document.tobytes(), page.get_pixmap(dpi=132).tobytes("png")


def submit(client: httpx.Client, filename: str, data: bytes, mime: str, *, scan: bool) -> None:
    queue = client.post("/api/v1/documents/batch", files={"files": (filename, data, mime)}, data={"is_demo_data": "true"})
    queue.raise_for_status()
    doc_id = queue.json()["documents"][0]["document_id"]
    endpoint = f"/api/v1/documents/{doc_id}"
    end = time.monotonic() + 155
    while time.monotonic() < end:
        flow = client.get(endpoint + "/flow").raise_for_status().json()
        if flow["status"] in ("queued", "processing"):
            time.sleep(1)
            continue
        steps = {step["id"]: step["state"] for step in flow["steps"]}
        print(mime, flow["status"], "steps", len(steps), "ocr", steps["ocr_gpu"])
        assert len(steps) == 10 and flow["status"] in ("ready", "needs_review")
        assert steps["ocr_gpu"] == ("done" if scan else "skipped")
        client.get(endpoint).raise_for_status()
        return
    raise SystemExit("Worker timeout")


def run() -> None:
    with httpx.Client(base_url="http://127.0.0.1:8080", trust_env=False, timeout=10) as client:
        assert client.get("/health").raise_for_status().json()["offline_mode"] is True
        ready = client.get("/ready").raise_for_status().json()
        assert ready["worker_status"] == "ready"
        assert ready["device"] in {"cpu", "gpu"}
        if ready["device"] == "gpu":
            assert ready["backend"] == "onnxruntime" and ready["ocr_files"] == "present"
        print("Worker", ready["device"], ready["device_mode"], ready["fallback_reason"])
        assert client.get("/api/v1/documents").status_code in (401, 403)
        password = Path("storage/admin-password").read_text("ascii").strip()
        token = client.post("/api/v1/auth/login", json={"username":"admin","password":password}).raise_for_status().json()
        client.headers["Authorization"] = "Bearer " + token["access_token"]
        assert "alur" in client.get("/api/v1/auth/me").raise_for_status().json()["allowed_pages"]
        pdf, png = sample()
        submit(client, "synthetic.pdf", pdf, "application/pdf", scan=False)
        if ready["ocr_files"] == "present":
            submit(client, "synthetic.png", png, "image/png", scan=True)
        else:
            print("OCR test skipped: offline weights missing")


if __name__ == "__main__":
    run()
