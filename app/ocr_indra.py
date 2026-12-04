"""Indra OCR (datalab-to/indra, indra-ocr==1.2.0) as an OCR engine, CPU only.

Indra needs numpy 2 and OpenCV 5, which would break PaddleOCR in .venv, so it runs in its own
.venv-indra as a child process. `IndraPipeline` (in .venv) sends each page as PNG bytes over the
child's stdin and reads its lines back from stdout: the page never touches the disk. The child is
this same file run as a script; it imports only the standard library, numpy, OpenCV and indra_ocr.

Setup: python -m venv .venv-indra; .venv-indra\\Scripts\\pip install indra-ocr==1.2.0, then the
v1.2.0 models (math left out) in models/indra. The child runs with HF_HUB_OFFLINE=1.
"""

from __future__ import annotations

import atexit
import base64
import json
import os
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

import cv2
import numpy as np

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent
INDRA_PYTHON = REPO_ROOT / ".venv-indra" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
INDRA_MODEL_DIR = REPO_ROOT / "models" / "indra"
INDRA_FILES = ("det.onnx", "rec.onnx", "order.onnx", "meta.json")


def indra_installed() -> bool:
    return INDRA_PYTHON.is_file() and all((INDRA_MODEL_DIR / name).is_file() for name in INDRA_FILES)


class IndraPipeline:
    """Drop-in OCR pipeline with `app.ocr`'s `.predict(bgr_image)` contract."""

    def __init__(self, threads: int = 4) -> None:
        env = {**os.environ, "INDRA_OCR_MODEL_DIR": str(INDRA_MODEL_DIR), "HF_HUB_OFFLINE": "1", "PYTHONIOENCODING": "utf-8"}
        self._proc = subprocess.Popen(
            [str(INDRA_PYTHON), str(Path(__file__).resolve()), str(threads)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env=env,
            text=True,
            encoding="utf-8",
        )
        self._lock = threading.Lock()
        atexit.register(self.close)
        if not json.loads(self._readline()).get("ready"):
            raise RuntimeError("Indra tidak siap")

    def _readline(self) -> str:
        line = self._proc.stdout.readline() if self._proc.stdout else ""
        if not line:
            raise RuntimeError(f"Proses Indra berhenti (exit={self._proc.poll()})")
        return line

    def _ask(self, bgr_image: np.ndarray, **options: Any) -> dict[str, Any]:
        ok, png = cv2.imencode(".png", bgr_image)
        if not ok:
            raise ValueError("Gagal mengodekan halaman untuk Indra")
        with self._lock:
            assert self._proc.stdin is not None
            self._proc.stdin.write(json.dumps({"png": base64.b64encode(png.tobytes()).decode("ascii"), **options}) + "\n")
            self._proc.stdin.flush()
            reply = json.loads(self._readline())
        if "error" in reply:
            raise RuntimeError(f"Indra gagal membaca halaman ({reply['error']})")
        return reply

    def predict_page(self, bgr_image: np.ndarray, *, abort_if_sideways: float | None = None) -> tuple[dict[str, Any], float, bool]:
        """app.ocr's single-pass contract. A page Indra's orientation model sees as turned a quarter
        is reported as sideways, and app.ocr then reads it turned 90 and 270 degrees."""
        if abort_if_sideways is not None:
            sideways = self._ask(bgr_image, orient=True)["sideways"]
            if sideways >= abort_if_sideways:
                return {}, sideways, True
        return self.predict(bgr_image)[0]["res"], 0.0, False

    def predict(self, bgr_image: np.ndarray) -> list[dict[str, Any]]:
        reply = self._ask(bgr_image)
        texts, scores, polys, spans = [], [], [], []
        for text, conf, (x0, y0, x1, y1), word_xs in reply["lines"]:
            width = max(x1 - x0, 1.0)
            texts.append(text)
            scores.append(conf)
            polys.append(np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], dtype=float))
            spans.append([((a - x0) / width, (b - x0) / width) for a, b in word_xs])
        return [{"res": {"rec_texts": texts, "rec_scores": scores, "rec_polys": polys, "rec_word_spans": spans}}]

    def close(self) -> None:
        if self._proc.poll() is None:
            self._proc.kill()
            self._proc.wait(timeout=10)


def _serve(threads: int) -> None:
    """The child side, in .venv-indra: one JSON line in (a PNG page), one JSON line out (its lines)."""
    import indra_ocr
    from indra_ocr.pipeline import preview

    reply_to = sys.stdout
    sys.stdout = sys.stderr  # anything indra prints must not reach the reply channel
    converter = indra_ocr.load(math=False, mode="ocr", words=True, threads=threads)
    reply_to.write(json.dumps({"ready": True}) + "\n")
    reply_to.flush()
    for request in sys.stdin:
        try:
            req = json.loads(request)
            gray = cv2.imdecode(np.frombuffer(base64.b64decode(req["png"]), dtype=np.uint8), cv2.IMREAD_GRAYSCALE)
            if req.get("orient"):
                # How likely the content lies on its side, from orient.onnx on a small copy. The two
                # side classes are summed: the model is often sure the page is sideways but not which way.
                probs = converter.ocr.orientation_probs(preview(gray))
                reply_to.write(json.dumps({"sideways": 0.0 if probs is None else float(probs[1] + probs[3])}) + "\n")
                reply_to.flush()
                continue
            # The application straightens and turns the page itself, so Indra keeps it as given
            # unless the caller asks Indra to decide ("rotation": null), as diagnostics do.
            page = converter.ocr(gray, rotation=req.get("rotation", 0))
            out: dict[str, Any] = {
                "lines": [
                    [line.text, float(line.conf), [float(v) for v in line.box], [[float(w.box[0]), float(w.box[2])] for w in line.words or []]]
                    for line in page.lines
                ]
            }
        except Exception as exc:  # noqa: BLE001  (reported to the parent by type only: no page text in errors)
            out = {"error": type(exc).__name__}
        reply_to.write(json.dumps(out) + "\n")
        reply_to.flush()


if __name__ == "__main__":
    # Run as a script, this file's folder (app/) is first on sys.path; keep it from shadowing packages.
    sys.path[:] = [p for p in sys.path if p and Path(p).resolve() != HERE]
    _serve(int(sys.argv[1]) if len(sys.argv) > 1 else 4)
