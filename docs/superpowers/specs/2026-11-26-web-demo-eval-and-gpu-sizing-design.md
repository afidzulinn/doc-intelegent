# Desain Teknis A7, A8, dan R2: Website Demo & Evaluasi RAG Lokal serta Proyeksi Kapasitas GPU

Tanggal: 2026-11-26
Status: Draft menunggu persetujuan pengguna
Cakupan: Spesifikasi A7 (Website Demo & Evaluasi RAG), A8 (Proyeksi Kapasitas RTX 3050, L40, H100), dan R2 (Deliverable Website, Sumber Data Tunggal, dan Bab PDF Sizing & Scale-Up)

## 1. Tujuan dan Konteks Bisnis

Proyek ini menyediakan platform Document Intelligence dan RAG lokal tanpa koneksi internet untuk demo klien Indonesia Eximbank (LPEI) sekaligus evaluasi teknis AI/ML engineer. Sistem yang sudah berjalan di backend (FastAPI, PostgreSQL 16 + pgvector dengan `FORCE ROW LEVEL SECURITY`, PP-OCRv5 di CPU, `multilingual-e5-small` di CPU, dan `Qwen3` GGUF via `llama-server` loopback di RTX 3050 4 GB) membutuhkan antarmuka web lokal serta kerangka perencanaan kapasitas server produksi.

Dua audiens berbeda dilayani dari aplikasi yang sama dengan pemisahan hak akses di tingkat API backend:
1. **Audiens Demo Klien Bisnis (`klien-demo` dan `reviewer-demo`)**: Mengunggah dokumen (KTP, KK, sertifikat ekspor, SOP trade finance, kebijakan), memantau progres ekstraksi per halaman, meninjau crop field yang meragukan sesuai izin PII, dan melakukan tanya jawab berkutipan halaman tanpa terpapar kunci jawaban (ground truth) atau trace internal evaluasi.
2. **Audiens Evaluator dan Infrastruktur (`evaluator-admin`)**: Membandingkan kualitas model kelas ~2B (`Qwen3-1.7B-Q4_K_M`) dan `4B` (`Qwen3-4B-Q4_K_M`) secara terisolasi maupun end-to-end pada GPU 4 GB, memberi penilaian manual, memeriksa latensi retrieval/TTFT/token, serta menghitung kebutuhan kapasitas dari baseline terukur `RTX 3050 4 GB` menuju kandidat pilot `NVIDIA L40 48 GB` dan beban tinggi `NVIDIA H100 SXM 80 GB` (beserta profil terpisah `H100 PCIe 80 GB`, `H100 NVL 94 GB`, dan opsi `L4 24 GB` / `L40S 48 GB`).

## 2. Sasaran, Non-Sasaran, dan Anti-Sasaran

### Sasaran
- Menyediakan SPA React + TypeScript (`web/`) yang dikompilasi ke aset statis lokal (`app/web_static/`) dan disajikan langsung oleh FastAPI di satu port (`http://127.0.0.1:8000/`).
- Menyediakan satu perintah terdokumentasi (`python -m scripts.run_demo`) yang menyiapkan PostgreSQL lokal (`pgserver`), migrasi skema, akun demo lintas peran, data demo berlabel `DATA DEMO`, worker ingest latar belakang, dan server FastAPI.
- Membangun empat halaman fungsional penuh: **Dokumen**, **Chat**, **Evaluasi**, dan **Benchmark & Sizing**.
- Menambahkan pengukuran dekomposisi tahap ingest (`render`, `ocr`, `extract`, `embed`, `index`) serta uji laju kedatangan bertahap (`arrival-rate` / `goodput`) untuk chat pada profil lokal yang dapat diakses (`RTX 3050 4 GB`).
- Menyatukan seluruh hasil benchmark dalam berkas kanonik `benchmarks/results/capacity-matrix.json` dan `benchmarks/results/capacity-matrix.csv` yang menjadi sumber data tunggal bagi halaman **Benchmark & Sizing**, berkas LaTeX `docs/report/bab_sizing_dan_scaleup.tex`, dan dokumen PDF `docs/report/laporan-sizing-dan-scaleup.pdf`.

### Non-Sasaran
- Tidak membangun orkestrator klaster Kubernetes atau multi-node vLLM produksi di dalam repositori demo lokal Windows ini.
- Tidak memasang kompilator TeX eksternal berukuran gigabyte; generator Python menghasilkan kode sumber `.tex` LaTeX yang valid untuk Overleaf/TeXLive sekaligus merender `.pdf` terverifikasi secara lokal memakai `reportlab`.

### Anti-Sasaran (Kegagalan Desain yang Dilarang Keras)
- **Dilarang menebak performa GPU dengan perkalian rasio spesifikasi**: Dilarang mengalikan goodput atau throughput RTX 3050 dengan rasio VRAM, bandwidth memori, atau TFLOPS untuk mengklaim kapasitas L40 atau H100. Profil perangkat keras yang belum diuji langsung wajib berstatus `BELUM DIUJI` pada metrik throughput/latensi, dan kalkulator hanya menampilkan throughput minimum yang wajib dibuktikan saat pilot beserta screening kapasitas memori VRAM dari spesifikasi resmi.
- **Dilarang memisahkan peran hanya di tampilan UI**: Penyembunyian tab di React bukan kontrol keamanan. Endpoint ground truth, trace evaluasi, dan orkestrasi pergantian model wajib memeriksa izin `eval:run` di FastAPI; pembukaan crop/halaman KTP dan KK tetap wajib memeriksa `pii:read_unmasked` dan RLS PostgreSQL.
- **Dilarang memuat aset dari CDN saat aplikasi berjalan**: Font, ikon SVG, skrip, dan stylesheet harus lokal seluruhnya.
- **Dilarang melanggar aturan `antislop`**: Tanpa karakter em dash, tanpa gradien biru-ungu dekoratif, tanpa klaim atau angka tak bersumber, tanpa tombol mati, kontras teks memenuhi WCAG AA di mode terang maupun gelap, dapat dioperasikan penuh dengan keyboard, ukuran target sentuh minimum `44 x 44 px`, serta memiliki state kosong, memuat, dan galat yang menjelaskan tindakan lanjut di setiap halaman.

## 3. Pendekatan Arsitektur yang Dipilih

Dua alternatif telah dipertimbangkan bersama pengguna:
1. **Pendekatan 1 (Dipilih: Monolit Satu Port FastAPI + Bundle Statis Vite React/TS + Katalog CSV/JSON Tunggal)**: `web/` dibangun dengan Vite + React + TypeScript ke `app/web_static/` dan dilayani oleh FastAPI pada `127.0.0.1:8000` berdampingan dengan `/api/v1/*` dan `/docs`. Keunggulannya adalah nol konfigurasi CORS, satu port untuk demo klien, tahan mode offline ketat, dan mudah diuji end-to-end. Konsekuensinya adalah perlu satu langkah `npm run build` saat setup awal yang diotomatiskan oleh `scripts.run_demo`.
2. **Pendekatan 2 (Ditolak: Vite Dev Server `:5173` + FastAPI `:8000` Terpisah)**: Memudahkan hot-reload pengembangan tetapi menambah proses Node aktif, membuka dua port saat demo klien, dan rawan salah arah proxy.

## 4. Sistem Desain Visual (`DESIGN.md`, Opsi A: Editorial Perbankan Korporat)

- **Design Read**: Aplikasi operasional dokumen dan evaluasi kapasitas AI untuk direksi perbankan ekspor-impor serta engineer infrastruktur, bergaya editorial perbankan korporat, dengan dial `ENERGY 2 / RHYTHM 2 / MOTION 1`.
- **Alasan Satu Kalimat per Keputusan Utama (Kepatuhan R-31)**:
  - *Palet warna*: Latar kertas hangat mengurangi silau saat membaca tabel angka panjang di proyektor ruang rapat, biru tua institusional menegaskan hirarki navigasi utama, dan satu aksen tembaga dikhususkan hanya untuk item yang membutuhkan tindakan manusia (`perlu_verifikasi`, penanda `DATA DEMO`, dan batas kapasitas).
  - *Tema terang & gelap*: Tema terang menjadi bawaan presentasi bisnis, sedangkan toggle tema gelap penuh disediakan bagi analis/evaluator yang memeriksa crop dokumen dan metrik pada sesi panjang.
  - *Tipografi*: Sans sistem humanis (`Segoe UI`, `system-ui`, `-apple-system`, `sans-serif`) menjaga keterbacaan paragraf bahasa Indonesia secara offline tanpa request font keluar, dipasangkan dengan monospace (`Consolas`, `ui-monospace`, `monospace`) berfitur `tabular-nums` agar kolom latensi, token, dan NIK tersamar sejajar vertikal.
  - *Tata letak & ritme (`RHYTHM 2`)*: Setiap halaman disusun mengelilingi keputusan utamanya (antrean & inspeksi bukti di Dokumen, ruang percakapan & panel kutipan di Chat, matriks berdampingan di Evaluasi, serta tabel saring + kalkulator dua kolom di Sizing) alih-alih mengulang kartu seragam.
  - *Gerak (`MOTION 1`)*: Transisi dibatasi pada umpan balik fokus/hover dan indikator progres aktual, menghormati `prefers-reduced-motion: reduce`, tanpa animasi berulang tanpa henti.
  - *Identitas & aset (R-23)*: Menggunakan wordmark teks murni `DocIntel Lokal` dan label peran aktif tanpa membuat logo atau foto profil rekaan.
- **Kontras Warna Terverifikasi WCAG AA**:
  - Mode terang: teks utama `#14202E` di atas `#F7F6F2` (`15.9:1`) dan `#FFFFFF` (`16.6:1`); teks sekunder `#425265` di atas `#F7F6F2` (`7.3:1`); tombol primer `#0F2942` dengan teks `#FFFFFF` (`14.1:1`); aksen perhatian `#9A4406` dengan teks `#FFFFFF` (`5.6:1`); galat `#991B1B` di atas `#FEF2F2` (`7.5:1`); sukses `#14532D` di atas `#F0FDF4` (`8.6:1`).
  - Mode gelap: teks utama `#EDF2F7` di atas `#0D1520` (`15.2:1`) dan `#152232` (`13.1:1`); teks sekunder `#A3B4C6` di atas `#152232` (`6.7:1`); tombol primer `#2B6CB0` dengan teks `#FFFFFF` (`5.4:1`); aksen perhatian `#F59E0B` dengan teks `#14202E` (`9.4:1`).

## 5. Rancangan Keempat Halaman dan Kontrak Backend

### Pemisahan Tampilan Klien vs Evaluator/Admin
- Endpoint baru `GET /api/v1/auth/me` mengembalikan `user_id`, `username`, `tenant_id`, `role`, `permissions`, serta `view_mode` (`client` bila akun tidak memiliki `eval:run`, atau `evaluator` bila memiliki `eval:run`).
- Tiga akun utama di workspace `exim-demo` (ditambah akun isolasi tenant & suite benchmark CLI) disiapkan otomatis oleh `scripts.run_demo`:
  1. `klien-demo` (workspace `exim-demo`, izin `doc:upload`, `doc:read`, `pii:read_sensitive`, `search:query`, `confidential:read`): melihat halaman **Dokumen** dan **Chat** termasuk dokumen KTP/KK dengan **NIK tersamar** (`3208********7480`), namun **tanpa** `pii:read_unmasked` (sehingga tidak bisa membuka berkas/pratinjau halaman KTP/KK asli) dan tanpa menu Evaluasi/Sizing.
  2. `reviewer-demo` (workspace `exim-demo`, izin di atas ditambah `doc:review`, `pii:read_unmasked`): melihat halaman **Dokumen** dan **Chat**, dapat membuka crop serta pratinjau halaman KTP/KK penuh, dan menyetujui koreksi field `perlu_verifikasi`.
  3. `evaluator-admin` (workspace `exim-demo`, seluruh izin di atas ditambah `eval:run`, `dataset:export`, `doc:delete`): membuka keempat halaman penuh (**Dokumen**, **Chat**, **Evaluasi**, **Benchmark & Sizing**), serta dapat mengakses preset evaluasi CLI (`bench-a`) maupun preset korpus Eximbank (`exim-demo`) untuk fixture berlabel `is_demo_data=true`.
  *(Catatan: akun `tamu-cabang` di workspace `exim-cabang-lain` juga disiapkan untuk memverifikasi isolasi lintas-tenant RLS).*
- **Kontrak Kompatibilitas Bukti PII**: Endpoint lama `GET /api/v1/documents/{id}/evidence/{target_id}` tetap mengembalikan `200` dengan `crop_png_base64: null` dan nilai NIK tersamar ketika pemanggil tidak memiliki `pii:read_unmasked` (menjaga kompatibilitas penuh dengan suite regresi lama), sedangkan endpoint berkas/gambar halaman (`GET /api/v1/documents/{id}/file` dan endpoint baru `GET /api/v1/documents/{id}/pages/{page_num}/preview`) mengembalikan `403` eksplisit pada KTP/KK bila `pii:read_unmasked` tidak dimiliki.

### Migrasi Skema `0004_demo_flags_and_eval_runs.py`
- Menambahkan kolom `is_demo_data BOOLEAN NOT NULL DEFAULT false` pada tabel `documents` (diisi `true` untuk fixture demo bawaan dan unggahan yang ditandai sebagai fixture latihan) agar UI menampilkan penanda `DATA DEMO` secara eksplisit dan endpoint ground truth evaluasi menolak membocorkan dokumen non-demo.
- Menambahkan tabel `eval_runs` (dilindungi `FORCE ROW LEVEL SECURITY` berdasarkan `tenant_id`) untuk menyimpan `run_id`, `configuration_id`, `eval_mode` (`isolated_model` atau `end_to_end`), `summary_json`, `items_json` (termasuk penilaian manual), dan `created_at`.

### Halaman 1: Dokumen (`/dokumen`)
- **Fitur UI**:
  - Area pilih/seret batch PDF, PNG, dan JPEG dengan validasi ukuran/format sebelum kirim serta bilah progres unggah per berkas (`queued`, `processing`, `needs_review`, `ready`, `failed`).
  - Tabel dan panel inspeksi dokumen yang menampilkan: penanda `DATA DEMO` (bila `is_demo_data=true`), nomor versi (`v1`, `v2`), jumlah halaman total, jumlah halaman yang membutuhkan OCR (`extraction_method = 'paddleocr_ppocrv5'`), tahap berjalan (`Menunggu antrean`, `Memproses halaman k dari N`, `Perlu review field`, `Siap dicari`, atau pesan kegagalan), tabel hasil ekstraksi field/anggota KK, dan daftar khusus field berstatus `perlu_verifikasi`.
  - Tombol unggah versi baru (`POST /api/v1/documents/{id}/versions`) pada dokumen yang sudah ada untuk mendemonstrasikan pembaruan kebijakan dan perbandingan versi di halaman Chat.
  - Modal pratinjau sumber (dapat ditutup dengan `Escape`): memuat crop bukti (`GET /api/v1/documents/{id}/evidence/{target_id}`) atau gambar render halaman (`GET /api/v1/documents/{id}/pages/{page_num}/preview`). Jika akun tidak memegang `pii:read_unmasked` pada dokumen KTP/KK, backend mengembalikan `403` dengan pesan tindakan yang jelas.
  - Formulir koreksi field/baris KK langsung bagi pemegang `doc:review` (`PATCH /api/v1/documents/{id}/review`).
- **Tambahan Backend**:
  - Memperkaya `GET /api/v1/documents` dan `GET /api/v1/documents/{id}` dengan `is_demo_data`, `page_count`, `ocr_pages_count`, `processed_pages_count`, dan `current_stage`.
  - Menambahkan `GET /api/v1/documents/{id}/pages/{page_num}/preview` yang merender halaman PDF (150 DPI PNG) atau gambar asli secara on-demand dari penyimpanan terenkripsi dengan penegakan RLS + pemeriksaan `pii:read_unmasked` identik dengan unduhan berkas asli.

### Halaman 2: Chat (`/chat`)
- **Fitur UI**:
  - Pemilih cakupan pencarian: seluruh koleksi yang diizinkan akun, filter per jenis dokumen, atau satu dokumen spesifik.
  - Tombol contoh pertanyaan sekali klik yang mencakup empat kategori wajib:
    1. *SOP Trade Finance* (batas SLA pemeriksaan dokumen L/C ekspor pada `SOP-Trade-Finance-2026-v2.pdf`).
    2. *Perubahan Kebijakan* (ketentuan baru setelah pembaruan versi dokumen kebijakan melalui `POST /api/v1/documents/{id}/versions`, di mana versi lama dinonaktifkan sesuai prinsip retensi UU PDP dan kutipan menampilkan nomor versi aktif terbaru).
    3. *Perbandingan Versi* (membandingkan ketentuan antara dokumen aktif `SOP-Trade-Finance-2025-v1.pdf` dan `SOP-Trade-Finance-2026-v2.pdf` di ruang kerja `exim-demo` sehingga kedua sumber dikutip berdampingan tanpa melanggar isolasi `is_active = true` pada penggantian versi dokumen tunggal).
    4. *Pertanyaan Tanpa Bukti* (pertanyaan di luar cakupan dokumen yang diizinkan untuk memicu `bukti_tidak_cukup`).
  - Tampilan jawaban streaming kata demi kata melalui SSE (`POST /api/v1/query/stream`), lengkap dengan lencana status (`ok`, `bukti_tidak_cukup`, `pilihan_dokumen`) serta metrik ringkas (`retrieval_ms`, `ttft_ms`, `total_ms`).
  - Kartu kutipan menampilkan nama dokumen, versi (`v1`/`v2`), nomor halaman, dan cuplikan teks sesuai izin. Mengklik kutipan membuka modal halaman/crop melalui endpoint berizin (`/evidence/{target_id}` dan `/pages/{page_num}/preview`).
  - Penanganan galat yang dapat ditindaklanjuti (misal saat `llama-server` belum dinyalakan menampilkan perintah menyalakannya atau opsi beralih ke mode ekstraktif deterministik jika diizinkan, serta pesan jelas saat sesi/izin dicabut).
- **Tambahan Backend**:
  - `POST /api/v1/query/stream`: Mengirim aliran event SSE (`stage`, `delta`, `result`, `error`). Untuk inferensi `llama-server`, memanggil streaming OpenAI-compatible di loopback, mencatat `ttft_ms` saat token pertama tiba, lalu menjalankan gerbang verifikasi bukti (`answer_supported_by_evidence`) dan pemeriksaan ulang izin (`current_permissions`) sebelum merilis status akhir `ok` dan daftar kutipan (lengkap dengan `version` dokumen dari tabel `documents`). Jika bukti tidak mendukung draf jawaban, event `result` akhir mengganti jawaban dengan `status: "bukti_tidak_cukup"` dan mengosongkan teks klaim yang tidak didukung bukti.

### Halaman 3: Evaluasi (`/evaluasi`, wajib izin `eval:run`)
- **Fitur UI**:
  - Memuat set pertanyaan dan ground truth yang sama dengan benchmark CLI melalui `GET /api/v1/eval/presets` (hanya untuk fixture `DATA DEMO`).
  - Pemilih dua mode perbandingan:
    1. **Mode Model Terisolasi (`isolated_model`)**: Menjalankan retrieval satu kali per pertanyaan, lalu menyuplai potongan bukti yang **100% identik** ke `Qwen3-1.7B-Q4_K_M` (wakil kelas ~2B) dan `Qwen3-4B-Q4_K_M`.
    2. **Mode End-to-End (`end_to_end`)**: Membandingkan kombinasi strategi retrieval (`keyword`, `dense`, `hybrid`) + reduksi konteks (`full`, `scr_medium`, `scr_minimal`) + model secara menyeluruh.
  - Eksekusi berurutan pada GPU 4 GB: Ketika kedua model dipilih pada mesin RTX 3050 4 GB, backend menjalankan semua sampel pada `Qwen3-1.7B` terlebih dahulu, menghentikan proses `llama-server` pertama hingga VRAM bersih, menyalakan `Qwen3-4B`, dan mencatat `cold_start_ms` / `model_swap_ms`. Jika bobot atau `llama-server` tidak aktif dan pengguna memilih tanpa auto-spawn, konfigurasi tersebut ditandai jujur sebagai `BELUM DIUJI` (atau memuat rekaman terukur terakhir dari `gpu.json` dengan label `REKAMAN BENCHMARK` yang dibedakan jelas dari run baru).
  - Tabel perbandingan per pertanyaan menampilkan: jawaban tiap konfigurasi, kutipan, halaman bukti yang diharapkan (`expected_page`) vs halaman yang ditemukan (`retrieved_pages`), `retrieval_ms`, `ttft_ms` (jika diukur melalui streaming), `total_ms`, `prompt_tokens`, `output_tokens`, `run_id`, dan `configuration_id`.
  - Kontrol penilaian manual per baris oleh evaluator untuk tiga aspek: *Kebenaran Jawaban*, *Dukungan Kutipan*, dan *Keputusan Abstensi saat Bukti Kurang*, yang disimpan melalui `PATCH /api/v1/eval/runs/{run_id}/manual-grade`.

### Halaman 4: Benchmark dan Sizing (`/sizing`, wajib izin `eval:run`)
- **Sumber Data Tunggal**: Membaca `GET /api/v1/benchmarks/catalog` yang langsung menyajikan isi `benchmarks/results/capacity-matrix.json` (dan menyediakan tautan unduh `capacity-matrix.csv`), berkas yang sama persis dengan yang dikonsumsi oleh generator LaTeX/PDF.
- **Tabel & Grafik Benchmark dengan Filter**:
  - Filter interaktif berdasarkan `hardware` (`RTX 3050 4 GB`, `L4 24 GB`, `L40 48 GB`, `L40S 48 GB`, `H100 SXM 80 GB`, `H100 PCIe 80 GB`, `H100 NVL 94 GB`), `model`, `jumlah_halaman`, `proporsi_scan`, `concurrency`, dan `ocr_aktif` (`idle` vs `bersama batch OCR`).
  - Lencana status konsisten dengan teks + warna: `TERUKUR`, `PROYEKSI`, dan `BELUM DIUJI`, disertai jumlah sampel (`n_samples`), detail perangkat, `configuration_id`, dan `run_id` (atau dasar proyeksi memori).
  - Grafik batang/garis SVG lokal berlegenda eksplisit yang membedakan titik `TERUKUR` (batang solid) dari target/batas `PROYEKSI` (pola arsir/garis putus) agar pembaca tidak pernah menyamakan keduanya.
- **Kalkulator Kapasitas Lokal**:
  - Input berlabel lengkap: `dokumen_per_hari`, `rata_rata_halaman_per_dokumen`, `proporsi_scan` (0 sampai 1), `jendela_ingest_jam`, `faktor_waktu_efektif` (default `0.85`), `headroom` (misal `0.25`), `request_di_menit_sibuk`, dan `target_p95_ms`.
  - Menghitung rumus A8 secara eksak:
    - `total_halaman_per_hari = dokumen_per_hari * rata_rata_halaman_per_dokumen`
    - `halaman_scan_per_hari = total_halaman_per_hari * proporsi_scan`
    - `jam_efektif = jendela_ingest_jam * faktor_waktu_efektif`
    - `target_total_halaman_per_jam = total_halaman_per_hari / jam_efektif`
    - `target_scan_per_jam = halaman_scan_per_hari / jam_efektif`
    - `target_chat_RPS = request_di_menit_sibuk / 60`
    - `target_chat_RPS_headroom = target_chat_RPS * (1 + headroom)`
  - Untuk profil `TERUKUR` (`RTX 3050 4 GB`), menampilkan jumlah replika inferensi `ceil(target_chat_RPS_headroom / goodput_per_replica)` dan kebutuhan worker CPU OCR secara terpisah (`ceil(target_scan_per_jam / scan_pages_per_hour_terukur)`), lengkap dengan peringatan bahwa validasi load test tetap wajib karena replika berbagi CPU/DB/storage.
  - Untuk profil yang `BELUM DIUJI` (`L40 48 GB`, `H100 SXM 80 GB`, dsb.), **tidak menghitung jumlah replika tebakan**, melainkan menampilkan screening kecukupan memori VRAM (`VRAM_Weights + VRAM_KV_Cache + VRAM_Runtime + alokasi OCR GPU bila ada`) serta angka **throughput ingest dan goodput chat minimum per replika yang wajib dibuktikan pada saat pilot** untuk skenario beban Rendah, Menengah, dan Tinggi.

## 6. Metodologi Pengukuran A8 dan Generator Laporan PDF R2

1. **Tambahan Pengukuran di `scripts/benchmark.py`**:
   - Sub-perintah `ingest-stages`: Mengukur pemisahan waktu `render_ms`, `ocr_ms`, `extract_ms`, `embed_ms`, dan `index_ms` pada komposisi workload Eximbank serta melaporkan `scan_pages_per_hour`, `total_pages_per_hour`, dan `docs_per_hour` baik saat berjalan sendiri maupun bersamaan dengan beban chat.
   - Sub-perintah `arrival-rate`: Menguji chat dengan laju kedatangan bertahap (`offered_rps`: `0.10`, `0.25`, `0.50`, `1.00` req/s pada `RTX 3050 4 GB` / `llama-server` satu slot, serta baseline SQL/deterministik), mencatat `completed_rps`, `p95_ms`, `ttft_p95_ms`, `timeouts`, `queue_depth_peak`, `dropped_requests`, dan `goodput_rps` (request sukses per detik yang memenuhi target `p95` dan validasi bukti).
2. **Pembangun Matriks & Laporan (`scripts/generate_sizing_report.py`)**:
   - Mengagregasi berkas mentah (`gpu.json`, `eximbank-scale.json`, `eximbank-scale-scan25.json`, `baseline-61.json`, `ingest-stages.json`, `arrival-rate.json`) menjadi `benchmarks/results/capacity-matrix.json` dan `benchmarks/results/capacity-matrix.csv`.
   - Menghasilkan bab LaTeX `docs/report/bab_sizing_dan_scaleup.tex` dan merender PDF `docs/report/laporan-sizing-dan-scaleup.pdf` yang memuat:
     - Tabel profil GPU (`RTX 3050 Laptop 4 GB`, `NVIDIA L40 48 GB`, `NVIDIA L40S 48 GB`, `NVIDIA H100 SXM 80 GB`, `NVIDIA H100 PCIe 80 GB`, `NVIDIA H100 NVL 94 GB`) berisi varian, VRAM tersedia, model, runtime (`llama.cpp` lokal vs kandidat `vLLM`/`TensorRT-LLM`), concurrency, throughput ingest, goodput chat, `p95`, peak VRAM, status (`TERUKUR` / `PROYEKSI` / `BELUM DIUJI`), dan `run_id` atau dasar proyeksi memori.
     - Analisis pemisahan bottleneck CPU OCR vs GPU inferensi, rumus KV-cache (`2 * n_layers * n_kv_heads * d_head * ctx_len * batch * bytes`), dan tiga skenario beban klien (Rendah, Menengah, Tinggi) ditambah satu skenario hitung yang parameternya dibaca dari berkas JSON skenario yang dapat diedit.
     - Grafik kapasitas vektor berlegenda hasil `TERUKUR` vs `PROYEKSI Target Pilot`.
     - Daftar pengujian wajib di perangkat pilot sebelum pengadaan GPU.
   - Menjalankan verifikasi silang otomatis (`verify_report_numbers`) yang mencocokkan angka di JSON/CSV matriks dan teks laporan terhadap berkas hasil mentah.

## 7. Keputusan Teknis yang Ditetapkan Builder & Rencana Pengujian

### Keputusan Builder (Dapat Dikoreksi Pengguna)
1. **Stack UI tanpa dependensi eksternal**: Menggunakan Vite + React 19 + TypeScript murni dengan CSS variabel sesuai `DESIGN.md` tanpa CDN atau pustaka komponen berat agar bundle kecil, bebas konflik aksesibilitas, dan cepat dikompilasi lokal.
2. **Manajer Proses Tunggal `llama-server` (`app/llama_manager.py`)**: Karena RTX 3050 4.096 MiB tidak dapat memuat `Qwen3-1.7B` (`1.788 MiB`) dan `Qwen3-4B` (`3.215 MiB`) secara bersamaan, satu supervisor thread-safe mengelola lifecycle `llama-server` di port loopback. Saat `scripts.run_demo` dijalankan dengan GPU tersedia, model default untuk `/chat` adalah `Qwen3-4B-Q4_K_M.gguf` (kandidat terbaik 5/6 jawaban & 6/6 kutipan). Ketika `/evaluasi` menjalankan perbandingan berurutan `1.7B -> 4B` (maksimal `8` sampel sinkron per run), supervisor memegang kunci eksklusif, mencatat `cold_start_ms` / `model_swap_ms`, mengembalikan `503` yang informatif bila ada request chat masuk di tengah pergantian model, lalu mengembalikan `Qwen3-4B` setelah selesai.
3. **Isolasi Korpus Preset CLI vs Demo Klien**: Korpus teknis `seed_corpus` dari `scripts/benchmark.py` disimpan di tenant terpisah `bench-a` (tidak terlihat oleh `klien-demo` di `exim-demo` berkat RLS), sementara `evaluator-admin` di `/evaluasi` dapat memilih baik **Suite Benchmark CLI (`bench-a`, selaras 1:1 dengan `gpu.json` & `rag.json`)** maupun **Suite Demo Eximbank (`exim-demo`)**.
4. **Profil GPU, Model Kandidat Server, dan Ambang Goodput Default**:
   - Matriks kapasitas (`capacity-matrix.{json,csv}`), halaman `/sizing`, dan tabel PDF memuat tujuh profil eksplisit: `RTX 3050 Laptop 4 GB` (`TERUKUR`), `NVIDIA L4 24 GB`, `NVIDIA L40 48 GB`, `NVIDIA L40S 48 GB`, `NVIDIA H100 SXM 80 GB`, `NVIDIA H100 PCIe 80 GB`, dan `NVIDIA H100 NVL 94 GB`.
   - Untuk setiap GPU server yang belum diuji fisik, matriks memisahkan baris **paritas model** (`Qwen3-4B` konteks `3.072` untuk perbandingan hardware murni) dan baris **kandidat optimasi server** (`vLLM` / `TensorRT-LLM` continuous batching dengan `Qwen3-4B` BF16/FP8 serta `Qwen3-14B` FP8/AWQ, dengan perhitungan eksplisit bobot + KV-cache + runtime buffer + cadangan OCR bila berbagi GPU). Seluruh throughput profil yang belum diakses ditandai `BELUM DIUJI`.
   - Skenario beban klien default ditetapkan dalam tiga tingkat yang dapat diedit di kalkulator & berkas JSON skenario: **Rendah** (`120` dok/hari, `3` hal/dok, `25%` scan, jendela `8` jam, `6` req/menit sibuk), **Menengah** (`600` dok/hari, `4` hal/dok, `35%` scan, jendela `8` jam, `24` req/menit sibuk), dan **Tinggi** (`2.500` dok/hari, `5` hal/dok, `50%` scan, jendela `10` jam, `90` req/menit sibuk), dengan `target_p95_ms` default `3.000 ms` dan penanganan eksplisit bila `goodput_rps == 0` (ditampilkan sebagai *tidak memenuhi target p95 pada profil ini*, tanpa pembagian nol).

### Verifikasi End-to-End Wajib
1. Pengujian otomatis `pytest` mencakup: pemisahan izin `klien-demo` vs `reviewer-demo` vs `evaluator-admin` (`403` saat klien mengakses `/api/v1/eval/*` atau pratinjau/berkas KTP asli, serta `200` dengan `crop_png_base64: null` pada `/evidence`), alur `upload -> status ready -> chat streaming -> buka kutipan`, pertanyaan tanpa bukti (`bukti_tidak_cukup`), evaluasi `isolated_model` vs `end_to_end`, serta kecocokan angka kalkulator/laporan terhadap berkas mentah benchmark.
2. Verifikasi klik langsung di browser pada `http://127.0.0.1:8000` untuk keempat halaman, kedua tema (terang & gelap), lebar mobile & desktop, navigasi keyboard (`Tab`, `Enter`, `Escape`), dan audit penuh **Delivery Gate `antislop`** sebelum penyerahan akhir.
