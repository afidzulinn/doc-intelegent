# Analisis kesenjangan arsitektur

Dokumen ini mencatat kondisi awal November 2026. Untuk penilaian ulang worker, OCR, tinjauan, pembelajaran dan pemrosesan dwibahasa pada 16 Desember 2026, lihat [audit OCR adaptif](agentic-ocr/README.md#2-hasil-audit-fondasi) dan [ADR 0007](architecture-decisions/0007-ocr-adaptif.md).

Tanggal: 27 November 2026. Acuan: prompt induk "Universal On-Premise Intelligent Document Processing Platform" (selanjutnya "prompt induk"). Titik awal: repo pada commit `c19d983` ditambah perubahan yang belum di-commit.

## Ringkasan

Repo ini lahir sebagai demo "RAG lokal + ekstraksi dokumen". Sekitar sepertiga kodenya melayani tanya jawab (chatbot, RAG, embedding, pgvector, penilaian jawaban, ukuran kapasitas chat). Prompt induk melarang semua itu. Bagian ekstraksinya justru kuat dan dipertahankan:

- unggah aman dengan enkripsi berkas, deteksi duplikat (SHA-256), dan RLS per tenant di PostgreSQL;
- pembacaan per halaman: lapisan teks digital lebih dulu, OCR bila perlu, dengan cache OCR terenkripsi per halaman (checkpoint);
- pra-proses: perspektif, deskew, CLAHE, penajaman, putar 90/270 derajat;
- mesin OCR yang bisa ditukar (PP-OCRv5, PP-OCRv6 small/medium; ONNX Runtime CPU atau GPU);
- klasifikasi berbasis aturan, ekstraktor KTP, KK, dan registri 14 skema sertifikat;
- status nilai eksplisit dan antrean tinjauan petugas, riwayat tinjauan, metrik ketepatan dari koreksi petugas;
- belajar dari petugas (kotak yang digambar, koreksi) tanpa melatih ulang model;
- benchmark baca per jumlah sampel, CPU dan GPU, dengan kunci jawaban.

Yang belum ada: representasi dokumen kanonik, ekstraksi generik untuk dokumen tak dikenal (pasangan label-nilai, tabel), ekspor JSON/CSV/XLSX, API pekerjaan (retry, cancel), pemulihan pekerjaan yang macet, mesin rute per halaman yang tercatat alasannya, penilaian kualitas halaman yang disimpan, pemisahan dokumen dalam satu PDF berdasarkan batas, registri model dengan checksum, dan sebagian besar modul web yang diminta.

## Status per bagian prompt induk

Keterangan: **Ada** = berfungsi dan diuji; **Sebagian** = ada tetapi belum memenuhi; **Belum** = tidak ada; **Hapus** = ada tetapi bertentangan dengan ruang lingkup.

| Bagian prompt induk | Status | Kondisi sekarang | Tindakan dan fase |
| --- | --- | --- | --- |
| 4. Larangan chatbot, RAG, embedding, vektor | **Hapus** | `app/rag.py`, `retrieval.py`, `embeddings.py`, `chunking.py`, `evidence.py`, `inference.py`, `langchain_llm.py`, `llama_manager.py`, `model_switch.py`, `query_stream.py`, `evaluation.py`, `training_export.py`, `sizing.py`; tabel `document_chunks`, `rag_feedback*`, `eval_runs`; pgvector; halaman Tanya Jawab, Evaluasi, Sizing | Fase 1: hapus, migrasi `0009` menghapus tabel, cadangan di `storage/` |
| 8.1 Ingest aman | **Sebagian** | PDF, PNG, JPG, DOCX, XLSX; cek tanda tangan berkas; batas ukuran; SHA-256; duplikat; enkripsi Fernet | Fase 7: TIFF multi-halaman, BMP, CSV, deteksi PDF berpassword, batas halaman, kunci idempotensi, ID batch, unggah massal |
| 8.2 Render dan inspeksi per halaman | **Sebagian** | Per halaman: teks digital vs pindaian, DPI 200, pratinjau | Fase 4: halaman kosong, halaman campuran, metrik disimpan |
| 8.3 Penilaian kualitas | **Sebagian** | Laplacian, resolusi rendah, sudut miring dihitung, sebagian disimpan | Fase 4: tabel `page_quality_metrics`, ambang dari data benchmark |
| 8.4 Pra-proses adaptif | **Sebagian** | Diterapkan pada setiap pindaian, parameter sebagian disimpan; gambar asli tetap utuh di penyimpanan | Fase 4: pilih langkah berdasarkan kualitas; simpan transformasi dan matriks koordinat; PP-LCNet doc_ori untuk 180 derajat; UVDoc hanya bila melengkung |
| 8.5 Rute model adaptif | **Sebagian** | Aturan tetap: teks digital atau OCR | Fase 4: mesin rute dengan alasan tercatat; PaddleOCR-VL untuk halaman tabel/kompleks |
| 8.6 Representasi kanonik | **Belum** | Kata dan kotak per halaman tersimpan terenkripsi; tidak ada skema berversi | Fase 2: `app/canonical/` (Pydantic, versi `canon-1`) |
| 8.7 Klasifikasi dan pemisahan | **Sebagian** | Aturan untuk KTP, KK, sertifikat, umum, tak dikenal; jenis per halaman; bundel diberi jenis dominan | Fase 5: segmen dokumen berdasarkan batas, taksonomi dari konfigurasi, "Unknown" eksplisit |
| 8.8 Ekstraksi mode A (dikenal) | **Ada** | KTP, KK, 14 skema sertifikat | Fase 5: pindahkan ke registri skema umum |
| 8.8 Ekstraksi mode B (tak dikenal) | **Belum** | Dokumen umum hanya dipecah untuk RAG | Fase 2: pasangan label-nilai, identitas, tanggal, jumlah uang, tabel; status sementara |
| 8.9 Dokumen panjang | **Sebagian** | Per halaman, urutan terjaga | Fase 5: tabel lintas halaman |
| 8.10 Bukti untuk tiap nilai | **Ada** | Halaman, kotak, metode, versi skema, mesin OCR | Fase 2: nilai mentah vs ternormalisasi, tipe data, status tambahan |
| 9. Validasi | **Sebagian** | Format NIK, kecocokan NIK-tanggal lahir, validasi KK per baris | Fase 6: validasi Pydantic, aturan bisnis yang bisa dikonfigurasi, `Decimal` |
| 9. Gerbang publikasi | **Sebagian** | `ready` vs `needs_review` | Fase 6: status APPROVED / PARTIAL_SUCCESS |
| 10. Keandalan | **Sebagian** | Antrean PostgreSQL `SKIP LOCKED`, retry terbatas, checkpoint per halaman, batas waktu per halaman, pengaman memori | Fase 7: backoff, ambil-ulang pekerjaan macet, cancel, status dead-letter, mesin status eksplisit |
| 11. Bronze, Silver, Gold | **Sebagian** | Berkas asli (Bronze), OCR dan nilai (Silver), nilai terverifikasi (Gold) tersebar di tabel yang ada | Fase 2 dan 7: penamaan eksplisit; tabel `extracted_tables`, `parsing_results` |
| 12. Stack | **Sebagian** | FastAPI, Pydantic, SQLAlchemy, Alembic, React + Vite, PostgreSQL | Lihat ADR 0002, 0003, 0004: tetap PostgreSQL sebagai antrean, tetap Vite, penyimpanan terenkripsi lokal |
| 13. CPU dan GPU | **Sebagian** | OCR di CPU atau GPU (ONNX Runtime CUDA); VLM di llama.cpp | Fase 4: profil perangkat keras dari `nvidia-smi`; satu VLM di kartu 4 GB |
| 14. API | **Sebagian** | Unggah, daftar, detail, tinjauan, hapus | Fase 2: ekspor; Fase 7: jobs, reprocess, batch; Fase 6: reviews; `/health/live`, `/health/ready` |
| 15. Web | **Sebagian** | Meja dokumen dengan gambar di kiri dan nilai di kanan, sorot bukti, ajari kotak, Alur Dokumen | Fase 8: unggah massal, antrean, ekspor, tabel yang bisa diedit, skema, model, benchmark, audit |
| 16. Benchmark | **Sebagian** | Benchmark baca per jumlah sampel (CPU/GPU), skema sertifikat, paket berantakan, pindaian asli tanpa kunci | Fase 9: matriks EXP-01..EXP-10, CER/WER, TEDS, ~300 dokumen dasar |
| 17. Perencanaan kapasitas | **Hapus/Belum** | Laporan sizing berbasis chat | Fase 9: kapasitas halaman per jam dari angka terukur |
| 18. Keamanan | **Sebagian** | Penjaga jaringan luring, enkripsi berkas, RLS, JWT, masking PII, log tanpa isi dokumen | Fase 10: uji luring penuh, uji injeksi prompt dari isi dokumen |
| 19. Pengujian | **Sebagian** | 168 tes | Setiap fase |
| 21. Dokumentasi dan laporan ilmiah | **Sebagian** | Laporan LaTeX uji Eximbank (bagian chat harus dihapus) | Fase 10 |

## Keputusan yang menyimpang dari prompt induk

Prompt induk meminta menghindari layanan yang tidak perlu dan menyesuaikan dengan repo yang ada. Tiga pilihan stack berbeda dari daftar "preferred" dan dicatat sebagai ADR:

- [ADR 0002](architecture-decisions/0002-antrean-postgresql.md): antrean pekerjaan tetap di PostgreSQL (`FOR UPDATE SKIP LOCKED`), bukan RabbitMQ + Celery.
- [ADR 0003](architecture-decisions/0003-tetap-react-vite.md): web tetap React + Vite yang dilayani FastAPI, bukan Next.js.
- [ADR 0004](architecture-decisions/0004-penyimpanan-objek.md): penyimpanan berkas terenkripsi lokal di balik antarmuka, adaptor S3/MinIO ditambahkan bila dibutuhkan.

## Risiko yang sudah diketahui

- Kartu acuan hanya 4 GB. PaddleOCR-VL (1,9 GB) dan Qwen3-VL-4B (Q4_K_M 2,5 GB ditambah mmproj) tidak bisa dimuat bersamaan; model dimuat bergantian.
- PaddleOCR-VL-1.5 sebagai pembaca halaman penuh berulang-ulang pada halaman padat (3 dari 8 halaman pindaian asli, 9 dari 60 dokumen buatan). Model ini dipakai untuk halaman tabel dan potongan, dengan batas token dan deteksi pengulangan.
- PP-OCRv6 small lebih cepat tetapi membuat 3 nilai salah yang lolos tanpa dicek pada 60 dokumen berkunci jawaban, sedangkan PP-OCRv5 tidak ada. PP-OCRv5 tetap mesin bawaan.
- Belum ada kunci jawaban untuk pindaian asli. Akurasi pada data asli baru bisa diukur dari koreksi petugas (`field_quality`) atau dari `kunci-jawaban.csv`.
