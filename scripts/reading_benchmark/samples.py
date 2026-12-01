"""The labelled documents the benchmark reads, in one fixed order.

All of them are made-up data with an answer key: dummy KTP photos that were distorted on purpose,
scanned family cards filled with invented families, and certificates printed then degraded to look
like photocopies. They stand in for real scans, which have no answer key. The order mixes the three
kinds so that the first n documents are always a mix.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from itertools import cycle
from typing import Any

import numpy as np

from app.certificate_samples import SPECS, CertificateSample, all_samples, render_pdf
from app.config import REPO_ROOT
from scripts.evaluate_certificate_schemas import SCAN_SEED, degrade_to_scan

MESSY_MANIFEST = REPO_ROOT / "dataset" / "messy" / "manifest_messy.json"
KIND_ORDER = ("ktp", "sertifikat", "ktp", "kk", "ktp", "sertifikat")  # repeated: 3 KTP, 2 certificates, 1 KK
CERTIFICATES_IN_POOL = 20
KIND_LABELS = {"ktp": "KTP", "kk": "Kartu Keluarga", "sertifikat": "Sertifikat"}


@dataclass(frozen=True)
class TruthValue:
    """One value the page carries: what the application should store and how it is printed."""

    field: str
    expected: str
    printed: str | None  # None when the value is not printed as such (for example the certificate type)
    row: int | None = None  # family-card row the value belongs to
    is_identity_number: bool = False


@dataclass(frozen=True)
class LabelledDocument:
    name: str
    kind: str
    suffix: str
    payload: bytes
    values: tuple[TruthValue, ...]
    private: bool = False  # a real person's document: nothing but counts and timings may leave the process


def _day_first(iso: str) -> str:
    year, month, day = iso.split("-")
    return f"{day}-{month}-{year}"


def _ktp(entry: dict[str, Any]) -> LabelledDocument:
    truth = entry["ground_truth"]
    path = REPO_ROOT / entry["file"]
    return LabelledDocument(
        name=f"KTP {entry['variant'].replace('_', ' ')}",
        kind="ktp",
        suffix=path.suffix.lower(),
        payload=path.read_bytes(),
        values=(
            TruthValue("nik", truth["nik"], truth["nik"], is_identity_number=True),
            TruthValue("nama", truth["nama"], truth["nama"]),
            TruthValue("tanggal_lahir", truth["tanggal_lahir"], _day_first(truth["tanggal_lahir"])),
        ),
    )


def _kk(entry: dict[str, Any]) -> LabelledDocument:
    path = REPO_ROOT / entry["file"]
    members = json.loads((REPO_ROOT / entry["annotation_file"]).read_text(encoding="utf-8"))["members"]
    values: list[TruthValue] = []
    for member in members:
        row = int(member["row_index"])
        values += [
            TruthValue("nik", member["nik"], member["nik"], row, is_identity_number=True),
            TruthValue("nama_lengkap", member["nama_lengkap"], member["nama_lengkap"], row),
            TruthValue("tanggal_lahir", member["tanggal_lahir"], member.get("tanggal_lahir_display") or _day_first(member["tanggal_lahir"]), row),
        ]
    return LabelledDocument(f"KK {len(members)} anggota", "kk", path.suffix.lower(), path.read_bytes(), tuple(values))


def _certificate(sample: CertificateSample, rng: np.random.Generator) -> LabelledDocument:
    printed = {row[0]: (row[3] if sample.language == "id" else row[4]) for row in SPECS[sample.schema_key][2]}
    values = tuple(TruthValue(name, expected, printed.get(name)) for name, expected in sample.expected.items())
    return LabelledDocument(f"Sertifikat {sample.name}", "sertifikat", ".jpg", degrade_to_scan(render_pdf(sample), rng), values)


def _spread_over_variants(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Reorder distorted KTP so that neighbours have different kinds of damage."""
    by_variant: dict[str, list[dict[str, Any]]] = {}
    for entry in entries:
        by_variant.setdefault(entry["variant"], []).append(entry)
    longest = max(len(group) for group in by_variant.values())
    return [group[i] for i in range(longest) for group in by_variant.values() if i < len(group)]


def _chosen_certificates() -> tuple[list[CertificateSample], CertificateSample]:
    """Twenty certificates covering every type, language and layout, plus one outside the pool for warm-up."""
    samples = all_samples()
    types = list(SPECS)
    picked = [samples[4 * index + index % 4] for index in range(len(types))]
    picked += [samples[4 * index + (index + 2) % 4] for index in range(CERTIFICATES_IN_POOL - len(picked))]
    spare = next(sample for sample in samples if sample not in picked)
    return picked, spare


def warmup_document() -> LabelledDocument:
    """A scan that is not in the pool, read once before timing so model loading is not counted."""
    return _certificate(_chosen_certificates()[1], np.random.default_rng(SCAN_SEED + 1))


def labelled_documents() -> list[LabelledDocument]:
    manifest = json.loads(MESSY_MANIFEST.read_text(encoding="utf-8"))["documents"]
    rng = np.random.default_rng(SCAN_SEED)
    by_kind = {
        "ktp": iter([_ktp(e) for e in _spread_over_variants([d for d in manifest if d["category"] == "ktp_distorsi"])]),
        "kk": iter([_kk(d) for d in manifest if d["category"] == "kk_pindai"]),
        "sertifikat": iter([_certificate(sample, rng) for sample in _chosen_certificates()[0]]),
    }
    ordered: list[LabelledDocument] = []
    for kind in cycle(KIND_ORDER):
        document = next(by_kind[kind], None)
        if document is None:
            break
        ordered.append(document)
    return ordered
