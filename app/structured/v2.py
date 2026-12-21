"""Frozen database contract for the document types added by migration 0014.

structured-1 stays as it was. Add a new version to change these column names.
"""
from __future__ import annotations

from app.structured import v1

VERSION = "structured-2"
COLUMNS = {
    "akta_lahir": (
        "nomor_akta", "nama", "jenis_kelamin", "tempat_lahir", "tanggal_lahir", "anak_ke",
        "nama_ayah", "nama_ibu", "tempat_terbit", "tanggal_terbit",
    ),
    "invoice_kesehatan": (
        "penyedia", "nomor_invoice", "tanggal_invoice", "nama_pasien", "total", "mata_uang", "jumlah_rincian",
    ),
}
REQUIRED = {"akta_lahir": ("nomor_akta", "nama", "tanggal_lahir"), "invoice_kesehatan": ("total",)}
# Invoice rows and labels differ per issuer. They live in the view's `tambahan` object under these prefixes.
DYNAMIC_PREFIXES = {"invoice_kesehatan": ("rincian.", "ringkasan.", "lain.")}

ALL_COLUMNS = {**v1.COLUMNS, **COLUMNS}
ALL_REQUIRED = {**v1.REQUIRED, **REQUIRED}


def mapping(kind: str) -> dict | None:
    if kind in v1.COLUMNS:
        return v1.mapping(kind)
    if kind not in COLUMNS:
        return None
    result = {"version": VERSION, "view": "hasil_" + kind, "columns": COLUMNS[kind],
              "required": REQUIRED.get(kind, ()), "key": ("tenant_id", "document_id", "version_id")}
    if kind in DYNAMIC_PREFIXES:
        result["dynamic"] = {"object": "tambahan", "prefixes": DYNAMIC_PREFIXES[kind]}
    return result
