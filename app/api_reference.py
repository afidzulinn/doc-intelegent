"""OpenAPI summaries, permission requirements, and synthetic response examples."""

from __future__ import annotations

from typing import Any

DOCUMENT_ID = "10000000-0000-4000-8000-000000000001"
VERSION_ID = "10000000-0000-4000-8000-000000000002"
EVIDENCE_ID = "10000000-0000-4000-8000-000000000003"
FIELD_ID = "10000000-0000-4000-8000-000000000004"
JOB_ID = "10000000-0000-4000-8000-000000000005"
USER_ID = "10000000-0000-4000-8000-000000000006"

TAGS = [
    {"name": "Status", "description": "Status proses API dan mode offline."},
    {"name": "Autentikasi", "description": "Penerbitan token Bearer untuk akun lokal."},
    {"name": "Dokumen", "description": "Upload, versi, detail dokumen, dan akses sumber."},
    {"name": "Review", "description": "Verifikasi manual atas hasil ekstraksi."},
    {"name": "Katalog", "description": "Skema dokumen yang dikenali dan field yang dibaca."},
    {"name": "Administrasi", "description": "Operasi yang memerlukan hak administratif."},
]

ERRORS = {
    400: ("Permintaan tidak lengkap.", "Minimal satu file diperlukan"),
    401: ("Kredensial salah atau Bearer token tidak tersedia, tidak valid, atau kedaluwarsa.", "Token Bearer diperlukan"),
    403: ("Akun dicabut atau izin yang dibutuhkan tidak tersedia.", "Akses ditolak"),
    404: ("Resource tidak ditemukan atau tidak terlihat oleh akun pemanggil.", "Dokumen tidak ditemukan"),
    422: ("Validasi request atau pemeriksaan dokumen gagal.", "File kosong tidak diizinkan"),
}


def operation(
    tag: str,
    summary: str,
    description: str,
    example: dict[str, Any] | None = None,
    *,
    permission: str | None = None,
    success: int = 200,
    errors: tuple[int, ...] = (),
    response_content: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if permission:
        description = f"{description}\n\n**Izin API** `{permission}`."
        errors = (401, 403, *errors)
    content = response_content or {"application/json": {"example": example}}
    responses = {success: {"description": "Permintaan berhasil.", "content": content}}
    for code in errors:
        error_description, detail = ERRORS[code]
        error_content: dict[str, Any] = {"example": {"detail": detail}}
        if code == 422:
            error_content["schema"] = {
                "type": "object",
                "required": ["detail"],
                "properties": {"detail": {"anyOf": [
                    {"type": "string"},
                    {"type": "array", "items": {"type": "object"}},
                ]}},
            }
        responses[code] = {
            "description": error_description,
            "content": {"application/json": error_content},
        }
    return {
        "tags": [tag],
        "summary": summary,
        "description": description,
        "responses": responses,
        "openapi_extra": {"x-required-permissions": [permission] if permission else []},
    }


HEALTH = operation(
    "Status", "Periksa ketersediaan API",
    "Endpoint publik untuk mengecek proses API dan nilai mode offline. Ketersediaan database, worker, dan model diperiksa secara terpisah.",
    {"status": "ok", "offline_mode": True},
)
SYSTEM_CONFIG = operation(
    "Status", "Pengaturan sistem yang sedang dipakai",
    "Tempat penyimpanan data, pembaca tulisan (OCR), dan perangkat baca yang aktif, beserta pilihan lain yang tersedia. Hanya bisa dibuka dari komputer tempat server berjalan.",
    {"managed": True, "current": {"database": "builtin", "ocr_engine": "ppocrv5_mobile", "ocr_device": "gpu"},
     "databases": [{"id": "builtin", "label": "Bawaan", "note": "Disimpan di folder proyek.", "available": True}],
     "ocr_engines": [{"id": "ppocrv5_mobile", "label": "PP-OCRv5 mobile", "note": "Bawaan.", "available": True, "fast": True}],
     "gpu_available": True},
    errors=(403,),
)
SYSTEM_CONFIG_APPLY = operation(
    "Status", "Ganti pengaturan sistem dan mulai ulang",
    "Menyimpan pilihan tempat penyimpanan data, pembaca tulisan, dan perangkat baca, lalu memulai ulang server dengan pilihan itu. Hanya dari komputer tempat server berjalan, dan hanya bila server dijalankan lewat scripts.run_demo.",
    {"status": "restarting", "current": {"database": "docker", "ocr_engine": "ppocrv5_mobile", "ocr_device": "cpu"}},
    errors=(403, 422),
)
LOGIN = operation(
    "Autentikasi", "Masuk dan ambil token Bearer",
    "Gunakan username dan password akun lokal. Masukkan access_token ke menu Authorize di Swagger atau gunakan header `Authorization` dengan nilai `Bearer <token>`.",
    {"access_token": "TOKEN_JWT_DARI_RESPONS_LOGIN", "token_type": "bearer"},
    errors=(401, 422),
)
AUTH_ME = operation(
    "Autentikasi", "Lihat profil, izin aktif, dan halaman web yang diizinkan",
    "Mengembalikan identitas akun pemanggil, daftar izin setelah dikurangi pencabutan aktif, mode tampilan (client atau evaluator), serta daftar halaman portal yang diizinkan.",
    {
        "user_id": USER_ID, "username": "admin", "tenant_id": "exim-demo", "role": "admin",
        "permissions": ["confidential:read", "doc:read", "doc:review", "doc:upload", "pii:read_sensitive", "pii:read_unmasked"],
        "view_mode": "evaluator", "allowed_pages": ["dokumen", "alur"],
    },
    errors=(401, 403),
)

UPLOAD_BATCH = operation(
    "Dokumen", "Upload satu atau beberapa dokumen",
    "Kirim multipart/form-data dengan field files berulang. Format yang diterima adalah PDF, PNG, JPEG, WebP, dan TIFF. Respons 202 mengembalikan ID job dan dokumen untuk dipantau di detail dokumen. File yang sudah masuk antrean tetap diproses jika file berikutnya dalam batch gagal validasi.",
    {"documents": [{
        "document_id": DOCUMENT_ID, "version_id": VERSION_ID, "job_id": JOB_ID,
        "filename": "sertifikat-demo.pdf", "status": "queued", "page_count": 2,
    }]},
    permission="doc:upload", success=202, errors=(400, 422),
)
UPLOAD_VERSION = operation(
    "Dokumen", "Antrekan versi pengganti",
    "Kirim satu file melalui multipart/form-data dengan field file. Gunakan document_id yang ada dalam workspace. Worker mengaktifkan hasil versi baru setelah pemrosesan selesai.",
    {"document_id": DOCUMENT_ID, "version_id": VERSION_ID, "version_num": 2, "status": "queued"},
    permission="doc:upload", success=202, errors=(404, 422),
)

DOCUMENT_SUMMARY = {
    "document_id": DOCUMENT_ID, "filename": "sertifikat-demo.pdf", "mime_type": "application/pdf",
    "doc_type": "sertifikat", "sensitivity": "general", "status": "ready", "version": 1,
}
LIST_DOCUMENTS = operation(
    "Dokumen", "Daftar dokumen yang dapat diakses",
    "Hasil diurutkan dari dokumen terbaru dan mengikuti batas workspace serta sensitivitas akun.",
    {"documents": [DOCUMENT_SUMMARY]},
    permission="doc:read",
)
DETAIL_DOCUMENT = operation(
    "Dokumen", "Lihat status, halaman, dan hasil ekstraksi",
    "Gunakan endpoint ini untuk memantau status queued, processing, ready, needs_review, atau failed. Array fields dan kk_members mengikuti tipe dokumen dan izin. NIK disamarkan kecuali akun memiliki pii:read_unmasked.",
    {
        **DOCUMENT_SUMMARY, "active_version_id": VERSION_ID, "error_message": None,
        "pages": [{"page_num": 1, "extraction_method": "digital_text", "page_doc_type": "dokumen_umum", "status": "completed", "attempts": 1, "processing_ms": 29.4}],
        "fields": [{
            "id": FIELD_ID, "field_name": "nomor_sertifikat", "field_value": "DEMO-001", "status": "ditemukan",
            "confidence": 0.99, "page_num": 1, "bbox": [20, 40, 190, 70], "reviewed_by": None,
        }],
        "kk_members": [],
    },
    permission="doc:read", errors=(404,),
)

EVIDENCE = operation(
    "Dokumen", "Buka bukti sumber",
    "Gunakan target_id dari ID field aktif atau ID baris anggota KK. crop_png_base64 berisi potongan gambar tempat nilai dibaca, bila tersimpan dan diizinkan. Potongan dari dokumen sensitif memerlukan izin pii:read_unmasked.",
    permission="doc:read", errors=(404,),
    response_content={"application/json": {"examples": {
        "field": {"summary": "Bukti field terstruktur", "value": {
            "type": "field", "evidence_id": FIELD_ID, "document_id": DOCUMENT_ID,
            "field_name": "nomor_sertifikat", "field_value": "DEMO-001", "page_num": 1,
            "bbox": [20, 40, 190, 70], "crop_png_base64": None,
        }},
    }}},
)
DOWNLOAD = operation(
    "Dokumen", "Buka file asli versi aktif",
    "Respons berisi file biner dengan tipe media aslinya. Dokumen harus memiliki versi aktif dan status ready atau needs_review. KTP, KK, serta dokumen sensitive_pii memerlukan pii:read_unmasked.",
    permission="doc:read", errors=(404,),
    response_content={
        mime_type: {"schema": {"type": "string", "format": "binary"}}
        for mime_type in ("application/pdf", "image/png", "image/jpeg", "image/webp", "image/tiff")
    },
)
PREVIEW_PAGE = operation(
    "Dokumen", "Render pratinjau halaman dokumen sebagai PNG berizin",
    "Merender satu halaman PDF atau gambar sumber aktif menjadi PNG. Dokumen KTP, KK, dan sensitive_pii mewajibkan izin eksplisit pii:read_unmasked.",
    permission="doc:read", errors=(404,),
    response_content={"image/png": {"schema": {"type": "string", "format": "binary"}}},
)
DELETE = operation(
    "Dokumen", "Hapus dokumen secara permanen",
    "Menghapus dokumen, metadata turunannya, dan blob aktif. Operasi menghapus sumber yang dipakai indexing. Retensi cadangan berjalan terpisah.",
    {"status": "deleted", "document_id": DOCUMENT_ID, "wiped_encrypted_blobs": 4, "backup_retention_days": 30},
    permission="doc:delete", errors=(404,),
)

REVIEW = operation(
    "Review", "Verifikasi hasil ekstraksi",
    "Pilih target_type field untuk mengganti nilai field, kk_member untuk menandai baris sebagai valid, atau doc_type untuk menetapkan klasifikasi. Gunakan ID target dari detail dokumen. Simpan alasan review yang relevan.",
    {"id": FIELD_ID, "field_name": "nomor_sertifikat", "field_value": "DEMO-001", "status": "ditemukan",
     "page_num": 1, "bbox": [20, 40, 190, 70], "reviewed_by": USER_ID},
    permission="doc:review", errors=(404, 422),
)

DOCUMENT_FLOW = operation(
    "Dokumen", "Alur yang dilalui satu dokumen",
    "Langkah demi langkah dari berkas diterima sampai hasilnya siap diekspor: cara tiap halaman dibaca dan lamanya, jenis yang dikenali, nilai yang diambil, dan nilai yang menunggu dicek petugas. Dibangun dari catatan basis data, tidak ada yang dijalankan ulang.",
    {"document_id": DOCUMENT_ID, "filename": "sertifikat.pdf", "status": "ready", "ready_for_export": True, "total_ms": 2900,
     "steps": [{"id": "terima", "title": "Terima berkas", "state": "done", "detail": "PDF, 120 KB, 1 halaman. Dienkripsi sebelum disimpan.", "duration_ms": None}]},
    permission="doc:read", errors=(404,),
)
READING_IMAGE = operation(
    "Belajar dari petugas", "Gambar halaman seperti yang dibaca mesin",
    "PNG halaman setelah diluruskan dan diputar seperti saat dibaca. Kotak yang digambar di atasnya tepat dengan posisi tulisan yang tersimpan. KTP, KK, dan dokumen sensitive_pii mewajibkan izin pii:read_unmasked.",
    permission="doc:read", errors=(404,),
    response_content={"image/png": {"schema": {"type": "string", "format": "binary"}}},
)
REGION_READ = operation(
    "Belajar dari petugas", "Baca isi sebuah kotak di halaman",
    "Mengembalikan tulisan di dalam kotak dan nilainya setelah dirapikan sesuai jenis field. Tidak ada yang disimpan.",
    {"text": "ECI / LPEI / 2026 / 00582", "value": "ECI/LPEI/2026/00582", "valid": True, "confidence": 0.99, "source": "teks"},
    permission="doc:review", errors=(404, 422),
)
REGION_TEACH = operation(
    "Belajar dari petugas", "Simpan nilai dari kotak dan ingat letaknya",
    "Menyimpan nilai yang sudah dicek ke dokumen ini (membetulkan field yang ada, atau menambah field baru bila label diisi), lalu mengingat letak kotaknya untuk berkas sejenis berikutnya. Pelajaran baru untuk field yang sama menggantikan yang lama.",
    {"field": {"id": FIELD_ID, "field_name": "nomor_polis", "field_value": "ECI/LPEI/2026/00582", "status": "ditemukan", "page_num": 1},
     "lesson_id": "0c9f6d0e-4a1b-4c7e-9d55-2f6f8b1a7c10", "doc_kind": "sertifikat:polis_penjaminan"},
    permission="doc:review", errors=(404, 422),
)
LESSONS = operation(
    "Belajar dari petugas", "Daftar yang sudah diajarkan",
    "Semua pelajaran di ruang kerja pemanggil: jenis dokumen, field, asal pelajaran (kotak digambar atau koreksi ketikan), dan berapa nilai yang sudah dihasilkannya.",
    {"lessons": [{"id": "0c9f6d0e-4a1b-4c7e-9d55-2f6f8b1a7c10", "doc_kind": "sertifikat:polis_penjaminan", "field_name": "nomor_polis", "label": "Nomor polis",
                  "page_num": 1, "source": "digambar", "has_anchor": True, "used": 3, "updated_at": "2026-11-27T09:00:00+00:00"}]},
    permission="doc:read",
)
LESSON_DELETE = operation(
    "Belajar dari petugas", "Lupakan satu pelajaran",
    "Menghapus pelajaran. Nilai yang sudah tersimpan di dokumen tidak berubah; berkas berikutnya tidak lagi dibaca dengan pelajaran itu.",
    {"deleted": True}, permission="doc:review", errors=(404,),
)
FIELD_QUALITY = operation(
    "Dokumen", "Akurasi ekstraksi pada dokumen Anda",
    "Dihitung dari koreksi reviewer beserta batas bawah kredibel 95% Beta(1+benar, 1+salah), pemisahan sampel audit acak (audit_only), dan pemilahan lintas versi skema serta mesin OCR (by_version). Hanya hitungan, tanpa isi field.",
    {"overall": {"fields_reviewed": 12, "auto_accepted_total": 140, "auto_accepted_reviewed": 10, "auto_accepted_corrected": 1,
                 "auto_accepted_accuracy": 0.9, "auto_accepted_accuracy_lower_95": 0.6632,
                 "audit_sample_reviewed": 5, "audit_sample_accuracy": 1.0, "audit_sample_accuracy_lower_95": 0.607,
                 "flagged_reviewed": 2, "flagged_corrected": 1, "flagged_really_wrong_rate": 0.5,
                 "missing_filled_by_reviewer": 0, "review_coverage_of_auto_accepted": 0.0714},
     "by_document_type": [], "by_field": [], "by_version": []},
    permission="doc:read",
)
CERTIFICATE_SCHEMAS = operation(
    "Katalog", "Jenis sertifikat dan field yang dibaca",
    "Daftar 14 jenis sertifikat (transaksi ekspor-impor, legalitas usaha, agunan dan penjaminan) beserta versi skema aktif, field, jenis nilai, dan field wajib untuk tiap jenis.",
    {"schema_version": "cert-schema-2026.11-v2",
     "schemas": [{"key": "halal", "title": "Sertifikat Halal", "group": "legalitas", "default_sensitivity": "general",
                  "fields": [{"name": "nomor_sertifikat", "label": "Nomor sertifikat", "kind": "id", "required": True, "sensitive": False}]}]},
    permission="doc:read",
)
REVOKE = operation(
    "Administrasi", "Cabut izin atau akses akun",
    "Berikan user_id dari workspace yang sama. revoked_permissions berisi daftar izin yang dicabut. Lewati field ini atau isi null untuk menutup seluruh akses akun. Token aktif diperiksa kembali pada permintaan berikutnya.",
    {"status": "revoked", "user_id": USER_ID},
    permission="doc:delete", errors=(422,),
)
