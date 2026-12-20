"""Request schemas for the public HTTP API."""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from app.api_reference import DOCUMENT_ID, FIELD_ID, USER_ID


class LoginRequest(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [
        {"username": "editor-demo", "password": "PASSWORD_AKUN_ANDA"},
    ]})

    username: str = Field(description="Nama akun lokal.")
    password: str = Field(description="Password akun lokal.", json_schema_extra={"format": "password", "writeOnly": True})


class ReviewPatchRequest(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [
        {"target_type": "field", "target_id": FIELD_ID, "new_value": "DEMO-001", "reason": "Cocok dengan sumber halaman 1"},
        {"target_type": "doc_type", "target_id": DOCUMENT_ID, "new_value": "sertifikat", "reason": "Sesuai jenis dokumen pada sumber"},
    ]})

    target_type: str = Field(..., pattern="^(field|kk_member|doc_type)$", description="Jenis target yang diverifikasi.")
    target_id: str = Field(description="ID field atau anggota. Untuk doc_type, gunakan ID dokumen.")
    new_value: str = Field(description="Nilai field atau klasifikasi baru. Untuk kk_member, isi NIK 16 digit bila dikoreksi.")
    mark_missing: bool = Field(False, description="Tolak usulan opsional dokumen umum. Kirim new_value kosong.")
    reason: str = Field(default="Verified against source document", min_length=3, description="Alasan verifikasi.")
    is_audit_sample: bool = Field(
        default=False,
        description="True bila pemeriksaan berasal dari sampel audit acak untuk mengukur akurasi tanpa bias seleksi.",
    )


class RevokeAccessRequest(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [
        {"user_id": USER_ID, "revoked_permissions": ["docs:edit"]},
    ]})

    user_id: str = Field(description="ID akun pada workspace yang sama.")
    revoked_permissions: list[str] | None = Field(default=None, description="Izin yang dicabut. Null menutup akses akun.")


RelativeBox = Annotated[list[float], Field(min_length=4, max_length=4, description="Kotak [x1, y1, x2, y2] sebagai pecahan 0 sampai 1 dari lebar dan tinggi gambar halaman.")]


class RegionReadRequest(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [{"page_num": 1, "bbox": [0.42, 0.31, 0.78, 0.35], "field_name": "nomor_polis"}]})

    page_num: int = Field(ge=1, description="Nomor halaman, mulai dari 1.")
    bbox: RelativeBox
    field_name: str | None = Field(default=None, max_length=60, description="Nama field yang sedang diisi, agar format nilainya dirapikan sesuai jenisnya.")


class RegionTeachRequest(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [
        {"page_num": 1, "bbox": [0.42, 0.31, 0.78, 0.35], "value": "ECI/LPEI/2026/00582", "field_id": FIELD_ID},
        {"page_num": 1, "bbox": [0.12, 0.62, 0.55, 0.66], "value": "Tanjung Priok", "label": "Pelabuhan muat"},
    ]})

    page_num: int = Field(ge=1)
    bbox: RelativeBox
    value: str = Field(min_length=1, max_length=400, description="Nilai yang benar, setelah dicek petugas.")
    field_id: str | None = Field(default=None, description="ID field yang dibetulkan. Kosongkan untuk menambah field baru.")
    label: str | None = Field(default=None, min_length=2, max_length=60, description="Nama field baru, wajib bila field_id kosong.")


class AutoMlTrainRequest(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [
        {"trigger_reason": "manual", "target_engine": None},
        {"trigger_reason": "drift_alert", "target_engine": "ppocrv5_mobile"},
    ]})

    trigger_reason: str = Field(
        default="manual",
        pattern="^(manual|drift_alert)$",
        description="Pemicu latihan kalibrasi: manual atau drift_alert.",
    )
    target_engine: str | None = Field(
        default=None,
        max_length=64,
        description="Opsional: kunci mesin OCR target (bawaan memakai mesin versi live saat ini).",
    )
