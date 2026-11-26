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
    {"name": "Pencarian", "description": "Lookup terstruktur dan jawaban naratif dengan bukti."},
    {"name": "Administrasi", "description": "Operasi yang memerlukan hak administratif."},
    {"name": "Evaluasi & Pelatihan", "description": "Feedback jawaban, kurasi dataset retraining, dan evaluasi Ragas lokal."},
    {"name": "Benchmark & Kapasitas", "description": "Matriks benchmark kapasitas GPU dan kalkulator sizing server."},
]

ERRORS = {
    400: ("Permintaan tidak lengkap.", "Minimal satu file diperlukan"),
    401: ("Kredensial salah atau Bearer token tidak tersedia, tidak valid, atau kedaluwarsa.", "Token Bearer diperlukan"),
    403: ("Akun dicabut atau izin yang dibutuhkan tidak tersedia.", "Akses ditolak"),
    404: ("Resource tidak ditemukan atau tidak terlihat oleh akun pemanggil.", "Dokumen tidak ditemukan"),
    422: ("Validasi request atau pemeriksaan dokumen gagal.", "File kosong tidak diizinkan"),
    503: ("Model lokal (llama-server) tidak tersedia.", "Inferensi LangChain lokal gagal: ConnectError"),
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
        "user_id": USER_ID, "username": "klien-demo", "tenant_id": "exim-demo", "role": "client",
        "permissions": ["confidential:read", "doc:read", "doc:upload", "pii:read_sensitive", "search:query"],
        "view_mode": "client", "allowed_pages": ["dokumen", "chat"],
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
    "Gunakan target_id dari ID field aktif atau evidence_id dari kutipan query. Untuk field, crop_png_base64 tersedia jika tersimpan dan diizinkan. Bukti naratif mengembalikan teks chunk. Preview crop dokumen sensitif memerlukan izin pii:read_unmasked.",
    permission="doc:read", errors=(404,),
    response_content={"application/json": {"examples": {
        "field": {"summary": "Bukti field terstruktur", "value": {
            "type": "field", "evidence_id": FIELD_ID, "document_id": DOCUMENT_ID,
            "field_name": "nomor_sertifikat", "field_value": "DEMO-001", "page_num": 1,
            "bbox": [20, 40, 190, 70], "crop_png_base64": None,
        }},
        "chunk": {"summary": "Teks sumber jawaban naratif", "value": {
            "type": "chunk", "evidence_id": EVIDENCE_ID, "document_id": DOCUMENT_ID, "page_num": 1,
            "section_title": "Jadwal Audit", "bbox": [20, 40, 190, 70],
            "content": "Audit dilakukan setiap 12 bulan.",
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

RAG_CITATION = {
    "evidence_id": EVIDENCE_ID, "document_id": DOCUMENT_ID, "filename": "sertifikat-demo.pdf",
    "page_num": 1, "section_title": "Jadwal Audit", "bbox": [20, 40, 190, 70],
    "excerpt": "Audit dilakukan setiap 12 bulan.",
}
QUERY = operation(
    "Pencarian", "Cari field atau jawab pertanyaan dokumen",
    "Intent terstruktur mencari NIK atau metadata sertifikat melalui PostgreSQL. Pertanyaan naratif menggunakan retrieval sesuai izin, lalu model lokal dengan kutipan. Gunakan document_id untuk mempersempit pencarian. Periksa status ok, pilihan_dokumen, atau bukti_tidak_cukup pada respons.",
    permission="search:query", errors=(422, 503),
    response_content={"application/json": {"examples": {
        "narrative": {"summary": "Jawaban naratif dengan kutipan", "value": {
            "mode": "rag", "status": "ok", "answer": "12 bulan", "citations": [RAG_CITATION],
            "retrieved_count": 1, "llm_latency_ms": 850.4, "prompt_tokens_est": 135,
        }},
        "structured": {"summary": "Lookup nomor sertifikat", "value": {
            "mode": "structured_lookup", "status": "ok", "field_name": "nomor_sertifikat",
            "field_status": "ditemukan", "answer": "DEMO-001", "document_options": [],
            "citations": [{"evidence_id": FIELD_ID, "document_id": DOCUMENT_ID, "filename": "sertifikat-demo.pdf",
                           "page_num": 1, "bbox": [20, 40, 190, 70]}],
        }},
        "options": {"summary": "Pilih salah satu dokumen", "value": {
            "mode": "structured_lookup", "status": "pilihan_dokumen", "answer": None,
            "message": "Beberapa dokumen cocok dengan permintaan Anda. Pilih salah satu document_id.",
            "document_options": [
                {"document_id": DOCUMENT_ID, "filename": "sertifikat-demo.pdf", "doc_type": "sertifikat"},
                {"document_id": "20000000-0000-4000-8000-000000000001", "filename": "sertifikat-lain.pdf", "doc_type": "sertifikat"},
            ],
            "citations": [],
        }},
        "insufficient": {"summary": "Bukti tidak cukup", "value": {
            "mode": "rag", "status": "bukti_tidak_cukup", "answer": None, "citations": [], "retrieved_count": 0,
        }},
    }}},
)
QUERY_STREAM = operation(
    "Pencarian", "Streaming jawaban dokumen melalui Server-Sent Events (SSE)",
    "Mengalirkan tahap retrieval, delta token jawaban, serta event akhir berisi status, kutipan halaman sumber, TTFT, dan total latensi setelah pemeriksaan ulang izin.",
    permission="search:query", errors=(422, 503),
    response_content={"text/event-stream": {"schema": {"type": "string"}}},
)
LOCAL_MODELS = operation(
    "Pencarian", "Model lokal yang tersedia",
    "Daftar model LLM di models/llm beserta model yang sedang dimuat, mesin OCR yang terpasang, dan model embedding. Kirim nama model pada field model di POST /api/v1/query/stream untuk menggantinya.",
    {
        "llm": [{"id": "Qwen3-4B-Q4_K_M.gguf", "label": "Qwen3-4B-Q4_K_M", "size_mb": 2382, "active": True}],
        "active_llm": "Qwen3-4B-Q4_K_M.gguf",
        "llm_switchable": True,
        "ocr": [{"id": "ppocrv5_mobile", "label": "PP-OCRv5 mobile (cepat, CPU)", "installed": True, "active": True}],
        "embedding": {"id": "multilingual-e5-small", "device": "cpu"},
    },
    permission="search:query",
)
REVOKE = operation(
    "Administrasi", "Cabut izin atau akses akun",
    "Berikan user_id dari workspace yang sama. revoked_permissions berisi daftar izin yang dicabut. Lewati field ini atau isi null untuk menutup seluruh akses akun. Token aktif diperiksa kembali pada permintaan berikutnya.",
    {"status": "revoked", "user_id": USER_ID},
    permission="doc:delete", errors=(422,),
)

FEEDBACK_ID = "10000000-0000-4000-8000-000000000007"
FEEDBACK = operation(
    "Evaluasi & Pelatihan", "Kirim feedback atas jawaban RAG",
    "Simpan penilaian approved, corrected, atau rejected beserta evidence_id chunk yang benar dan chunk pengecoh. Semua chunk harus terlihat oleh akun pemanggil. Sensitivitas feedback mengikuti dokumen sumber tertinggi, dan feedback terhapus otomatis bila salah satu dokumen sumber dihapus.",
    {"feedback_id": FEEDBACK_ID, "sensitivity": "confidential", "verdict": "approved"},
    permission="search:query", success=201, errors=(404, 422),
)
DATASET_EXPORT = operation(
    "Evaluasi & Pelatihan", "Ekspor dataset kurasi untuk evaluasi dan retraining",
    "Format ragas_eval, embedding_triplets, dan sft_qwen berasal dari feedback approved/corrected. Format ocr_crops berasal dari field yang sudah direview. Secara default NIK disamarkan dan crop PII dikecualikan. redact_pii=false memerlukan pii:read_sensitive dan pii:read_unmasked. Data dikembalikan di respons, tidak ditulis ke disk server.",
    {"format": "ragas_eval", "count": 1, "records": [{
        "feedback_id": FEEDBACK_ID, "question": "Berapa bulan siklus audit?", "ground_truth": "12 bulan",
        "contexts": ["Audit dilakukan setiap 12 bulan."], "reference_chunk_ids": [EVIDENCE_ID], "sensitivity": "general",
    }]},
    permission="dataset:export", errors=(422,),
)
EVAL_RAGAS = operation(
    "Evaluasi & Pelatihan", "Evaluasi kualitas RAG dengan Ragas lokal",
    "Menjalankan pipeline RAG dengan hak akses pemanggil lalu menilai context_recall, context_precision, faithfulness, answer_relevancy, citation_accuracy, dan abstention_accuracy. Juri Ragas memakai Qwen3 pada llama-server loopback dan embedding E5 di CPU. judge_mode menunjukkan apakah skor berasal dari ragas_local_llm atau deterministic_offline. Maksimal 10 sampel per request. Bila izin berubah selama evaluasi, skor tidak dikembalikan.",
    {
        "judge_mode": "ragas_local_llm", "judge_fallback_reason": None, "sample_count": 1,
        "aggregate": {
            "context_recall": 1.0, "context_precision": 1.0, "faithfulness": 1.0,
            "answer_relevancy": 0.86, "citation_accuracy": 1.0, "abstention_accuracy": 1.0,
        },
        "samples": [{
            "question": "Berapa bulan siklus audit?", "document_id": DOCUMENT_ID, "expected_abstention": False,
            "status": "ok", "mode": "rag", "answer": "12 bulan", "retrieved_count": 4,
            "citation_document_ids": [DOCUMENT_ID],
            "metrics": {
                "context_recall": 1.0, "context_precision": 1.0, "faithfulness": 1.0,
                "answer_relevancy": 0.86, "citation_accuracy": 1.0, "abstention_accuracy": 1.0,
            },
        }],
    },
    permission="eval:run", errors=(422, 503),
)

EVAL_PRESETS = operation(
    "Evaluasi & Pelatihan", "Daftar suite pertanyaan ground truth DATA DEMO",
    "Mengembalikan suite pertanyaan ground truth untuk fixture berlabel DATA DEMO yang selaras dengan benchmark CLI.",
    {"suites": {"exim-demo": {"suite_id": "exim-demo", "title": "Suite Demo Eximbank", "tenant_id": "exim-demo", "questions": []}}},
    permission="eval:run",
)
EVAL_RUNS = operation(
    "Evaluasi & Pelatihan", "Riwayat eksekusi perbandingan evaluasi",
    "Mengembalikan daftar run evaluasi yang tersimpan pada tenant pemanggil beserta penilaian manual.",
    {"runs": []},
    permission="eval:run",
)
EVAL_COMPARE = operation(
    "Evaluasi & Pelatihan", "Bandingkan konfigurasi model 1.7B vs 4B atau pipeline end-to-end",
    "Mendukung mode isolated_model (potongan bukti identik untuk setiap model) dan end_to_end pada fixture DATA DEMO secara berurutan di GPU 4 GB.",
    {"run_id": JOB_ID, "configuration_id": "iso__Qwen3-4B-Q4_K_M__hybrid__full", "eval_mode": "isolated_model", "preset_suite": "exim-demo", "configurations": [], "swap_events": [], "items": []},
    permission="eval:run", errors=(404, 422, 503),
)
EVAL_MANUAL_GRADE = operation(
    "Evaluasi & Pelatihan", "Simpan penilaian manual evaluator pada butir run",
    "Menyimpan penilaian kebenaran jawaban, dukungan kutipan, dan ketepatan berhenti saat bukti kurang pada run evaluasi.",
    {"run_id": JOB_ID, "sample_index": 0, "configuration_id": "iso__Qwen3-4B-Q4_K_M__hybrid__full", "status": "saved"},
    permission="eval:run", errors=(404, 422),
)
BENCHMARK_CATALOG = operation(
    "Benchmark & Kapasitas", "Baca dan filter matriks benchmark kapasitas",
    "Membaca berkas matriks kapasitas yang sama dengan laporan PDF dan memfilter menurut hardware, model, jumlah halaman, proporsi scan, concurrency, dan status OCR aktif.",
    {"rows": [], "gpu_profiles": {}, "preset_scenarios": {}},
    permission="eval:run", errors=(422,),
)
BENCHMARK_CSV = operation(
    "Benchmark & Kapasitas", "Unduh matriks benchmark dalam format CSV",
    "Mengunduh berkas capacity-matrix.csv yang dipakai bersama dengan laporan kapasitas LaTeX dan PDF.",
    permission="eval:run", errors=(404,),
    response_content={"text/csv": {"schema": {"type": "string"}}},
)
BENCHMARK_CALCULATE = operation(
    "Benchmark & Kapasitas", "Hitung target beban harian dan kebutuhan kapasitas profil GPU",
    "Menjalankan rumus kapasitas A8 untuk menghitung total halaman/jam, halaman scan/jam, target chat RPS dengan headroom, jumlah replika pada profil terukur, atau throughput minimum yang wajib dibuktikan saat pilot.",
    {"input": {}, "targets": {}, "profile_evaluations": []},
    permission="eval:run", errors=(422,),
)
