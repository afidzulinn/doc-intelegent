"""A folder of scans as benchmark documents, one per file, in file-name order.

Such a folder usually holds real people's documents and has no answer key. Each file gets a neutral
name (the real name can carry a person's name) and is marked private, which keeps every value out
of the result file: only counts and timings are reported for it.

An answer key is optional. Put `kunci-jawaban.csv` in the folder with the columns
`berkas,nama_data,nilai` (file name, what the value is, the value as printed). With it, the
benchmark also counts how many of those values each reader got right.
"""

from __future__ import annotations

import csv
from pathlib import Path

from scripts.reading_benchmark.samples import LabelledDocument, TruthValue

KEY_FILE = "kunci-jawaban.csv"
READABLE = {".pdf", ".png", ".jpg", ".jpeg"}
SIXTEEN_DIGITS = 16


def _answer_key(folder: Path) -> dict[str, list[TruthValue]]:
    path = folder / KEY_FILE
    if not path.is_file():
        return {}
    key: dict[str, list[TruthValue]] = {}
    with path.open(encoding="utf-8-sig", newline="") as handle:
        for line in csv.DictReader(handle):
            value = (line.get("nilai") or "").strip()
            if not value:
                continue
            digits = sum(ch.isdigit() for ch in value)
            key.setdefault((line.get("berkas") or "").strip().casefold(), []).append(
                TruthValue((line.get("nama_data") or "nilai").strip(), value, value, is_identity_number=digits >= SIXTEEN_DIGITS)
            )
    return key


def folder_documents(folder: Path) -> list[LabelledDocument]:
    files = sorted((path for path in folder.iterdir() if path.suffix.lower() in READABLE), key=lambda path: path.name.casefold())
    key = _answer_key(folder)
    return [
        LabelledDocument(
            name=f"berkas-{index}",
            kind="pdf" if path.suffix.lower() == ".pdf" else "gambar",
            suffix=path.suffix.lower(),
            payload=path.read_bytes(),
            values=tuple(key.get(path.name.casefold(), ())),
            private=True,
        )
        for index, path in enumerate(files, 1)
    ]


def has_answer_key(folder: Path) -> bool:
    return (folder / KEY_FILE).is_file()
