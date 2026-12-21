"""Document types a person can ask for, and how each one is read. No document data lives here.

The markers only choose between the types a person selected. The rule classifier in
app/extractors.py still decides the type of a page when nothing was selected.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

from app.structured.v2 import ALL_COLUMNS

Sensitivity = Literal["general", "confidential", "sensitive_pii"]
# Page states that never become a document of their own.
NOT_A_DOCUMENT = ("unrecognized", "dilewati")
# The container of a split file. Nobody can select it.
MIXED = "campuran"


@dataclass(frozen=True)
class DocType:
    key: str
    title: str
    group: str
    # Sensitivity before extraction. Extraction can only raise it for identity and health types.
    sensitivity: Sensitivity
    # True when every page is a separate document (two KTP pages are two people).
    single_page: bool
    reader: str
    markers: tuple[tuple[str, float], ...] = ()
    compiled: tuple[tuple[re.Pattern[str], float], ...] = field(default=(), repr=False, compare=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "compiled", tuple((re.compile(p), w) for p, w in self.markers))

    @property
    def fields(self) -> tuple[str, ...]:
        return ALL_COLUMNS.get(self.key, ())


HEALTH_MARKERS = r"RUMAH SAKIT|\bRSU?D?\b|HOSPITAL|KLINIK|CLINIC|APOTE?I?K|PHARMACY|LABORATORIUM|OPTIK|OPTICAL|PUSKESMAS|DOKTER|PASIEN|PATIENT|DIAGNOS|RAWAT (?:INAP|JALAN)"
BILL_MARKERS = r"INVOICE|KWITANSI|KUITANSI|\bNOTA\b|TAGIHAN|BILLING|STATEMENT|RINCIAN BIAYA|DETAIL PESANAN"
TOTAL_MARKERS = r"\bTOTAL\b|JUMLAH BAYAR|AMOUNT DUE"

CATALOG: dict[str, DocType] = {t.key: t for t in (
    DocType("ktp", "KTP", "identitas", "sensitive_pii", True,
            "Aturan label KTP, validasi NIK dengan tanggal lahir dan jenis kelamin",
            ((r"\bNIK\b", 1), (r"TEMPAT/TGL", 1), (r"BERLAKU HINGGA", 1), (r"GOL\.? DARAH", 1), (r"KEWARGANEGARAAN", 0.5))),
    DocType("kk", "Kartu Keluarga", "identitas", "sensitive_pii", True,
            "Tabel anggota keluarga per baris, validasi NIK setiap anggota",
            ((r"KARTU KELUARGA", 2), (r"KEPALA KELUARGA", 1), (r"STATUS HUBUNGAN", 1), (r"NAMA ORANG TUA", 1))),
    DocType("npwp", "NPWP", "identitas", "sensitive_pii", True,
            "Aturan label NPWP, validasi format 15 atau 16 digit",
            ((r"\bNPWP\b", 2), (r"NOMOR POKOK WAJIB PAJAK", 2), (r"DIREKTORAT JENDERAL PAJAK", 1))),
    DocType("akta_lahir", "Akta kelahiran", "identitas", "sensitive_pii", True,
            "Pola kalimat kutipan akta, tanggal yang ditulis dengan kata diubah ke format tanggal",
            ((r"AKTA KELAHIRAN", 3), (r"TELAH LAHIR", 2), (r"\bANAK KE\b", 1), (r"DARI (?:AYAH|SUAMI)", 1), (r"PENCATATAN SIPIL", 0.5))),
    DocType("invoice_kesehatan", "Invoice atau kuitansi kesehatan", "kesehatan", "sensitive_pii", False,
            "Isian inti tetap, rincian tabel dengan kolom mengikuti dokumen, label lain apa adanya, pemeriksaan jumlah terhadap total",
            ((HEALTH_MARKERS, 1.5), (BILL_MARKERS, 1), (TOTAL_MARKERS, 1), (r"HARGA|CHARGES|BIAYA", 0.5))),
    DocType("sertifikat", "Sertifikat dan dokumen perdagangan", "perdagangan", "confidential", False,
            "Skema per jenis sertifikat dengan alias label, pemeriksaan urutan tanggal",
            ((r"SERTIFIKAT|CERTIFICATE", 2), (r"DITERBITKAN|ISSUED", 0.5))),
    DocType("dokumen_umum", "Dokumen umum lainnya", "umum", "confidential", False,
            "Label dan pola kalimat umum: nomor, tanggal, perihal, total, mata uang"),
)}


PERSONAL_TYPES = frozenset(key for key, spec in CATALOG.items() if spec.sensitivity == "sensitive_pii")


def parse_selection(raw: list[str] | None) -> tuple[str, ...]:
    """Normalise a selection from a form. Each item may hold several comma-separated keys."""
    keys = [part.strip().lower() for item in raw or () for part in item.split(",")]
    unknown = sorted({key for key in keys if key and key not in CATALOG})
    if unknown:
        raise ValueError("Jenis dokumen tidak dikenal: " + ", ".join(unknown))
    return tuple(dict.fromkeys(key for key in keys if key))


def marker_score(kind: str, text: str) -> float:
    up = " ".join(text.upper().split())
    return sum(weight for pattern, weight in CATALOG[kind].compiled if pattern.search(up))


def catalog_payload() -> list[dict]:
    return [{"key": t.key, "title": t.title, "group": t.group, "sensitivity": t.sensitivity,
             "single_page": t.single_page, "reader": t.reader, "fields": list(t.fields)}
            for t in CATALOG.values()]
