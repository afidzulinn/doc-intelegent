# Rencana implementasi

## Studio alur dan Docker pada 16 Desember 2026

- [x] Petakan kode aplikasi melalui lima diagram Archify dan [indeks interaktif per berkas](workflow/index.html).
- [x] Pisahkan simulasi kanvas dari sepuluh tahap aktual dan dari keputusan rilis ambang.
- [x] Uji drag-and-drop, undo/redo, hubungan wajib, penyimpanan lokal, mode gelap dan layar ponsel di browser.
- [x] Revisi presentasi V.3 dan periksa 32 halaman PDF beserta tautan pendamping.
- [x] Jalankan [Compose CPU](workflow/README.md) di Docker Desktop Windows dengan kontainer Linux AMD64. Uji PDF digital, gambar sintetis, pemuatan ulang data dan kelima halaman aplikasi.
- [x] Bangun image Linux ARM64, lalu uji API dan worker di bawah emulasi dengan PostgreSQL uji terpisah. PDF memakai teks digital dan PNG menjalankan OCR. Kedua berkas sintetis mencapai status `ready` pada kedua arsitektur.
- [x] Periksa 223 tampilan berkas dan 660 hubungan pada indeks, buka kelima diagram secara luring dan validasi build dari hasil ekstraksi `dist/docintel-local.zip`.
- [ ] Uji pada host macOS dan Linux fisik, serta pada sampel operasional berlabel yang disetujui.
- [ ] Ulangi pengujian kumpulan benchmark setelah manifest `dataset/messy/manifest_messy.json` tersedia.

Hasil pytest lokal pada CPU dengan ONNX Runtime 1.22.1 dan tiga model PP-OCRv5 mobile terverifikasi mencatat 207 lulus, satu gagal karena manifest tersebut tidak ada, dua dilewati karena prasyarat baseline dan OCRia belum tersedia, serta satu uji paritas GPU dikecualikan. Uji integrasi Docker memeriksa jalur pemrosesan dan status. Akurasi dokumen operasional masih memerlukan label independen.

## Evaluasi OCR adaptif pada 16 Desember 2026

[Laporan dan hasil pengujian](agentic-ocr/README.md) melengkapi fase awal di bawah. Dukungan pindai pada lingkungan ini masih terbatas oleh ketersediaan bobot dan manifest.

- [x] Audit ulang jalur awal, keputusan arsitektur dan pembanding E0.
- [x] Graf lokal dengan anggaran, refleksi kemampuan dan riwayat, pengujian penghentian, pembatalan serta pemulihan NIK menggunakan pembaca tiruan.
- [x] Pengamatan Indonesia, Inggris, campuran dan tidak diketahui serta normalisasi dengan acuan sintetis.
- [x] Migrasi maju, RLS, bukti terenkripsi, perlindungan mode pembanding dan pengujian API di PostgreSQL sementara.
- [x] Panel detail, tinjauan dan pemantauan dengan verifikasi build terpisah.
- [x] Umpan balik pertama per kolom, pemisahan grup dan perbandingan kalibrasi pada data uji.
- [x] Ablasi E0 sampai E5 untuk 60 PDF digital sintetis.
- [ ] Uji keenam regresi tertahan dengan bobot dan manifest resmi. Ukur dampak pemulihan pada pindai berlabel dan perangkat sasaran.
- [ ] Verifikasi alur petugas di browser, pembatasan sumber daya, rotasi kunci dan kebijakan retensi.
- [ ] Evaluasi terpisah strategi terlatih, kalibrasi produksi, manfaat pengulangan dan VLM dengan persetujuan versi sebelum E6 dan E7.

Acuan: prompt induk IDP dan [analisis kesenjangan](architecture-gap-analysis.md). Setiap fase ditutup dengan tes yang lulus. Kotak yang dicentang berarti sudah dikerjakan dan diuji; tanggal di sebelahnya adalah tanggal selesai.

## Fase 1: Penilaian repo dan pemangkasan ruang lingkup

- [x] Inventaris repo per berkas (hapus / ubah / tetap) - 27 Nov 2026
- [x] Verifikasi model, lisensi, dan API dari sumber resmi: [research-references.md](research-references.md) - 27 Nov 2026
- [x] Analisis kesenjangan dan ADR 0001 sampai 0006 - 27 Nov 2026
- [x] Cadangkan kode, dokumen, dan diff yang belum di-commit ke `storage/backup-sebelum-rombak-2026-11-27/` - 27 Nov 2026
- [x] Hapus modul, rute, tes, halaman web, dan skrip chatbot/RAG/embedding (13 modul `app/`, 3 rute, 3 skrip, 11 berkas tes, 3 halaman web) - 27 Nov 2026
- [x] Potong bagian RAG dari berkas campuran (ingest, API, launcher, demo, web, skrip evaluasi, laporan) - 27 Nov 2026
- [x] Migrasi `0009`: hapus `document_chunks`, `rag_feedback*`, `eval_runs`, ekstensi `vector` - 27 Nov 2026
- [x] Hapus dependensi `pgvector`, `sentence-transformers`, `langchain-*`, `ragas` dari `pyproject.toml` - 27 Nov 2026
- [x] Pengaturan sistem: pilihan model penjawab diganti pilihan perangkat baca (CPU/GPU) - 27 Nov 2026
- [x] Halaman yang kehabisan memori kartu grafis dibaca ulang di CPU, tidak gagal - 27 Nov 2026
- [x] `AGENTS.md`, `CLAUDE.md`, README, arsitektur, keamanan, panduan Swagger, DESIGN diperbarui - 27 Nov 2026
- [x] Tes: 132 tes, 131 lulus. Satu gagal karena folder `swagger_portal` terhapus dari luar sesi ini (aset halaman Swagger); belum dipulihkan menunggu konfirmasi - 27 Nov 2026
- [x] Sisa tanya jawab dibersihkan: setelan model penjawab, pencarian, dan Langfuse di `app/config.py` dan `.env.example`; tes chat lama; log latih E5 (`checkpoints/`); hasil ukur RAG; dokumen dan diagram arsitektur chat; bagian chat di `hasil-pengukuran.md`, panduan demo, dan laporan LaTeX; basis data baru tidak lagi butuh pgvector (`0001` tidak membuat ekstensi `vector`, Docker memakai `postgres:16`) - 1 Des 2026
- [ ] Hapus berkas model yang tidak dipakai lagi dari disk (`models/multilingual-e5-small`, `models/llm/*.gguf`) setelah dikonfirmasi pemilik

## Fase 2: Irisan vertikal ujung ke ujung

- [x] Representasi kanonik `canon-1` (Pydantic) dan builder (`app/canonical/`) - 1 Des 2026
- [ ] Penyimpanan representasi kanonik `canon-1` per versi dokumen di PostgreSQL
- [ ] Ekstraksi generik untuk dokumen tak dikenal: pasangan label-nilai, identitas (NIK, NPWP, nomor), tanggal, jumlah uang (Decimal), dengan bukti
- [x] Tabel dari pindaian: deteksi struktur baris/kolom kombinatorial dari kotak OCR (`app/canonical/tables.py`) - 1 Des 2026
- [ ] Tabel database `extracted_tables` dan penulisan otomatis saat ingest
- [ ] Ekspor JSON, CSV, XLSX per dokumen dan per kumpulan (`POST /documents/{id}/export`, unduh dari web)
- [ ] `GET /documents/{id}/extraction`, `/classification`, `/validation`, `/pages`

## Fase 3: Adaptor baca tambahan

- [x] PP-OCRv5 dan PP-OCRv6 small/medium, ONNX Runtime CPU - 26 Nov 2026
- [x] OCR di GPU lewat ONNX Runtime CUDA (`OCR_DEVICE=gpu`) - 27 Nov 2026
- [x] Adaptor pembanding `OCRia-nano-1` (LlamaIndex 8,1M param, ONNX Runtime native di `app/ocria_nano.py`) + benchmark 60 dokumen dan `raw_data_sample_1` - 1 Des 2026
- [x] Adaptor PaddleOCR-VL (1.5 dan 1.6 GGUF) lewat `llama-server` di `app/vlm_adapter.py`, termasuk mode `OCR:`, `Table Recognition:` (parser OTSL/HTML/Markdown ke `canon-1`), dan deteksi pengulangan - 1 Des 2026
- [ ] Adaptor Docling untuk PDF digital dan Office
- [x] Registri model di kode (`app/model_registry.py`) dengan checksum SHA-256, lisensi, perangkat, presisi: [model-registry.md](model-registry.md) - 1 Des 2026

## Fase 4: Pra-proses adaptif dan rute halaman

- [x] Metrik kualitas per halaman (`app/page_quality.py`, tercatat pada `PageInspectionResult`) - 1 Des 2026
- [ ] Penyimpanan persisten `page_quality_metrics` ke PostgreSQL
- [x] Pra-proses adaptif hanya bila metrik memintanya; validasi homografi well-posed, deskew Huber IRLS, dan matriks koordinat 3x3 disimpan di `PreprocessResult` - 1 Des 2026
- [ ] PP-LCNet doc_ori untuk halaman terbalik 180 derajat; UVDoc hanya untuk halaman melengkung
- [ ] Mesin rute per halaman dengan alasan tercatat dan batas percobaan ulang
- [x] Profil perangkat keras dari deteksi (`app.model_registry.detect_hardware_profile`) - 1 Des 2026

## Fase 5: Klasifikasi, pemisahan, dokumen tak dikenal

- [ ] Taksonomi dari konfigurasi, kelas "Unknown" eksplisit
- [ ] Segmen dokumen di dalam satu PDF (batas dokumen) dan tabel `document_segments`
- [ ] Registri skema dokumen dikenal (KTP, KK, sertifikat, lalu faktur, rekening koran, dll.)
- [ ] Qwen3-4B-Instruct atau Qwen3-VL lokal dengan keluaran terkunci JSON schema untuk dokumen yang aturannya tidak cukup

## Fase 6: Verifikasi bukti dan tinjauan

- [ ] Validasi Pydantic, aturan bisnis yang bisa dikonfigurasi, rekonsiliasi jumlah dengan `Decimal`
- [ ] Pembaca kedua untuk nilai kritis
- [ ] Status dokumen APPROVED / PARTIAL_SUCCESS; API `reviews`

## Fase 7: Pekerjaan, penyimpanan, pengerasan API

- [ ] Mesin status eksplisit, backoff, ambil-ulang pekerjaan macet, cancel, dead-letter (ADR 0002)
- [ ] Unggah massal, ID batch, kunci idempotensi, TIFF/BMP, PDF berpassword
- [ ] `/health/live`, `/health/ready`, `/metrics`

## Fase 8: Aplikasi web

- [ ] Ringkasan, unggah massal, antrean, ekspor, tabel yang bisa diedit, skema, model, benchmark, audit

## Fase 9: Benchmark dan optimasi

- [x] Benchmark baca per jumlah sampel, CPU dan GPU, 60 dokumen berkunci jawaban - 27 Nov 2026
- [ ] Matriks EXP-01 sampai EXP-10 pada sampel yang sama, CER/WER, TEDS
- [ ] Sekitar 300 dokumen dasar sintetis dengan varian kerusakan terpisah

## Fase 10: Keamanan, penerapan, dokumentasi

- [ ] Uji luring penuh dengan jaringan keluar dimatikan
- [ ] Uji injeksi prompt dari isi dokumen
- [ ] Dokumen desain sistem dan laporan ilmiah LaTeX

## Batasan dan asumsi yang diketahui

- Kartu acuan 4 GB; lihat ADR 0005.
- Pindaian asli (`dataset/raw_google`, `dataset/raw_data_sample_1`) tidak punya kunci jawaban dan berisi data pribadi; hanya hitungan dan waktu yang boleh disimpan.
