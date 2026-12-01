"""A handful of labelled samples saved as pictures next to what the application read from them.

Only made-up samples are used (dummy KTP, invented families, synthetic certificates), so the
pictures may be shown. The portrait on a KTP is covered in the saved picture (the reading itself
is done on the untouched file). Real scans are never written out by this module.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from scripts.reading_benchmark.runs import read_with_application
from scripts.reading_benchmark.samples import LabelledDocument, labelled_documents

MAX_SIDE = 1400
JPEG_QUALITY = 85
COVER_COLOUR = (150, 150, 150)
# Where the portrait sits on a KTP card (share of width and height); always covered, detected faces are added to it
PORTRAIT_AREA = (0.67, 0.21, 0.95, 0.67)
# (what to look for in the sample name, why it is shown)
WANTED = (
    ("KTP foto perspektif", "KTP difoto miring dari samping"),
    ("KTP buram", "KTP buram"),
    ("KTP resolusi rendah", "KTP beresolusi rendah"),
    ("KTP silau", "KTP terkena pantulan cahaya"),
    ("KK 2 anggota", "Kartu Keluarga, tabel kecil"),
    ("KK 5 anggota", "Kartu Keluarga, tabel padat"),
    ("Sertifikat coo_ska-id-colon", "Sertifikat berbahasa Indonesia, label dan nilai sebaris"),
    ("Sertifikat polis_penjaminan-id-stacked", "Polis penjaminan, nilai di bawah label"),
)


def _chosen(documents: list[LabelledDocument]) -> list[tuple[int, LabelledDocument, str]]:
    picked = []
    for wanted, reason in WANTED:
        match = next(((i, doc) for i, doc in enumerate(documents, 1) if doc.name == wanted), None)
        if match:
            picked.append((*match, reason))
    return picked


def _cover_portrait(image: np.ndarray) -> np.ndarray:
    """Grey out the portrait on an identity card: the dummy cards carry photographs of real faces."""
    height, width = image.shape[:2]
    detector = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    faces = detector.detectMultiScale(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY), scaleFactor=1.1, minNeighbors=4, minSize=(width // 12, width // 12))
    # A real portrait is a modest box on the right half; larger or left-side hits are false detections
    boxes = [(x - w // 4, y - h // 3, x + w + w // 4, y + h + h // 3) for x, y, w, h in faces if x > width * 0.5 and w < width * 0.3]
    left, top, right, bottom = PORTRAIT_AREA
    boxes.append((int(left * width), int(top * height), int(right * width), int(bottom * height)))
    covered = image.copy()
    for x1, y1, x2, y2 in boxes:
        cv2.rectangle(covered, (max(x1, 0), max(y1, 0)), (min(x2, width), min(y2, height)), COVER_COLOUR, thickness=-1)
    return covered


def _save_picture(document: LabelledDocument, target: Path) -> tuple[int, int]:
    image = cv2.imdecode(np.frombuffer(document.payload, dtype=np.uint8), cv2.IMREAD_COLOR)
    height, width = image.shape[:2]
    if document.kind == "ktp":
        image = _cover_portrait(image)
    scale = min(1.0, MAX_SIDE / max(height, width))
    if scale < 1.0:
        image = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    cv2.imwrite(str(target), image, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
    return width, height


def build_showcase(picture_dir: Path, result_file: Path) -> list[dict[str, Any]]:
    """Read the chosen samples through the application and save picture, values and outcome for each."""
    picture_dir.mkdir(parents=True, exist_ok=True)
    chosen = _chosen(labelled_documents())
    run = read_with_application([document for _, document, _ in chosen])
    entries = []
    for (position, document, reason), row in zip(chosen, run["documents"]):
        picture = picture_dir / f"sampel-{position:02d}.jpg"
        width, height = _save_picture(document, picture)
        entries.append({
            "position": position, "name": document.name, "kind": document.kind, "reason": reason, "picture": picture.name,
            "pixels": [width, height], "pages": 1, "seconds": row["seconds"], "status": row["status"], "values": row["values"],
        })
    result_file.write_text(json.dumps({"reader": run["model"], "device": run["device"], "samples": entries}, ensure_ascii=False, indent=2), encoding="utf-8")
    return entries
