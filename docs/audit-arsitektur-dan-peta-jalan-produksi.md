# Audit Arsitektur dan Peta Jalan Kesiapan Produksi Indonesia Eximbank

Dokumen ini merangkum hasil audit rekayasa menyeluruh terhadap repositori `rag-locally`, perbaikan kode yang telah diterapkan pada iterasi ini, serta peta jalan transisi dari prototipe lokal (RTX 3050 4 GB) menuju lingkungan pilot dan produksi Indonesia Eximbank (LPEI).

![Diagram Arsitektur Sistem DocIntel Lokal](system-design-arsitektur.png)

---

## 1. Ringkasan Perbaikan Rekayasa yang Telah Diterapkan

Seluruh temuan kritis dari tinjauan lintas disiplin telah ditutup langsung di kode dan diverifikasi:

1. **Garis Silsilah Versi Artefak (`migrations/versions/0007_artifact_version_lineage.py`)**
   - Menambahkan kolom `schema_version` dan `ocr_engine` pada `extracted_fields` dan `kk_members`, kolom `embedding_model` dan `chunker_version` pada `document_chunks`, serta `document_type_snapshot`, `schema_version`, `ocr_engine`, dan `is_audit_sample` pada `review_history`.
   - Perubahan aturan skema sertifikat atau pergantian mesin OCR kini tidak mencampur angka akurasi lintas versi (mencegah paradoks Simpson saat mengevaluasi peningkatan aturan).
2. **Interval Kredibel Bayesian Beta 95% dan Pemisahan Sampel Audit Acak (`app/field_quality.py`, `QualityPanel.tsx`)**
   - Menambahkan perhitungan eksak batas bawah satu sisi 95% menggunakan distribusi posterior $\text{Beta}(1 + \text{benar}, 1 + \text{salah})$ melalui dualitas Beta-Binomial. Contoh nyata: sampel kecil `2/2` (`100%` titik) menampilkan batas bawah 95% sebesar `36,8%`, sedangkan `100/100` menampilkan `97,1%`.
   - Menambahkan penanda `is_audit_sample` pada formulir verifikasi dan filter `?audit_only=true` pada `GET /api/v1/quality/fields` untuk memisahkan pemeriksaan acak tanpa bias dari koreksi oportunistik pada dokumen yang memang bermasalah.
3. **Penutupan Kasus `salah_lolos` pada Pindaian NIB (`app/certificate_fields.py`)**
   - Menangani kehilangan huruf tipis `l` pada singkatan jalan `Jl.` yang terbaca sebagai `J.` oleh PP-OCRv5 pada field alamat/lokasi (`J. Raya Industri No. 12, Bekasi` menjadi `Jl. Raya Industri No. 12, Bekasi`), menurunkan `salah_lolos` dari `1` menjadi `0` pada 112 sampel uji sertifikat digital dan pindaian.
4. **Penguncian Batas PII `is_sensitive` di Luar NIK (`app/security.py`, `app/ingest_pipeline.py`, `app/routes/documents.py`, `app/routes/review.py`, `app/training_export.py`)**
   - Menambahkan `mask_sensitive_field()` dan pola `NPWP_PATTERN` sehingga `NIK` maupun `NPWP` disamarkan di API, jejak `review_history`, log aplikasi, dan ekspor dataset kecuali pemanggil memegang izin `pii:read_unmasked`.
   - Mengunci pembukaan gambar crop (`crop_png_base64`) pada seluruh field berstatus `is_sensitive=True` (`pemegang_hak`, `tertanggung`, `npwp`, `nik`) bagi pengguna tanpa `pii:read_unmasked`, serta menaikkan sensitivitas dokumen secara otomatis minimal ke `confidential` (atau `sensitive_pii` bila memuat `NIK`/`NPWP`).
5. **Perbaikan Integrasi Portal Web A7 dan Evaluasi A8**
   - Memulihkan pendaftaran `web_ui.router` pada `app/api.py`, memperbaiki hitungan `processed_pages_count` (`status IN ('completed', 'done')`), mendukung pembukaan bukti dan koreksi NIK pada baris `kk_members`, mengunci `demo_only=True` pada `POST /api/v1/eval/compare` saat `document_id=None`, serta memperbaiki kontras tombol mode gelap WCAG AA (`#1d4ed8`, rasio `6,70:1`).

---

## 2. Evaluasi Mendalam Berdasarkan 11 Disiplin Rekayasa

### 2.1 Sistem Data-Intensif (*Designing Data-Intensive Applications*)
- **Kekuatan Saat Ini**: Pemisahan peran migrasi (`owner_engine`) dari koneksi aplikasi (`docintel_app` dengan `NOBYPASSRLS` dan `FORCE ROW LEVEL SECURITY`), klaim antrean `FOR UPDATE SKIP LOCKED`, serta publikasi versi baru (`publish_version`) dalam satu transaksi atomik per dokumen sudah mengikuti praktik penyimpanan relasional yang benar.
- **Batas Skala & Mitigasi Pilot**:
  - Pencarian vektor saat ini memakai pemindaian eksak (`force_exact_scan=True`) yang akurat 100% di bawah ~50.000 potongan dokumen dengan latensi `< 25 ms`, namun tumbuh linier $O(N)$. Saat korpus melampaui 100.000 potongan (~15.000 dokumen multi-halaman), aktifkan indeks `HNSW` pada `pgvector` dengan *iterative index scans* (`pgvector >= 0.8.0`) agar filter RLS tetap menghasilkan `top_k` penuh tanpa kehilangan kandidat (*post-filtering starvation*).
  - Simpan binari PDF dan crop terenkripsi tetap di penyimpanan objek/berkas (`EncryptedFileStore`), bukan `BYTEA` di PostgreSQL, agar ukuran *shared buffers* dan waktu *backup* basis data tetap ramping.

### 2.2 Pola Desain Pembelajaran Mesin (*Machine Learning Design Patterns*)
- **Kekuatan Saat Ini**: Sistem menerapkan pola *Fallback / Human-in-the-Loop* (`ditemukan` vs `perlu_verifikasi`), *Two-Phase Verification* (`_confirm_by_second_read` membaca ulang crop diperbesar 2,5x untuk field angka wajib pada pindaian), serta *Data & Model Versioning* melalui migrasi `0007`.
- **Peningkatan Tahap Pilot**: Tambahkan kalibrasi ambang keyakinan (*Platt scaling* atau *isotonic calibration*) per jenis field setelah terkumpul minimal 300 sampel audit berlabel dari dokumen asli nasabah Eximbank, karena skor softmax karakter PP-OCRv5 cenderung terlalu percaya diri pada huruf mirip (`0/O`, `1/l`, `8/B`).

### 2.3 Rekayasa Aplikasi AI (*AI Engineering*)
- **Kekuatan Saat Ini**: Pemisahan jalur deterministik (`structured_lookup` untuk field yang sudah diekstrak) dari jalur generatif (`SearchAndRAGService` untuk klausa naratif SOP/kebijakan), evaluasi terisolasi (`isolated_model` dengan potongan bukti identik antara Qwen3-1.7B dan Qwen3-4B), serta gerbang abstensi (`bukti_tidak_cukup`) yang membatalkan delta streaming (`event: reset`) bila kutipan tidak mendukung klaim.
- **Peningkatan Tahap Pilot**: Pada server GPU kelas data center (L40S 48 GB atau H100 80 GB), pindahkan runtime inferensi dari slot tunggal `llama-server` ke `vLLM` atau `SGLang` dengan *PagedAttention* dan *prefix caching* pada prompt sistem sehingga banyak analis kredit dapat bertanya bersamaan tanpa antrean serial.

### 2.4 Pencarian dan Temu Kembali (*Scaling Search and Retrieval for Contextual AI*)
- **Kekuatan Saat Ini**: Penggabungan pencarian leksikal PostgreSQL FTS (`to_tsvector('simple', ...)` + `ts_rank_cd`) dan vektor padat `multilingual-e5-small` menggunakan *Reciprocal Rank Fusion* (`RRF k=60`, bobot kata kunci `1,15`) memastikan nomor referensi dokumen (`EXIM-SKA-2026-0108`, kode HS, pasal SOP) tidak hilang oleh perataan semantik vektor.
- **Peningkatan Tahap Pilot**: Tambahkan kamus sinonim domain ekspor-impor Indonesia-Inggris (*Bill of Lading* <-> *Konosemen*, *Certificate of Origin* <-> *SKA*, *Sum Insured* <-> *Nilai Pertanggungan*) dan *cross-encoder reranker* ringan di CPU untuk 20 kandidat teratas sebelum dikirim ke LLM.

### 2.5 Integrasi Data Korporat (*Building Data Integration Solutions*)
- **Kekuatan Saat Ini**: Validasi *magic-bytes* di pintu masuk, kunci idempotensi per halaman (`.ocr.enc`), dan model pembaruan dokumen berbasis versi (`replace_document_id` menonaktifkan versi lama tanpa menghapus riwayat audit) mencegah duplikasi dan korupsi state saat gagal tengah jalan.
- **Arsitektur Dokumen Dinamis Eximbank**: Untuk integrasi dengan sistem inti bank (*Trade Finance Core*, DMS, atau portal nasabah), gunakan pola *Transactional Outbox* / *Change Data Capture (CDC)* satu arah ke antrean ingest lokal disertai *Dead-Letter Queue (DLQ)* bagi berkas rusak atau terproteksi sandi, serta rekonsiliasi hash SHA-256 harian agar revisi polis/adendum L/C selalu sinkron.

### 2.6 Privasi, Keamanan LLM, dan Kepatuhan UU PDP (*Privacy and Security for LLMs*)
- **Kekuatan Saat Ini**: Isolasi jaringan `enable_offline_network_guard()`, enkripsi berkas Fernet di disk, penimpaan nol saat penghapusan (`delete_key`), penyamaran `NIK`/`NPWP` (`mask_sensitive_field`), larangan pencatatan prompt/OCR mentah di log (`RedactingLogFilter`), pemeriksaan ulang izin sebelum dan sesudah generasi streaming, serta eksklusi gambar crop PII pada ekspor pelatihan (`redact_pii=True`).
- **Kontrol Tambahan Produksi**: Pisahkan kunci enkripsi per tenant menggunakan KMS/HSM internal bank (*envelope encryption* dengan rotasi kunci berkala), tambahkan pemindaian instruksi jahat (*indirect prompt injection* pada teks dokumen pihak ketiga) sebelum teks masuk ke blok bukti LLM, dan terapkan retensi otomatis terukur sesuai jadwal retensi arsip kredit.

### 2.7 Kesiapan Data untuk AI (*AI-Ready Data Blueprints*)
- **Kekuatan Saat Ini**: Pemotongan dokumen mempertahankan konteks kepala seksi (`heading: body`), menyimpan koordinat kotak pembatas (`bbox_json`) untuk pembuktian visual ke halaman asli, dan mewariskan klasifikasi sensitivitas terketat pada berkas gabungan (satu halaman KTP di dalam bundel pengajuan kredit otomatis mengunci seluruh bundel menjadi `sensitive_pii`).
- **Kontrol Tambahan Produksi**: Tambahkan langkah pemecahan bundel otomatis (*document splitting*) untuk berkas PDF pengajuan kredit 50-200 halaman yang memuat banyak dokumen berbeda (akta, NIB, laporan keuangan, SHGB, KTP pengurus) agar izin akses dan masa berlaku tiap sub-dokumen dapat dikelola secara granular.

### 2.8 Pembelajaran Mesin untuk Keuangan (*ML and Data Science Blueprints for Finance*)
- **Kekuatan Saat Ini**: Validasi silang urutan tanggal logis pada skema sertifikat (`tanggal_sampel <= tanggal_analisis <= tanggal_terbit`, `tanggal_mulai <= tanggal_akhir`), normalisasi mata uang eksplisit (`USD`, `IDR`, menolak angka tanpa kode mata uang ke `perlu_verifikasi`), serta pemisahan ketat data nasabah dari ringkasan evaluasi (`demo_only=True`).
- **Disiplin Validasi Pilot**: Saat melatih ulang model embedding atau pengekstrak dari umpan balik reviewer, lakukan pembagian latih-uji berdasarkan waktu dan berdasarkan grup debitur (*grouped temporal split* per `NPWP`/grup usaha), bukan acak per halaman, guna mencegah kebocoran informasi (*data leakage*) dari templat dokumen debitur yang sama.

### 2.9 Matematika Esensial Sains Data (*Essential Math for Data Science*)
- **Kekuatan Saat Ini**: Mengganti pelaporan rasio titik mentah (`k/n`) pada sampel kecil dengan batas bawah kredibel 95% berbasis konjugat $\text{Beta}(1 + s, 1 + f)$, serta pelaporan latensi menggunakan persentil terukur (`p50`, `p95`, `p99`) alih-alih rata-rata tunggal yang menyembunyikan ekor antrean GPU.
- **Aturan Ukuran Sampel Pilot**: Untuk membuktikan kepada komite risiko bahwa tingkat *false-accept* (`salah_lolos`) di bawah `1,0%` dengan tingkat keyakinan `95%`, diperlukan minimal $n = \lceil \ln(0,05) / \ln(0,99) \rceil = 299$ field otomatis yang diperiksa secara acak tanpa satu pun kesalahan (`299/299` memberi batas bawah 95% tepat `99,0%`).

### 2.10 Sains Data untuk Keputusan Bisnis (*Data Science for Business*)
- **Kerangka Nilai Harapan (*Expected Value*) Ekstraksi Dokumen Kredit**:
  - Biaya salah meloloskan nilai otomatis pada dokumen agunan/legalitas ($C_{\text{salah\_lolos}}$: salah nomor SHGB, nilai penjaminan, atau tanggal kedaluwarsa polis) jauh lebih tinggi daripada biaya waktu petugas memeriksa satu field yang ditandai ($C_{\text{review}}$: ~15-30 detik dengan bantuan *crop* langsung).
  - Dengan rasio biaya asimetris $C_{\text{salah\_lolos}} : C_{\text{review}} \ge 50 : 1$, aturan ambang keputusan optimal wajib mengutamakan *zero silent false-accept* (ragu = `perlu_verifikasi`), sembari menjaga laju penandaan palsu cukup rendah agar beban kerja petugas tetap terukur melalui metrik `flagged_really_wrong_rate`.

### 2.11 Algoritma dari Prinsip Dasar (*Data Science from Scratch*)
- **Kekuatan Saat Ini**: Seluruh komponen inti perhitungan skor (`RRF`, kemiripan kosinus ternormalisasi L2, reduksi kalimat relevan `scr_medium`, dan pencocokan token dukungan bukti `answer_supported_by_evidence`, termasuk perhitungan eksak fungsi Beta tidak lengkap via log-faktorial `math.lgamma`) ditulis transparan tanpa kotak hitam pustaka berat, sehingga setiap keputusan terima/tolak dapat diaudit baris demi baris oleh tim kepatuhan TI.

---

## 3. Peta Jalan Implementasi Bertahap untuk Indonesia Eximbank

| Tahap | Cakupan & Target Perangkat Keras | Kriteria Kelulusan Terukur (*Exit Gate*) |
| :--- | :--- | :--- |
| **Tahap 1: Demo & Validasi Fungsional** *(Selesai)* | Workstation lokal RTX 3050 4 GB + CPU 8-thread; 14 skema sertifikat sintetis + SOP/Kebijakan `DATA DEMO`; RBAC 3 peran + RLS PostgreSQL. | `100%` tes otomatis lulus; `0` kasus `salah_lolos` pada 112 sampel sertifikat sintetis; chat terukur `0,58 RPS` (`p95 <= 3 dtk`) pada Qwen3-4B; OCR CPU `585,6 hal/jam`. |
| **Tahap 2: Pilot Terbatas Data Asli Teranonimisasi** *(Minggu 1-4)* | 1x Server GPU kelas **NVIDIA L40S 48 GB** (atau L40 48 GB) + **CPU 32-64 vCPU** khusus worker PP-OCRv5; 500-1.000 berkas historis Trade Finance & Agunan di ruang isolasi bank. | Minimal `300` field otomatis per kelompok dokumen diperiksa lewat mode **Sampel Audit Acak** (`is_audit_sample=True`) dengan batas bawah 95% Beta `>= 98%` pada field kunci; throughput nyata L40S (`vLLM`) diukur untuk menggantikan label `PROYEKSI`. |
| **Tahap 3: Produksi Bertahap & Integrasi DMS** *(Minggu 5-10)* | Klaster **2x L40S 48 GB** (aktif-aktif untuk ketersediaan tinggi) atau **1x-2x H100 80 GB** bila beban konkuren melampaui 5 RPS; klaster PostgreSQL 16 HA + indeks `HNSW` + KMS/HSM internal. | Kepatuhan penuh audit keamanan TI & UU PDP (rotasi kunci KMS, uji penetrasi RLS & *prompt injection*); konektor CDC/Outbox ke DMS Trade Finance berjalan stabil dengan SLO `p95 <= 3,0 dtk` dan ketersediaan `>= 99,5%`. |
