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
    {"name": "Dokumen", "description": "Upload, versi, detail dokumen, ekspor, dan akses sumber."},
    {"name": "Review", "description": "Antrean tinjauan petugas, audit acak, dan verifikasi manual atas hasil ekstraksi."},
    {"name": "Operasional", "description": "Ringkasan antrean, kecepatan baca, perangkat keras, dan tolok ukur terukur."},
    {"name": "AutoML", "description": "Siklus Read -> Learn -> Release: label store, drift, evaluasi golden set, shadow run, rilis, dan rollback."},
    {"name": "Katalog", "description": "Skema dokumen yang dikenali dan field yang dibaca."},
    {"name": "Administrasi", "description": "Operasi yang memerlukan hak administratif."},
]

ERRORS = {
    400: ("Permintaan tidak lengkap.", "Minimal satu file diperlukan"),
    401: ("Kredensial salah atau Bearer token tidak tersedia, tidak valid, atau kedaluwarsa.", "Token Bearer diperlukan"),
    403: ("Akun dicabut atau izin yang dibutuhkan tidak tersedia.", "Akses ditolak"),
    404: ("Resource tidak ditemukan atau tidak terlihat oleh akun pemanggil.", "Dokumen tidak ditemukan"),
    409: ("Status alur atau gerbang pengaman belum terpenuhi.", "Gerbang pengaman belum terpenuhi"),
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
        "view_mode": "evaluator", "allowed_pages": ["ringkasan", "dokumen", "tinjauan", "siklus", "alur"],
    },
    errors=(401, 403),
)

UPLOAD_BATCH = operation(
    "Dokumen", "Upload satu atau beberapa dokumen",
    "Kirim multipart/form-data dengan field files berulang. Gunakan PDF, PNG dan WebP statis, JPEG, TIFF satu atau banyak halaman, DOCX atau XLSX. Teks dan tabel Office dikonversi ke PDF lokal. Respons 202 mengembalikan ID job dan dokumen. Berkas yang sudah masuk antrean tetap diproses jika berkas berikutnya gagal validasi.",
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
    "Merender satu halaman dari versi aktif menjadi PNG. Gunakan version_id untuk mencegah perpindahan versi saat meninjau beberapa halaman. KTP, KK, dan sensitive_pii memerlukan izin pii:read_unmasked.",
    permission="doc:read", errors=(404,),
    response_content={"image/png": {"schema": {"type": "string", "format": "binary"}}},
)
DELETE = operation(
    "Dokumen", "Hapus dokumen secara permanen",
    "Menghapus dokumen, metadata turunannya, dan blob aktif. Operasi menghapus sumber yang dipakai indexing. Retensi cadangan berjalan terpisah.",
    {"status": "deleted", "document_id": DOCUMENT_ID, "wiped_encrypted_blobs": 4, "backup_retention_days": 30},
    permission="doc:delete", errors=(404,),
)
EXPORT_DOCUMENT = operation(
    "Dokumen", "Ekspor hasil ekstraksi dokumen sebagai JSON, CSV atau XLSX",
    "Mengunduh hasil ekstraksi beserta halaman dan koordinat bukti. Nilai PII disamarkan otomatis kecuali akun memiliki izin pii:read_unmasked.",
    permission="doc:read",
    errors=(404, 422),
    response_content={
        "application/json": {"example": {"document_id": DOCUMENT_ID, "filename": "sertifikat-demo.pdf", "fields": []}},
        "text/csv": {"schema": {"type": "string", "format": "binary"}},
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": {"schema": {"type": "string", "format": "binary"}},
    },
)
OPS_OVERVIEW = operation(
    "Operasional", "Ringkasan operasional antrean, mutu, perangkat keras, dan tolok ukur",
    "Menggabungkan hitungan nyata dari basis data PostgreSQL, profil perangkat keras lokal, dan hasil tolok ukur terukur dari benchmarks/results tanpa data pribadi.",
    {"queue": {"queued": 0, "processing": 0, "ready": 10, "needs_review": 2, "failed": 0, "total_documents": 12, "total_pages": 18, "active_workers": 1, "avg_ms_per_page": 194.0, "avg_ms_per_document": 291.0}},
    permission="doc:read",
)
REVIEW_QUEUE = operation(
    "Review", "Antrean tinjauan petugas dan sampel spot check acak",
    "mode=flagged menampilkan field dan baris KK berstatus perlu_verifikasi. mode=spot_check mengambil sampel dari nilai yang diterima otomatis untuk audit berkala.",
    {"mode": "flagged", "total_open_flagged": 2, "total_eligible_spot_check": 14, "items": []},
    permission="doc:read",
    errors=(422,),
)
ML_OVERVIEW = operation(
    "AutoML", "Status siklus Read -> Learn -> Release, drift, label store, dan registri model",
    "Menampilkan pemantauan drift nyata, jumlah label latih vs golden holdout, daftar versi model beserta hasil Gerbang 1 dan Gerbang 2, serta ringkasan shadow run aktif.",
    {"drift": {"status": "normal", "should_trigger_retrain": False, "trigger_reasons": []}, "label_store": {"total_labels": 0}, "registry": [], "recent_runs": [], "shadow_summary": {"active_version_id": None, "documents_compared": 0, "ready_to_promote": False}},
    permission="doc:read",
)
ML_TRAIN = operation(
    "AutoML", "Jalankan AutoML kalibrasi ambang dan evaluasi Gerbang 1",
    "Mengoptimalkan ambang review hanya pada split train di training_labels, lalu langsung menguji kandidat pada golden holdout (Gerbang 1) tanpa menyentuh model live.",
    {"run": {"id": JOB_ID, "status": "completed", "safeguard_passed": True}, "candidate": {"id": VERSION_ID, "version_tag": "ppocrv5_mobile-fp16-v2", "status": "candidate"}},
    permission="doc:review",
    errors=(422,),
)
ML_EVALUATE = operation(
    "AutoML", "Evaluasi ulang kandidat pada Frozen Golden Set (Gerbang 1)",
    "Menjalankan evaluasi Gerbang 1 secara deterministik terhadap golden holdout dan menyimpan hasil golden_eval_json.",
    {"version": {"id": VERSION_ID, "status": "candidate"}, "golden_eval": {"passed": True, "wrong_values_passed": 0}},
    permission="doc:review",
    errors=(404,),
)
ML_SHADOW = operation(
    "AutoML", "Aktifkan Shadow Run non-destruktif (Gerbang 2)",
    "Memerlukan Gerbang 1 lulus dengan 0 nilai salah lolos. Membandingkan kandidat dengan model live pada dokumen terbaru tanpa mengubah hasil live.",
    {"version": {"id": VERSION_ID, "status": "shadow"}, "shadow_summary": {"documents_compared": 5, "mean_agreement_rate": 0.96, "ready_to_promote": True}},
    permission="doc:review",
    errors=(404, 409),
)
ML_DEPLOY = operation(
    "AutoML", "Promosikan versi model ke produksi (live)",
    "Menegakkan dua gerbang pengaman: Gerbang 1 lulus (0 salah lolos) dan Gerbang 2 shadow run aktif. Memindahkan versi live lama ke archived untuk rollback satu langkah.",
    {"deployed": {"id": VERSION_ID, "status": "live"}, "archived_version_id": DOCUMENT_ID},
    permission="doc:review",
    errors=(404, 409),
)
ML_ROLLBACK = operation(
    "AutoML", "Rollback satu langkah ke versi model live sebelumnya",
    "Mengembalikan versi induk atau versi archived terakhir menjadi live dan menandai versi aktif saat ini sebagai rolled_back.",
    {"restored": {"id": DOCUMENT_ID, "status": "live"}, "rolled_back_version_id": VERSION_ID},
    permission="doc:review",
    errors=(409,),
)

REVIEW = operation(
    "Review", "Verifikasi hasil ekstraksi",
    "Pilih target_type field untuk mengganti nilai field, kk_member untuk menandai baris sebagai valid, atau doc_type untuk menetapkan klasifikasi. Gunakan ID target dari detail dokumen. Simpan alasan review yang relevan.",
    {"id": FIELD_ID, "field_name": "nomor_sertifikat", "field_value": "DEMO-001", "status": "ditemukan",
     "page_num": 1, "bbox": [20, 40, 190, 70], "reviewed_by": USER_ID},
    permission="doc:review", errors=(404, 422),
)

DOCUMENT_FLOW = operation(
    "Dokumen", "Alur 10 langkah dan posisi siklus model satu dokumen",
    "Menampilkan 10 langkah pemrosesan berkas (5 tahap pembacaan dengan hanya OCR pada GPU, 5 tahap pemahaman dan pemeriksaan di CPU) serta keterhubungannya dengan siklus 1 Baca, 2 Belajar, dan 3 Rilis (Tinjauan Petugas, Spot Check, Label Store, Shadow Run, dan Registri Model). Dibangun dari catatan basis data, tidak ada yang dijalankan ulang.",
    {
        "document_id": DOCUMENT_ID,
        "filename": "sertifikat.pdf",
        "doc_type": "sertifikat",
        "status": "ready",
        "ready_for_export": True,
        "total_ms": 2900,
        "steps": [
            {
                "id": "unggah",
                "step_number": 1,
                "phase": "pembacaan",
                "compute": "cpu",
                "title": "Upload",
                "subtitle": "PDF, PNG, JPEG, WebP, TIFF, DOCX, XLSX",
                "state": "done",
                "detail": "PDF, 120 KB, 1 page.",
                "duration_ms": None,
            }
        ],
        "loop_trace": {
            "live_model_version": "ppocrv5_mobile-fp16-v1",
            "live_review_threshold": 0.82,
            "ocr_summary": "PP-OCRv5 mobile (FP16, GPU)",
            "ocr_device": "gpu",
            "auto_accepted_values": 7,
            "flagged_values_open": 0,
            "officer_reviews_count": 0,
            "spot_checks_count": 0,
            "labels_recorded": 0,
            "label_split": "train",
            "shadow_comparison": None,
        },
    },
    permission="doc:read", errors=(404,),
)
READING_IMAGE = operation(
    "Belajar dari petugas", "Gambar halaman seperti yang dibaca mesin",
    "PNG halaman seperti saat dibaca. Jika posisi cocok, X-Reading-Width dan X-Reading-Height memberi ukuran "
    "dalam satuan koordinat isian. Tanpa kedua header, tampilkan halaman tanpa penanda. Kirim version_id "
    "untuk memeriksa versi aktif. KTP, KK, NPWP dan dokumen sensitive_pii memerlukan izin pii:read_unmasked.",
    permission="doc:read", errors=(404, 409),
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
DOCUMENT_TYPES = operation(
    "Katalog", "Jenis dokumen yang bisa dipilih saat unggah",
    "Kunci untuk field `doc_types` pada unggahan, beserta kelompok, sensitivitas, cara baca dan kolom keluaran. Tanpa pilihan, jenis ditentukan otomatis dan berkas tidak dipecah.",
    {"types": [{"key": "akta_lahir", "title": "Akta kelahiran", "group": "identitas", "sensitivity": "sensitive_pii",
                "single_page": True, "reader": "Pola kalimat kutipan akta", "fields": ["nomor_akta", "nama"]}]},
    permission="doc:read",
)
EVALUATION_LATEST = operation(
    "Mutu", "Hasil evaluasi terbaru",
    "Metrik keseluruhan dan status target dari run terbaru `scripts/evaluate_document_intelligence.py`, tanpa rincian per kelompok. Nilainya diukur pada dataset di `dataset`; bila `data_kind` sintetis, angka ini bukan akurasi dunia nyata. Tanpa run, `run` bernilai null.",
    {"run": "run_20261221T084332Z", "config": {"split": "test", "primary_configuration": "F"},
     "dataset": {"dataset_version": "6ce14e4e3aa165de", "data_kind": "synthetic (fictional values)"},
     "targets": [{"metric": "field_exact_match", "operator": ">=", "target": 0.98, "score": 0.79, "status": "FAIL"}],
     "groups": {"F: L4 fields": [{"name": "field_exact_match", "score": 0.79, "numerator": 840, "denominator": 1063}]}},
    permission="doc:read",
)
REVOKE = operation(
    "Administrasi", "Cabut izin atau akses akun",
    "Berikan user_id dari workspace yang sama. revoked_permissions berisi daftar izin yang dicabut. Lewati field ini atau isi null untuk menutup seluruh akses akun. Token aktif diperiksa kembali pada permintaan berikutnya.",
    {"status": "revoked", "user_id": USER_ID},
    permission="doc:delete", errors=(422,),
)
