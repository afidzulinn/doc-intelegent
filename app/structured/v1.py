"""Frozen database contract used by migration 0013. Add a new version to change column names."""
from __future__ import annotations

VERSION = "structured-1"
COLUMNS = {
    "ktp": (
        "nik", "nama", "tempat_lahir", "tanggal_lahir", "jenis_kelamin", "golongan_darah",
        "alamat", "rt_rw", "kelurahan_desa", "kecamatan", "kabupaten_kota", "provinsi",
        "agama", "status_perkawinan", "pekerjaan", "kewarganegaraan", "berlaku_hingga",
        "tempat_terbit", "tanggal_terbit",
    ),
    "kk": (
        "nomor_kk", "nama_kepala_keluarga", "alamat", "rt_rw", "desa_kelurahan", "kecamatan",
        "kabupaten_kota", "kode_pos", "provinsi", "tanggal_terbit",
    ),
    "npwp": ("nomor_npwp", "nik", "nama_wajib_pajak", "alamat", "kpp", "tanggal_terdaftar"),
    "sertifikat": ("tipe_sertifikat", "jenis_sertifikat", "nomor_sertifikat", "penerbit", "tanggal_terbit"),
    "dokumen_umum": ("nomor_dokumen", "tanggal_dokumen", "perihal", "departemen", "organisasi", "total", "mata_uang"),
}
MEMBER_COLUMNS = (
    "nama_lengkap", "nik", "jenis_kelamin", "tempat_lahir", "tanggal_lahir", "agama", "pendidikan",
    "jenis_pekerjaan", "golongan_darah", "status_perkawinan", "tanggal_perkawinan", "status_hubungan",
    "kewarganegaraan", "no_paspor", "no_kitap", "nama_ayah", "nama_ibu",
)
MEMBER_VIEW = "hasil_kk_anggota"
REQUIRED = {"ktp": ("nik",), "npwp": ("nomor_npwp", "nama_wajib_pajak"), "sertifikat": ("nomor_sertifikat",)}


def mapping(kind: str) -> dict | None:
    if kind not in COLUMNS:
        return None
    result = {"version": VERSION, "view": "hasil_" + kind, "columns": COLUMNS[kind],
              "required": REQUIRED.get(kind, ()), "key": ("tenant_id", "document_id", "version_id")}
    if kind == "kk":
        result["members"] = {"view": MEMBER_VIEW, "columns": MEMBER_COLUMNS, "key": "row_index"}
    return result
