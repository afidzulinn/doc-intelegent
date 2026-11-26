# Desain Arsitektur Document Intelligence & Local RAG Eximbank (LangChain + Ragas + Siklus Retraining)

**Tanggal:** 2026-11-25  
**Target Lingkungan Awal:** Windows On-Premise / Laptop Demo (NVIDIA RTX 3050 4 GB VRAM, RAM 16 GB, CPU 16 thread, tanpa koneksi internet saat runtime `OFFLINE_MODE=true`)

---

## 1. Tujuan & Konteks Bisnis (Intent & Why)

Demo ini dirancang untuk **Eximbank** (lembaga pembiayaan ekspor-impor) yang menangani dokumen nasabah korporasi dan internal berklasifikasi rahasia (*confidential* dan *sensitive PII*), meliputi:
- **Dokumen Identitas & KYC Terstruktur:** KTP pengurus/pemilik manfaat (*beneficial owner*), Kartu Keluarga (KK), serta metadata Sertifikat (jaminan, ISO, kompetensi, kepabeanan/ekspor).
- **Dokumen Naratif Tidak Terstruktur:** Pasal-pasal sertifikat, perjanjian fasilitas pembiayaan, SOP kepatuhan ekspor-impor, dan laporan audit berlabel `CONFIDENTIAL`.

Karena regulasi kerahasiaan perbankan dan **UU No. 27 Tahun 2022 (UU PDP)** melarang pengiriman dokumen nasabah ke API publik, seluruh pemrosesan (parsing, OCR, chunking, embedding, pencarian, inferensi LLM, evaluasi kualitas, hingga penyiapan data *retraining*) wajib berjalan **100% lokal (air-gapped/loopback)**. Selain menjawab pertanyaan dan mengekstrak field, tim AI Engineer membutuhkan **siklus evaluasi terukur (Ragas)** dan **siklus *data flywheel*** agar koreksi reviewer dapat diekspor dan dipakai melatih ulang (*fine-tune*) model lokal.

---

## 2. Goals, Non-Goals, dan Anti-Goals

### Goals
1. **Dual Processing (Terstruktur + Tidak Terstruktur)** dalam satu pipeline terisolasi per halaman:
   - **Terstruktur:** Ekstraksi field KTP, baris anggota KK (termasuk nama panjang terbungkus & tabel lintas halaman), dan metadata sertifikat ke tabel PostgreSQL dengan bukti koordinat (`bbox`), nomor halaman, dan *crop* gambar terenkripsi.
   - **Tidak Terstruktur:** Pemecahan bagian naratif memakai **LangChain `RecursiveCharacterTextSplitter`** + embedding CPU **`intfloat/multilingual-e5-small`** ke indeks hibrida PostgreSQL (`pgvector` + `tsvector`).
2. **Orkestrasi Python Murni via LangChain Lokal:** Menggantikan jembatan subproses Node.js Vercel AI SDK (`inference_bridge/` dan `app/ai_sdk.py`) dengan adapter **LangChain Python** (`ChatOpenAI` OpenAI-compatible yang dikunci ketat ke `llama-server` loopback `127.0.0.1` untuk model `Qwen3-4B-Q4_K_M` / `Qwen3-1.7B-Q4_K_M`).
3. **Evaluasi Otomatis Offline dengan Ragas:** Menyediakan evaluator **Ragas** lokal (`Faithfulness`, `AnswerRelevancy`, `ContextPrecision`, `ContextRecall`, ditambah metrik deterministik akurasi kutipan & abstensi `bukti_tidak_cukup`) yang berjalan di atas `llama.cpp` + `multilingual-e5-small` lokal tanpa internet.
4. **Data Flywheel & Retraining Pipeline:** Mengubah hasil verifikasi manusia (*Human-in-the-Loop* pada review OCR maupun *feedback* jawaban RAG) menjadi dataset kurasi siap pakai:
   - Dataset evaluasi regresi **Ragas** (`.jsonl`),
   - Pasangan kontrastif `(query, positive_passage, hard_negative_passage)` beserta skrip *fine-tuning* lokal **`multilingual-e5-small`** (`MultipleNegativesRankingLoss`),
   - Dataset SFT/LoRA **Qwen3** (format ChatML JSON berkutipan) dan pasangan *crop* gambar + label untuk *fine-tuning* **PP-OCRv5**.
5. **Isolasi Akses Berlapis:** PostgreSQL Row-Level Security (`NOBYPASSRLS`), masking NIK default (`************0001`), enkripsi Fernet untuk file/crop/OCR di disk, audit event bebas PII, dan *post-inference permission re-check*.

### Non-Goals
- Mengadopsi platform Docker berat seperti **RAGFlow** atau mewajibkan kluster ClickHouse/Docker untuk **Langfuse v3** pada mesin demo 16 GB RAM tanpa Docker.
- Melakukan *full pretraining* LLM dari awal di GPU 4 GB (untuk LLM 1.7B/4B pada RTX 3050 4 GB, repo mengekspor dataset SFT/LoRA standar; sedangkan *fine-tuning* langsung di laptop disediakan untuk model embedding `multilingual-e5-small` yang muat di RAM/VRAM).

### Anti-Goals (Kegagalan Sistem Sekalipun Secara Teknis Jalan)
- Koneksi keluar (*outbound network*) ke endpoint non-loopback saat memproses dokumen, menjalankan Ragas, atau mengirim *trace*.
- Kebocoran satu pun data lintas *tenant*/divisi atau terbukanya dokumen `confidential`/`sensitive_pii` pada akun tanpa izin.
- Mencatat NIK utuh, teks OCR mentah, gambar, atau isi prompt ke log aplikasi maupun *span* observabilitas eksternal.

---

## 3. Batasan Sistem (Constraints)

- **Anggaran Hardware:** NVIDIA RTX 3050 Laptop **4.096 MiB VRAM**, RAM sistem **16 GB**, Windows tanpa Docker.
  - Pembagian memori: **PP-OCRv5** dan **`multilingual-e5-small`** wajib berjalan di **CPU (0 MB VRAM)** agar seluruh anggaran VRAM (~1,8 GB pada `Qwen3-1.7B` atau ~3,2 GB pada `Qwen3-4B` Q4_K_M) tersedia eksklusif bagi `llama-server` satu slot (`--parallel 1`, `--ctx-size 3072`).
- **Kepatuhan Offline:** Guard soket `enable_offline_network_guard()` memblokir semua alamat selain `127.0.0.1`, `::1`, dan `localhost`.

---

## 4. Pendekatan yang Dipertimbangkan (Approaches)

1. **Opsi 1 — Dipilih: LangChain Lokal + Ragas Lokal + Pipeline Retraining & Hook Langfuse Loopback**
   - Menghapus jembatan Node.js Vercel AI SDK, menyatukan chunking & pemanggilan `llama.cpp` di Python lewat **LangChain**, menjalankan evaluasi **Ragas** secara lokal menggunakan `Qwen3-4B` + `multilingual-e5-small`, serta menambahkan tabel/endpoint *feedback* dan kurasi *retraining*. Hook **Langfuse** disediakan opsional khusus *loopback* dengan redaksi PII.
   - *Alasan dipilih:* Satu stack Python bersih, 0 ketergantungan Docker/Node saat inferensi, mendukung siklus *evaluate -> curate -> retrain* secara lokal.
2. **Opsi 2 — Ditolak sementara: Ragas + LangChain + Arize Phoenix UI Lokal**
   - Menambah server UI tracing Python lokal, namun memperbesar dependensi dan risiko penyimpanan payload sensitif bila belum diperlukan oleh klien.
3. **Opsi 3 — Ditolak: Runtime `httpx` Murni Tanpa LangChain + Ragas Terpisah**
   - Lebih tipis di runtime, tetapi memutus keseragaman komponen antara chunker, client LLM, callback tracing, dan evaluator Ragas.

---

## 5. Rancangan Arsitektur End-to-End (4 Bidang Utama)

```mermaid
flowchart TB
    subgraph P1["1. Ingest & Dual Processing (Worker Terisolasi)"]
        U["Upload Batch PDF / Foto Scan<br/>(KTP, KK, Sertifikat, Kredit/SOP Eximbank)"] --> V["Validasi Magic Bytes, Ukuran, Halaman<br/>+ Simpan Terenkripsi (Fernet)"]
        V --> Q[("Antrean Persisten PostgreSQL<br/>FOR UPDATE SKIP LOCKED")]
        Q --> R{"Cek Lapisan Teks<br/>Digital per Halaman"}
        R -->|Skor >= 0.75| DT["PyMuPDF: Teks + Koordinat"]
        R -->|Scan / Foto / Buruk| OCR["OpenCV Deskew + CLAHE Glare<br/>+ PP-OCRv5 Mobile (CPU) + Re-OCR Crop"]
        DT --> CP["Checkpoint per Halaman (Idempoten)"]
        OCR --> CP
        CP --> CLS["Klasifikasi Dokumen & Sensitivitas<br/>(ktp, kk, sertifikat, dokumen_umum, unrecognized)"]
        CLS -->|Data Terstruktur| EX["Ekstraktor KTP, Grid KK, Metadata Sertifikat"]
        CLS -->|Narasi Diizinkan| SP["LangChain RecursiveCharacterTextSplitter<br/>(384 token E5, overlap 48)"]
        SP --> EM["Embedding Lokal CPU<br/>multilingual-e5-small (prefix passage:)"]
    end

    subgraph P2["2. Penyimpanan Terproteksi (PostgreSQL 16 + pgvector + RLS)"]
        EX --> SDB[("Tabel Terstruktur (FORCE RLS)<br/>extracted_fields, kk_members, review_history")]
        EM --> VDB[("Indeks Tidak Terstruktur (FORCE RLS)<br/>document_chunks: pgvector(384) + tsvector")]
        FS[("Private Encrypted Blob Store<br/>File Asli, Crop Bukti, OCR Halaman")]
        V --> FS
        EX --> FS
    end

    subgraph P3["3. Hybrid Query & Grounded RAG (FastAPI + LangChain Lokal)"]
        REQ["Pertanyaan Pengguna + JWT RBAC"] --> IR{"Intent Router"}
        IR -->|Field Identitas / Nomor Sertifikat| SQL["Structured SQL Lookup (via RLS)<br/>+ Masking NIK Default / Disambiguasi"]
        IR -->|Pertanyaan Naratif / Kebijakan| RET["Hybrid Retrieval (RRF)<br/>Keyword tsvector + Exact Cosine pgvector"]
        RET --> SCR["Selective Content Reduction<br/>Pertahankan evidence_id & halaman"]
        SCR --> LC["LangChain ChatOpenAI (Loopback)<br/>-> llama-server Qwen3 GGUF (/no_think)"]
        LC --> GCHK["Validasi evidence_id, Angka, Overlap Bukti<br/>+ Re-check Izin Pasca-Inferensi"]
        SQL --> OUT["Jawaban + Kutipan Halaman & Crop Bukti<br/>atau bukti_tidak_cukup"]
        GCHK --> OUT
    end

    subgraph P4["4. AI Evaluation (Ragas) & Retraining Flywheel"]
        REV["Koreksi Field Reviewer<br/>PATCH /documents/{id}/review"] --> SDB
        FB["Feedback Jawaban & Kutipan RAG<br/>POST /feedback (approved / corrected)"] --> FDB[("Tabel rag_feedback<br/>(FORCE RLS)")]
        SDB --> CUR["Dataset Curation & Redaction Exporter<br/>(scripts/export_training_data.py & API)"]
        FDB --> CUR
        CUR --> D1["1. Golden Set Evaluasi Ragas (.jsonl)"]
        CUR --> D2["2. Triplet Kontrastif Embedding (.jsonl)<br/>-> scripts/finetune_embeddings.py (E5 Lokal)"]
        CUR --> D3["3. Dataset SFT Qwen3 (.jsonl)<br/>& Crop Label PP-OCRv5"]
        D1 --> RAGAS["Evaluator Ragas + LangChain Lokal<br/>Faithfulness, AnswerRelevancy,<br/>ContextPrecision, ContextRecall"]
        D2 -.->|Muat Bobot Baru| EM
    end
```

---

## 6. Spesifikasi Komponen Baru & Perubahan Kode

### 6.1 Penghapusan Jembatan Node Vercel AI SDK & Penggantian ke LangChain Lokal
- **Dihapus:** `inference_bridge/` (`package.json`, `generate.mjs`, `generate.test.mjs`, `node_modules`) dan `app/ai_sdk.py`.
- **Diubah (`app/config.py` & `app/inference.py`):**
  - `llm_transport: Literal["langchain", "httpx"] = "langchain"` (nilai lama `"ai_sdk"` dipetakan sebagai alias kompatibilitas ke `"langchain"` bila masih ada di `.env` lokal, dengan validasi ketat hanya mengizinkan host loopback `127.0.0.1`, `::1`, atau `localhost`).
  - Implementasi `app/langchain_llm.py` memakai `langchain_openai.ChatOpenAI` (atau `httpx.Client(trust_env=False)` diinjeksikan ke `http_client` milik `ChatOpenAI` sehingga bebas proxy sistem dan patuh `enable_offline_network_guard()`), `temperature=0`, `max_tokens=settings.llm_max_tokens`, `extra_body={"chat_template_kwargs": {"enable_thinking": False}}`, `model_kwargs={"response_format": {"type": "json_object"}}`.
  - Opsional callback **Langfuse Loopback** (`LANGFUSE_ENABLED=false` secara default; bila diaktifkan, wajib `LANGFUSE_HOST` menunjuk ke loopback dan seluruh teks melewati `RedactingLogFilter` agar NIK tersamar sebelum tercatat).

### 6.2 Modul Evaluasi Ragas Lokal (`app/evaluation.py` & `scripts/benchmark.py`)
- Menggunakan pustaka Python **`ragas`** yang dibungkus dengan:
  - `LangchainLLMWrapper` di atas `ChatOpenAI` lokal (`llama-server` Qwen3 pada `127.0.0.1`),
  - `LangchainEmbeddingsWrapper` di atas adapter LangChain untuk `EmbeddingEngine` lokal (`models/multilingual-e5-small` di CPU).
- **Metrik yang dihitung per sampel dan agregat:**
  1. Metrik **Ragas** berbasis embeddings/LLM lokal: `ContextRecall` / `LLMContextRecall`, `ContextPrecision` / `LLMContextPrecisionWithReference`, `Faithfulness`, dan `AnswerRelevancy` (dengan *fallback* deterministik yang tercatat jujur jika server `llama-server` sedang tidak dijalankan pada mode tes cepat unit).
  2. Metrik **Kepatuhan Bukti Eximbank (Deterministik):** `citation_page_exact`, `abstention_accuracy` (`bukti_tidak_cukup` pada pertanyaan tanpa bukti / lintas hak akses), dan `zero_leakage_pass`.
- **Antarmuka:**
  - CLI: `.\.venv\Scripts\python.exe -m scripts.benchmark ragas --output benchmarks/results/ragas.json` (dapat menerima `--dataset path.jsonl` berukuran besar hasil kurasi maupun korpus uji sintetis Eximbank).
  - API *(Keputusan Builder)*: `POST /api/v1/eval/ragas` (memerlukan izin `eval:run`) berjalan sinkron dan dibatasi maksimal **10 sampel per request** agar tidak memblokir satu slot generasi RTX 3050 4 GB terlalu lama saat demo Swagger; evaluasi skala besar dijalankan lewat CLI `scripts.benchmark ragas`.

### 6.3 Skema Database, Endpoint Feedback, & Siklus Retraining ("Train Data Lagi")
- **Migrasi Baru (`migrations/versions/0003_rag_feedback_and_curation.py`):**
  - Tabel `rag_feedback` dan tabel relasi dokumen `rag_feedback_documents` (`ON DELETE CASCADE` ke `documents(id)`) dengan `ENABLE` & `FORCE ROW LEVEL SECURITY`:
    - Kolom `rag_feedback`: `id`, `tenant_id`, `user_id`, `sensitivity` (`general` | `confidential` | `sensitive_pii`, diturunkan dari sensitivitas tertinggi dokumen sumber), `question`, `system_answer`, `verdict` (`approved` | `corrected` | `rejected`), `corrected_answer` (nullable), `verified_passages_json` (`JSONB` berisi snapshot teks & metadata chunk bukti agar tetap utuh saat dokumen naik versi `v1 -> v2`), `rejected_passages_json` (`JSONB`), `notes`, `created_at`.
    - Kebijakan RLS `rag_feedback` menerapkan isolasi `tenant_id` **sekaligus** izin sensitivitas (`confidential:read` dan `pii:read_sensitive`), serta penghapusan dokumen (`DELETE /api/v1/documents/{id}`) otomatis menghapus feedback yang bergantung pada dokumen tersebut demi kepatuhan *Right to Erasure* UU PDP.
- **Endpoint Baru (`app/routes/eval_and_training.py`):**
  1. `POST /api/v1/feedback` (izin `search:query` atau `doc:review`): Menyimpan *feedback* pengguna/reviewer atas jawaban RAG beserta ID chunk bukti yang benar (`verified_chunk_ids`) dan chunk pengecoh (`rejected_chunk_ids`), memvalidasi bahwa pemanggil berhak mengakses seluruh chunk tersebut melalui sesi RLS.
  2. `POST /api/v1/datasets/export` (izin khusus `dataset:export`, dicatat ke `audit_events`) *(Keputusan Builder untuk batas enkripsi & PII)*:
     - Mengembalikan baris kurasi secara langsung lewat respons HTTP JSONL (atau menulis terenkripsi via `EncryptedFileStore` bila disimpan ke disk, sehingga **tidak pernah menulis file PII plaintext di disk server**).
     - Tiga format ekspor:
       - `ragas_eval`: `{question, ground_truth, contexts}` dari `rag_feedback` berstatus `approved`/`corrected`.
       - `embedding_triplets`: `{query, positive, negative}` dari `verified_passages_json` dan `rejected_passages_json` (atau *hard negative* satu dokumen), dengan `redact_pii=true` secara default untuk menyamarkan pola NIK.
       - `sft_qwen` & `ocr_crops`: contoh percakapan JSON terverifikasi untuk LoRA Qwen3, serta pasangan *crop* field terverifikasi (`crop_png_base64` + `ground_truth_text`) dari `extracted_fields` yang sudah direview (`reviewed_by IS NOT NULL`). Agar tidak meracuni pelatihan model OCR dengan label tersamar `************0001` sementara piksel gambar memuat angka asli, saat `redact_pii=true` seluruh field sensitif (`is_sensitive=true` pada KTP/KK) **dikecualikan** dari ekspor `ocr_crops`; ekspor `ocr_crops` dengan `redact_pii=false` mewajibkan izin ganda `dataset:export` + `pii:read_sensitive` + `pii:read_unmasked`.
- **Skrip Retraining & Re-indexing Embedding Lokal (`scripts/finetune_embeddings.py` & `scripts/reindex_embeddings.py`):**
  - `scripts/finetune_embeddings.py` membaca `embedding_triplets.jsonl`, melatih ulang `models/multilingual-e5-small` secara *offline* dengan `sentence-transformers` (`MultipleNegativesRankingLoss`, mempertahankan prefix `query: ` dan `passage: `), dan menyimpan bobot baru ke `models/multilingual-e5-small-finetuned`.
  - *(Keputusan Builder)* `scripts/reindex_embeddings.py` menghitung ulang vektor `document_chunks.embedding` aktif secara atomik ketika `EMBEDDING_MODEL_PATH` diganti ke model hasil *fine-tuning*, sehingga database demo Eximbank yang sudah berisi dokumen tidak mengalami ketidakcocokan ruang vektor (*vector-space mismatch*).

### 6.4 Skenario Use Case Indonesia Eximbank & Suite Uji Kapasitas Skala `N` Dokumen (`scripts/benchmark.py scale`)
- **4 Use Case Demo Sintetis Indonesia Eximbank (`app/eximbank_cases.py`):**
  1. **UC-1 KYC & Pengurus/Beneficial Owner Eksportir (Terstruktur + PII):** Batch foto KTP (bersih, miring+silau, buram) dan PDF KK anggota keluarga (nama panjang terbungkus & tabel lintas halaman), menguji ekstraksi field, antrean review, dan masking NIK default.
  2. **UC-2 Sertifikat Ekspor, ISO, & Jaminan (Terstruktur + Naratif):** Lookup SQL eksak untuk nomor sertifikat/penerbit/tanggal terbit, disambiguasi `pilihan_dokumen` saat ada banyak sertifikat nasabah, dan RAG pasal kewajiban/pembekuan.
  3. **UC-3 Perjanjian Fasilitas Pembiayaan & SOP Kepatuhan `CONFIDENTIAL` (Naratif + RLS Multi-Divisi):** Dokumen internal rahasia dengan judul mirip antar-ruang kerja (gaya EnronQA + penanda *canary*), menguji isolasi hak akses lintas akun dan abstensi `bukti_tidak_cukup`.
  4. **UC-4 Evaluasi Ragas & Retraining Flywheel:** Evaluasi kualitas otomatis dengan **Ragas + LangChain lokal** serta ekspor feedback terverifikasi untuk melatih ulang embedding.
- **Suite Benchmark Kapasitas & Skala `N` Dokumen (`python -m scripts.benchmark scale --counts 10,25,50,100`):**
  - Mengukur kurva kapasitas nyata ketika jumlah dokumen `N` bertambah (campuran proporsional PDF digital, PDF campuran, dan scan/foto) serta memetakan pembagian tugas **CPU vs GPU**:
    - **CPU (`PP-OCRv5` + PyMuPDF + `multilingual-e5-small` + PostgreSQL):** Mengukur halaman/menit digital vs scan OCR, waktu embedding per dokumen, ukuran indeks PostgreSQL (`pgvector` + `tsvector`), p95 lookup SQL, serta p95 hybrid retrieval (`exact cosine` vs proyeksi kebutuhan `HNSW`) dan stabilitas `Recall@k` seiring bertambahnya dokumen pengecoh (*distractors*).
    - **GPU (`llama-server` RTX 3050 4 GB pada `Qwen3-1.7B` vs `Qwen3-4B`):** Mengukur p95 generasi jawaban saat GPU *idle* vs saat worker CPU sedang menjalankan batch ingest `N` dokumen secara bersamaan, disertai puncak RAM (RSS) dan puncak VRAM.
  - Menghasilkan laporan JSON & tabel ringkasan kapasitas untuk presentasi ke tim IT/Arsitektur Indonesia Eximbank (kapasitas aman di laptop demo 4 GB VRAM vs rekomendasi sizing server on-premise untuk ribuan dokumen).

---

## 7. Keputusan Teknis oleh Builder (Left to the Builder)

- Pemilihan versi paket `ragas` dan `langchain-openai` yang kompatibel langsung dengan `langchain-core` dan `pydantic` v2 di `.venv` tanpa merusak PyTorch 2.5.1 / NumPy 1.26.4 / PaddleOCR 3.7.0.
- Pembatasan `POST /api/v1/eval/ragas` maksimal 10 sampel sinkron per panggilan HTTP di GPU 4 GB (batch besar dijalankan lewat CLI `scripts.benchmark ragas`).
- Pengecualian *crop* sensitif KTP/KK pada ekspor `ocr_crops` saat `redact_pii=true` (dan syarat izin eksplisit `pii:read_unmasked` saat `redact_pii=false`) agar label pelatihan OCR selaras dengan piksel gambar dan tidak ada file PII terbuka di disk.
- Penyediaan `scripts/reindex_embeddings.py` untuk memperbarui vektor chunk aktif saat mengganti model embedding ke hasil *fine-tune*.
- Penyesuaian *batch size* (`batch_size=4`, `epochs=1..3`) pada `scripts/finetune_embeddings.py` agar berjalan stabil di CPU maupun RTX 3050 4 GB tanpa OOM.
- Pembaruan skema OpenAPI / Swagger lokal (`app/api_reference.py` dan `docs/panduan-swagger.md`) serta `README.md` agar mendokumentasikan alur baru LangChain + Ragas + Retraining untuk demo Eximbank.
