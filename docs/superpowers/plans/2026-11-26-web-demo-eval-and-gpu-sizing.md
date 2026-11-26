# Website Demo, Evaluasi RAG, dan Proyeksi Kapasitas GPU (A7, A8, R2) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Membangun aplikasi web lokal React + TypeScript satu port di atas FastAPI untuk empat alur (Dokumen, Chat, Evaluasi, Benchmark & Sizing), benchmark laju kedatangan & dekomposisi tahap ingest, matriks kapasitas multi-GPU (`RTX 3050`, `L4`, `L40`, `L40S`, `H100 SXM/PCIe/NVL`), serta generator bab LaTeX dan PDF laporan sizing yang terverifikasi ke sumber CSV/JSON yang sama.

**Architecture:** SPA Vite + React 19 + TypeScript di `web/` dikompilasi ke `app/web_static/` dan dilayani langsung oleh FastAPI pada `http://127.0.0.1:8000` berdampingan dengan endpoint REST dan SSE `/api/v1/*`. Hak akses klien vs evaluator ditegakkan di backend melalui PostgreSQL `FORCE ROW LEVEL SECURITY` dan izin peran (`eval:run`, `pii:read_unmasked`), sementara satu modul perhitungan kapasitas (`app/sizing.py`) menjadi sumber rumus tunggal untuk API kalkulator, matriks CSV/JSON, sumber LaTeX `.tex`, dan dokumen PDF.

**Tech Stack:** Python 3.10+, FastAPI, PostgreSQL 16 (`pgserver` + `pgvector`), SQLAlchemy 2, Alembic, ReportLab, PyMuPDF, PaddleOCR PP-OCRv5 (CPU), `multilingual-e5-small` (CPU), `llama.cpp` (`Qwen3-1.7B` & `Qwen3-4B` GGUF), Node 26 + Vite + React 19 + TypeScript.

**Spec:** `docs/superpowers/specs/2026-11-26-web-demo-eval-and-gpu-sizing-design.md`

## Global Constraints

- Dilarang memakai karakter em dash di seluruh teks UI, kode salinan, dokumentasi baru, dan laporan PDF/LaTeX (`antislop` R-02).
- Dilarang mengalikan throughput `RTX 3050 4 GB` dengan rasio VRAM, bandwidth memori, atau TFLOPS untuk mengklaim kapasitas `L4`, `L40`, `L40S`, atau `H100`; profil yang belum diuji fisik wajib berstatus `BELUM DIUJI` pada metrik goodput/latensi.
- Seluruh aset frontend (CSS, JS, SVG, font sistem) wajib lokal tanpa panggilan CDN atau jaringan eksternal saat aplikasi berjalan (`OFFLINE_MODE=true`).
- Endpoint lama `GET /api/v1/documents/{document_id}/evidence/{target_id}` wajib tetap mengembalikan `200` dengan `crop_png_base64: null` saat `pii:read_unmasked` tidak dimiliki, sedangkan `/file` dan `/pages/{page_num}/preview` mengembalikan `403` pada dokumen `ktp`/`kk` tanpa `pii:read_unmasked`.
- Arah visual mengikuti `DESIGN.md` Opsi A (`Editorial Perbankan Korporat`, dial `ENERGY 2 / RHYTHM 2 / MOTION 1`), wordmark teks murni `DocIntel Lokal`, kontras WCAG AA minimum `4.5:1` pada tema terang maupun gelap, navigasi keyboard penuh (`Tab`, `Enter`, `Escape`), dan target sentuh minimum `44 x 44 px`.

## Review Focus

1. **Pencabutan izin di tengah streaming SSE (`POST /api/v1/query/stream`)**: Bila izin pengguna dicabut sebelum event akhir dikirim, server wajib membatalkan pengiriman kutipan dan mengirim event `error` berkode `403`, bukan merilis jawaban penuh.
2. **Akses akun klien (`klien-demo`) ke endpoint evaluator atau pratinjau halaman KTP**: Pemanggilan `/api/v1/eval/*` tanpa `eval:run` atau `/api/v1/documents/{id}/pages/1/preview` pada KTP tanpa `pii:read_unmasked` wajib ditolak `403` di backend.
3. **Target `target_p95_ms` lebih ketat daripada `p95` terukur (`goodput_rps == 0`) atau `jendela_ingest_jam <= 0`**: Kalkulator di `app/sizing.py` dan UI wajib mengembalikan `feasible=False` dengan alasan eksplisit tanpa `ZeroDivisionError` atau nilai `Infinity`.
4. **Permintaan `/chat` masuk saat supervisor GPU sedang menukar model `1.7B -> 4B` di `/evaluasi`**: `LlamaServerManager` wajib menahan atau menolak cepat dengan `LocalInferenceError` (`503` informatif) dan tidak pernah menyalakan proses `llama-server` kedua di GPU 4 GB.
5. **Selisih angka antara berkas mentah (`gpu.json`, `eximbank-scale.json`, `baseline-61.json`) dan matriks/PDF**: `verify_report_numbers()` wajib gagal keras bila satu saja angka kunci di `capacity-matrix.{json,csv}` atau teks bab LaTeX/PDF berbeda dari hasil mentah.

---

### Task 1: Migrasi `0004`, Profil `/auth/me`, Pratinjau Halaman Berizin, dan Streaming Chat SSE

**Files:**
- Create: `migrations/versions/0004_demo_flags_and_eval_runs.py`
- Modify: `app/ingest.py`
- Modify: `app/rag.py`
- Modify: `app/routes/auth.py`
- Modify: `app/routes/documents.py`
- Modify: `app/routes/search.py`
- Modify: `app/routes/schemas.py`
- Test: `tests/test_web_backend_and_streaming.py`

**Interfaces:**
- Produces:
  - `migrations/versions/0004_demo_flags_and_eval_runs.py`: `revision = "0004_demo_eval_runs"`, `down_revision = "0003_feedback_curation"`, kolom `documents.is_demo_data BOOLEAN NOT NULL DEFAULT false`, tabel `eval_runs` dengan `FORCE ROW LEVEL SECURITY` dan `GRANT SELECT, INSERT, UPDATE, DELETE ON eval_runs TO docintel_app`.
  - `IngestService.enqueue_upload(..., is_demo_data: bool = False) -> QueuedUpload`
  - `GET /api/v1/auth/me` -> `{"user_id": str, "tenant_id": str, "role": str, "permissions": list[str], "view_mode": Literal["client", "evaluator"], "allowed_pages": list[str]}`
  - `GET /api/v1/documents` & `GET /api/v1/documents/{document_id}` -> menyertakan `is_demo_data: bool`, `page_count: int`, `ocr_pages_count: int`, `processed_pages_count: int`, `current_stage: str`
  - `GET /api/v1/documents/{document_id}/pages/{page_num}/preview` -> PNG `image/png` (150 DPI untuk PDF, gambar asli untuk PNG/JPEG; `403` untuk `ktp`/`kk`/`sensitive_pii` tanpa `pii:read_unmasked`)
  - `SearchAndRAGService.stream_answer(principal, question, document_id=None, top_k=4, retrieval_mode="hybrid", context_reduction="full") -> Iterator[dict[str, Any]]` dan `POST /api/v1/query/stream` (`text/event-stream` dengan event JSON per baris `data: {...}\n\n`, kutipan menyertakan `version: int`).

- [ ] **Step 1: Tulis tes gagal di `tests/test_web_backend_and_streaming.py`**

Uji lima perilaku: (1) `GET /api/v1/auth/me` membedakan `view_mode == "client"` (`["dokumen", "chat"]`) vs `"evaluator"` (`["dokumen", "chat", "evaluasi", "sizing"]`), (2) upload dengan `is_demo_data=True` mengembalikan `is_demo_data: True`, `ocr_pages_count`, dan `current_stage`, (3) `/pages/1/preview` mengembalikan PNG valid untuk dokumen umum/sertifikat tetapi `403` pada KTP bagi akun tanpa `pii:read_unmasked` (sementara `/evidence/{id}` tetap `200` dengan `crop_png_base64: None`), (4) `POST /api/v1/query/stream` mengalirkan event `meta`, `delta`, dan `result` lengkap dengan `version` pada kutipan serta status `bukti_tidak_cukup` untuk pertanyaan tanpa bukti, dan (5) pencabutan izin di tengah stream menghasilkan event `error` berkode `403` tanpa membocorkan kutipan.

- [ ] **Step 2: Jalankan tes untuk memastikan gagal**

Run: `e:\omnia\rag-locally\.venv\Scripts\python.exe -m pytest tests/test_web_backend_and_streaming.py -v`
Expected: FAIL (`404` pada `/api/v1/auth/me` dan `/query/stream`).

- [ ] **Step 3: Implementasikan migrasi `0004`, kolom `is_demo_data`, pratinjau halaman, dan SSE streaming**

Tambahkan migrasi `0004_demo_flags_and_eval_runs.py`, perluas `enqueue_upload` dan query SQL di `app/routes/documents.py` serta `app/retrieval.py`/`app/rag.py` agar `RetrievedChunk` membawa `version_num: int` dari `documents.current_version_num`, tambahkan render PNG halaman 150 DPI via PyMuPDF di `/pages/{page_num}/preview`, serta implementasikan `POST /api/v1/query/stream` di `app/routes/search.py` yang mengukur `retrieval_ms`, `ttft_ms`, `total_ms`, `prompt_tokens_est`, `output_tokens_est`, memvalidasi `answer_supported_by_evidence`, dan mengecek ulang `current_permissions` sebelum event `result` dikirim.

- [ ] **Step 4: Jalankan tes hingga lulus**

Run: `e:\omnia\rag-locally\.venv\Scripts\python.exe -m pytest tests/test_web_backend_and_streaming.py tests/test_rag_search_and_rbac_api.py -v`
Expected: PASS dengan `0` kegagalan.

---

### Task 2: Supervisor `LlamaServerManager`, Seeder `DATA DEMO`, dan API Evaluasi Perbandingan (`1.7B` vs `4B`)

**Files:**
- Create: `app/llama_manager.py`
- Create: `app/demo_seeds.py`
- Modify: `app/routes/schemas.py`
- Modify: `app/routes/eval_and_training.py`
- Modify: `app/api.py`
- Test: `tests/test_eval_compare_and_rbac.py`

**Interfaces:**
- Consumes: tabel `eval_runs` dan `documents.is_demo_data` dari Task 1.
- Produces:
  - `LlamaServerManager`: `ensure_model(model_filename: str) -> dict[str, Any]` (mengembalikan `startup_ms`, `swapped: bool`, `active_model: str`), `busy_for_eval: bool`, context manager `exclusive_eval_lock()`, dan `shutdown()`.
  - `seed_demo_environment(db: DatabaseManager, store: EncryptedFileStore) -> dict[str, Any]`: membuat akun idempoten (`klien-demo`, `reviewer-demo`, `evaluator-admin` di `exim-demo`; `tamu-cabang` di `exim-cabang-lain`), mengisi korpus `DATA DEMO` Eximbank (`SOP-Trade-Finance-2025-v1.pdf`, `SOP-Trade-Finance-2026-v2.pdf`, `Kebijakan-Pembiayaan-Ekspor.pdf`, `Sertifikat-SKA-Form-E.pdf`, `KTP-Debitur-Demo.png`, `KK-Debitur-Demo.pdf`) serta korpus benchmark CLI di `bench-a`, lalu memprosesnya lewat `IngestWorker`.
  - `GET /api/v1/eval/presets` (`eval:run`): mengembalikan daftar suite preset (`exim-demo` dan `bench-a`) hanya untuk dokumen `is_demo_data=True`.
  - `POST /api/v1/eval/compare` (`eval:run`): menerima `EvalCompareRequest` (`mode: Literal["isolated_model", "end_to_end"]`, `preset_suite: str`, `models: list[str]`, `retrieval_mode: str`, `context_reduction: str`, `samples: list[...]`, Maks `8` sampel), mengeksekusi model secara berurutan, menyimpan ke `eval_runs`, dan mengembalikan `run_id`, `configuration_id`, metrik per sampel (`retrieval_ms`, `ttft_ms`, `total_ms`, `prompt_tokens`, `output_tokens`, `expected_page`, `retrieved_pages`, `status_label`), serta `swap_events`.
  - `GET /api/v1/eval/runs` dan `PATCH /api/v1/eval/runs/{run_id}/manual-grade` (`eval:run`): menyimpan penilaian manual (`answer_correct: bool | None`, `citation_supported: bool | None`, `abstention_correct: bool | None`).

- [ ] **Step 1: Tulis tes gagal di `tests/test_eval_compare_and_rbac.py`**

Uji: (1) `klien-demo` ditolak `403` pada `GET /api/v1/eval/presets` dan `POST /api/v1/eval/compare`, (2) `evaluator-admin` menjalankan `mode="isolated_model"` untuk dua model dan memverifikasi potongan bukti (`evidence_ids` konteks) yang dikirim ke kedua model identik 100%, (3) `mode="end_to_end"` mencatat `run_id` dan `configuration_id`, (4) `PATCH /api/v1/eval/runs/{run_id}/manual-grade` menyimpan skor manual di bawah RLS, dan (5) saat `LlamaServerManager` sedang memegang `exclusive_eval_lock()`, permintaan chat yang membutuhkan manajer lokal ditolak `503` informatif tanpa menyalakan server kedua.

- [ ] **Step 2: Jalankan tes untuk memastikan gagal**

Run: `e:\omnia\rag-locally\.venv\Scripts\python.exe -m pytest tests/test_eval_compare_and_rbac.py -v`
Expected: FAIL (`ModuleNotFoundError: No module named 'app.llama_manager'`).

- [ ] **Step 3: Implementasikan `app/llama_manager.py`, `app/demo_seeds.py`, dan endpoint `/api/v1/eval/*`**

Pastikan saat `llama-server` tidak di-spawn otomatis (misal mode tes unit atau `auto_spawn=False` tanpa server aktif), konfigurasi yang tidak terjangkau diberi `status_label="BELUM DIUJI"` secara jujur atau memakai klien injeksi pada tes. Hubungkan `app.state.llama_manager` di `app/api.py`.

- [ ] **Step 4: Jalankan tes hingga lulus**

Run: `e:\omnia\rag-locally\.venv\Scripts\python.exe -m pytest tests/test_eval_compare_and_rbac.py -v`
Expected: PASS dengan `0` kegagalan.

---

### Task 3: Benchmark A8 (`ingest-stages` & `arrival-rate`), Mesin Sizing (`app/sizing.py`), Matriks CSV/JSON, dan Generator Laporan LaTeX/PDF (R2)

**Files:**
- Create: `app/sizing.py`
- Create: `app/routes/benchmarks.py`
- Create: `benchmarks/scenarios/eximbank_pilot_scenario.json`
- Create: `scripts/generate_sizing_report.py`
- Modify: `app/api.py`
- Modify: `scripts/benchmark.py`
- Test: `tests/test_sizing_and_report.py`

**Interfaces:**
- Produces:
  - `app/sizing.py`:
    - `calculate_workload_targets(inp: SizingInput) -> SizingTargets` (implementasi eksak 6 rumus A8 + headroom + penanganan `feasible=False` bila `goodput_rps <= 0` atau `p95_ms > target_p95_ms`)
    - `compute_kv_cache_gib(n_layers: int, n_kv_heads: int, d_head: int, ctx_len: int, batch_size: int, bytes_per_elem: int = 2) -> float`
    - `GPU_SPECS`: spesifikasi resmi terverifikasi untuk `RTX 3050 Laptop 4 GB`, `NVIDIA L4 24 GB`, `NVIDIA L40 48 GB`, `NVIDIA L40S 48 GB`, `NVIDIA H100 SXM 80 GB`, `NVIDIA H100 PCIe 80 GB`, dan `NVIDIA H100 NVL 94 GB`.
  - Endpoint `GET /api/v1/benchmarks/catalog` (`eval:run`), `GET /api/v1/benchmarks/matrix.csv` (`eval:run`), dan `POST /api/v1/benchmarks/calculate` (`eval:run`).
  - Sub-perintah baru di `scripts/benchmark.py`: `ingest-stages` (menyimpan `benchmarks/results/ingest-stages.json`) dan `arrival-rate` (menyimpan `benchmarks/results/arrival-rate.json`).
  - `scripts/generate_sizing_report.py`: membangun `benchmarks/results/capacity-matrix.json`, `benchmarks/results/capacity-matrix.csv`, `docs/report/bab_sizing_dan_scaleup.tex`, dan `docs/report/laporan-sizing-dan-scaleup.pdf`, serta fungsi `verify_report_numbers() -> dict[str, Any]`.

- [ ] **Step 1: Tulis tes gagal di `tests/test_sizing_and_report.py`**

Uji: (1) keenam rumus kalkulator A8 menghasilkan angka eksak pada skenario uji, (2) profil `L40` dan `H100` selalu memiliki `status_label == "BELUM DIUJI"` pada throughput dan tidak memiliki perkalian rasio FLOPS/VRAM, (3) `target_p95_ms = 500` pada profil dengan `p95 = 1991 ms` menghasilkan `feasible == False` tanpa `ZeroDivisionError`, (4) `generate_sizing_report` menghasilkan `capacity-matrix.json`, `capacity-matrix.csv`, `.tex` bebas karakter em dash, serta `.pdf` valid (`%PDF-`), dan (5) `verify_report_numbers()` memvalidasi kecocokan angka terhadap `gpu.json`, `eximbank-scale.json`, dan `baseline-61.json` (serta melempar `AssertionError` jika angka dimanipulasi).

- [ ] **Step 2: Jalankan tes untuk memastikan gagal**

Run: `e:\omnia\rag-locally\.venv\Scripts\python.exe -m pytest tests/test_sizing_and_report.py -v`
Expected: FAIL (`ModuleNotFoundError: No module named 'app.sizing'`).

- [ ] **Step 3: Implementasikan `app/sizing.py`, `app/routes/benchmarks.py`, perluasan `scripts/benchmark.py`, dan `scripts/generate_sizing_report.py`**

Jalankan `scripts.benchmark ingest-stages` dan `scripts.benchmark arrival-rate` untuk merekam data terukur aktual di host RTX 3050 + CPU lokal, lalu jalankan `scripts.generate_sizing_report` untuk menerbitkan `capacity-matrix.{json,csv}`, `bab_sizing_dan_scaleup.tex`, dan `laporan-sizing-dan-scaleup.pdf`.

- [ ] **Step 4: Jalankan benchmark baru, generator laporan, dan tes hingga lulus**

Run: `e:\omnia\rag-locally\.venv\Scripts\python.exe -m scripts.benchmark ingest-stages --output benchmarks/results/ingest-stages.json`
Run: `e:\omnia\rag-locally\.venv\Scripts\python.exe -m scripts.benchmark arrival-rate --output benchmarks/results/arrival-rate.json`
Run: `e:\omnia\rag-locally\.venv\Scripts\python.exe -m scripts.generate_sizing_report`
Run: `e:\omnia\rag-locally\.venv\Scripts\python.exe -m pytest tests/test_sizing_and_report.py -v`
Expected: Seluruh berkas hasil dan laporan PDF terbuat serta seluruh tes PASS.

---

### Task 4: `DESIGN.md` dan Frontend React + TypeScript (`web/` -> `app/web_static/`) untuk Empat Halaman

**Files:**
- Create: `DESIGN.md`
- Create: `web/package.json`
- Create: `web/tsconfig.json`
- Create: `web/vite.config.ts`
- Create: `web/index.html`
- Create: `web/src/main.tsx`
- Create: `web/src/styles/app.css`
- Create: `web/src/api/client.ts`
- Create: `web/src/App.tsx`
- Create: `web/src/components/EvidenceModal.tsx`
- Create: `web/src/pages/DocumentsPage.tsx`
- Create: `web/src/pages/ChatPage.tsx`
- Create: `web/src/pages/EvaluationPage.tsx`
- Create: `web/src/pages/SizingPage.tsx`
- Create: `app/routes/web_ui.py`
- Modify: `app/api.py`
- Modify: `.gitignore`

**Interfaces:**
- Consumes: seluruh endpoint `/api/v1/*` dari Task 1 sampai Task 3.
- Produces:
  - Bundle produksi lokal di `app/web_static/` (`index.html` + aset hashed lokal) tanpa ketergantungan eksternal.
  - `app/routes/web_ui.py`: menyajikan `/` dan rute SPA (`/dokumen`, `/chat`, `/evaluasi`, `/sizing`) tanpa mengganggu `/api/v1/*`, `/docs*`, `/openapi.json`, atau `/health`.

- [ ] **Step 1: Tulis `DESIGN.md` dan siapkan proyek Vite React + TypeScript di `web/`**

Catat `Design Read`, dial `ENERGY 2 / RHYTHM 2 / MOTION 1`, palet terang & gelap terverifikasi WCAG AA, dan alasan satu kalimat per keputusan utama (R-31) di `DESIGN.md`. Pasang dependensi minimal lokal (`react`, `react-dom`, `typescript`, `vite`, `@vitejs/plugin-react`).

- [ ] **Step 2: Implementasikan shell navigasi berizin, toggle tema terang/gelap, modal bukti aksesibel, dan keempat halaman**

Pastikan:
- Login mendukung masuk cepat akun demo maupun input kredensial manual, menampilkan peran aktif, dan hanya menampilkan tab yang diizinkan `allowed_pages`.
- **Dokumen**: upload multi-berkas PDF/PNG/JPEG, unggah versi pengganti, indikator halaman & OCR, lencana `DATA DEMO`, daftar field `perlu_verifikasi`, form koreksi `doc:review`, dan modal crop/halaman yang menangani `403` PII dengan pesan jelas.
- **Chat**: pemilih dokumen/koleksi, 4 tombol pertanyaan contoh wajib (SOP Trade Finance, Perubahan Kebijakan, Perbandingan Versi, Pertanyaan Tanpa Bukti), streaming SSE real-time, klik kutipan membuka bukti berizin, dan tampilan `bukti_tidak_cukup` / galat `503` yang dapat ditindaklanjuti.
- **Evaluasi**: pemilih `isolated_model` vs `end_to_end`, pemilih suite preset, tabel jawaban & halaman bukti diharapkan vs ditemukan, metrik `retrieval_ms` / `ttft_ms` / `total_ms` / token / `run_id` / `configuration_id` / `cold_start_ms`, dan tombol simpan penilaian manual.
- **Benchmark & Sizing**: filter lengkap pada data `capacity-matrix.json`, lencana `TERUKUR` / `PROYEKSI` / `BELUM DIUJI`, grafik SVG berlegenda solid vs arsir proyeksi, tautan unduh CSV, dan kalkulator interaktif A8.

- [ ] **Step 3: Build frontend ke `app/web_static/` dan daftarkan `app/routes/web_ui.py`**

Run: `npm --prefix e:\omnia\rag-locally\web run build`
Expected: Exit code `0`, berkas `app/web_static/index.html` terbentuk, tanpa karakter em dash di seluruh `web/src/`.

---

### Task 5: Peluncur Satu Perintah (`scripts/run_demo.py`), Dokumentasi Urutan Klik Demo, Uji Browser End-to-End, dan Delivery Gate

**Files:**
- Create: `scripts/run_demo.py`
- Modify: `README.md`
- Test: `tests/test_end_to_end_demo_flow.py`

**Interfaces:**
- Consumes: `seed_demo_environment`, `LlamaServerManager`, `IngestWorker`, `create_app`, dan `app/web_static/`.
- Produces: perintah tunggal `.\.venv\Scripts\python.exe -m scripts.run_demo` dengan opsi `--port 8000`, `--no-llm`, dan `--check-only`.

- [ ] **Step 1: Tulis tes integrasi end-to-end di `tests/test_end_to_end_demo_flow.py`**

Uji alur wajib spesifikasi A7 secara utuh: (1) halaman `/` menyajikan bundle React lokal, (2) akun `klien-demo` mengunggah berkas -> worker memproses hingga `ready` -> tanya jawab streaming menghasilkan jawaban berkutipan -> klik kutipan membuka bukti -> pertanyaan tanpa bukti menghasilkan `bukti_tidak_cukup`, dan (3) perbandingan izin `klien-demo` vs `reviewer-demo` vs `evaluator-admin` menegakkan batas PII dan batas halaman evaluasi.

- [ ] **Step 2: Implementasikan `scripts/run_demo.py` dan perbarui `README.md`**

Dokumentasikan di `README.md`: hasil terukur baseline 61 dokumen, arsitektur skala dokumen dinamis, perintah satu baris menjalankan demo, daftar akun demo, URL lokal `http://127.0.0.1:8000`, urutan klik presentasi di hadapan klien Eximbank, serta lokasi laporan PDF `docs/report/laporan-sizing-dan-scaleup.pdf`.

- [ ] **Step 3: Jalankan verifikasi penuh (`pytest`, kontras WCAG, klik langsung seluruh kontrol di browser, dan `antislop` Delivery Gate)**

Run: `e:\omnia\rag-locally\.venv\Scripts\python.exe -m pytest -v`
Jalankan `scripts.run_demo`, periksa di browser melalui subagent `browser` pada ukuran desktop dan mobile serta tema terang dan gelap, rekam bukti klik elemen demi elemen sesuai `R-35`, pastikan `0` error konsol, lalu jalankan checklist lengkap **Delivery Gate `antislop`** dan komit bersih ke Git.
