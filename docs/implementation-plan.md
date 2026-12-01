# Rencana implementasi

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
- [ ] Sisa dokumen yang masih menyebut tanya jawab: `hasil-pengukuran.md` (bagian lama), `panduan-demo-eximbank.md`, `audit-arsitektur-dan-peta-jalan-produksi.md`, `desain-skala-dinamis-dan-pii.md`, dua skrip diagram, laporan LaTeX
- [ ] Hapus berkas model yang tidak dipakai lagi dari disk (`models/multilingual-e5-small`, `models/llm/*.gguf`) setelah dikonfirmasi pemilik

## Fase 2: Irisan vertikal ujung ke ujung

- [ ] Representasi kanonik `canon-1` (Pydantic) dan penyimpanannya per versi dokumen
- [ ] Ekstraksi generik untuk dokumen tak dikenal: pasangan label-nilai, identitas (NIK, NPWP, nomor), tanggal, jumlah uang (Decimal), dengan bukti
- [ ] Tabel dari pindaian: deteksi struktur baris/kolom dari kotak OCR; tabel `extracted_tables`
- [ ] Ekspor JSON, CSV, XLSX per dokumen dan per kumpulan (`POST /documents/{id}/export`, unduh dari web)
- [ ] `GET /documents/{id}/extraction`, `/classification`, `/validation`, `/pages`

## Fase 3: Adaptor baca tambahan

- [x] PP-OCRv5 dan PP-OCRv6 small/medium, ONNX Runtime CPU - 26 Nov 2026
- [x] OCR di GPU lewat ONNX Runtime CUDA (`OCR_DEVICE=gpu`) - 27 Nov 2026
- [ ] Adaptor PaddleOCR-VL (1.5, lalu 1.6) lewat `llama-server`, termasuk mode `Table Recognition:`
- [ ] Adaptor Docling untuk PDF digital dan Office
- [ ] Registri model di kode dengan checksum berkas, lisensi, perangkat, presisi: [model-registry.md](model-registry.md)

## Fase 4: Pra-proses adaptif dan rute halaman

- [ ] Metrik kualitas per halaman disimpan (`page_quality_metrics`)
- [ ] Pra-proses hanya bila metrik memintanya; transformasi dan matriks koordinat disimpan
- [ ] PP-LCNet doc_ori untuk halaman terbalik 180 derajat; UVDoc hanya untuk halaman melengkung
- [ ] Mesin rute per halaman dengan alasan tercatat dan batas percobaan ulang
- [ ] Profil perangkat keras dari deteksi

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
