# Arsitektur

Dokumen ini untuk engineer yang akan membaca atau mengubah kode. Untuk menjalankan dan mencoba sistem, mulai dari [README](../README.md). Sasaran dan kesenjangannya ada di [analisis kesenjangan](architecture-gap-analysis.md), alasan pilihan stack di [keputusan arsitektur](architecture-decisions/).

Ringkasnya: berkas yang diunggah dibaca per halaman, teksnya diambil langsung atau lewat OCR, jenis dokumennya dikenali, nilai pentingnya diambil beserta letaknya, lalu semuanya disimpan di PostgreSQL bersama aturan akses. Nilai yang meragukan ditahan sampai dicek petugas. Tidak ada chatbot, RAG, atau pencarian vektor ([ADR 0001](architecture-decisions/0001-ruang-lingkup-idp.md)).

## Bagian sistem

| Bidang | Komponen | Perangkat |
| --- | --- | --- |
| 1. Ingest dan pembacaan | PyMuPDF untuk PDF digital, PP-OCRv5/v6 untuk pindaian dan foto, pra-proses OpenCV, checkpoint per halaman | OCR di CPU atau GPU (ONNX Runtime CUDA) |
| 2. Klasifikasi dan ekstraksi | Aturan jenis dokumen per halaman, ekstraktor KTP, grid KK, 14 skema sertifikat, pelajaran dari kotak yang digambar petugas | CPU |
| 3. Penyimpanan dan akses | PostgreSQL 16, `FORCE ROW LEVEL SECURITY`, role `NOBYPASSRLS`, berkas terenkripsi Fernet | CPU / disk |
| 4. Pengecekan dan mutu | Antrean pengecekan petugas, riwayat koreksi, ketepatan per jenis dokumen dari koreksi | CPU |
| 5. Pembaca halaman sulit (uji) | PaddleOCR-VL-1.5 di `llama-server`, belum di alur ingest | GPU |

Kartu RTX 3050 4 GB tidak lagi dicadangkan untuk model penjawab. OCR boleh memakainya; model penglihatan dimuat satu per satu ([ADR 0005](architecture-decisions/0005-inferensi-cpu-gpu.md)).

## Peta kode

| Alur | Titik masuk dan tanggung jawab |
| --- | --- |
| HTTP | [app/api.py](../app/api.py) merakit aplikasi dan mendaftarkan [router](../app/routes). Router menangani autentikasi, dokumen, pengecekan, alur, pelajaran, katalog skema, mutu, dan pengaturan sistem. |
| Swagger | [app/api_reference.py](../app/api_reference.py) mendefinisikan metadata OpenAPI dan contoh respons. [Router Swagger](../app/routes/swagger.py) memeriksa izin dan menyajikan viewer serta editor lokal. |
| Ingest | [app/ingest.py](../app/ingest.py) menyimpan upload dan membuat job. [app/ingest_worker.py](../app/ingest_worker.py) mengambil job dengan `SKIP LOCKED` serta melanjutkan dari checkpoint halaman. [app/ingest_pipeline.py](../app/ingest_pipeline.py) mengklasifikasi tiap halaman, mengekstrak field, dan memublikasikan versi dalam satu transaksi. |
| Membaca gambar (OCR) | [app/ocr_engines.py](../app/ocr_engines.py) mendaftar mesin (PP-OCRv5 mobile, PP-OCRv6 small dan medium). [app/ocr_runtime.py](../app/ocr_runtime.py) memuat mesin aktif pada backend tercepat (ONNX Runtime, atau Paddle bila `inference.onnx` tidak ada) dan pada perangkat pilihan (`OCR_DEVICE`). [app/ocr_gpu.py](../app/ocr_gpu.py) menyiapkan CUDA dan memastikan model benar-benar berjalan di kartu. [app/ocr.py](../app/ocr.py) meluruskan gambar dan menjalankan pembacaan. |
| Klasifikasi dan ekstraksi | [app/extractors.py](../app/extractors.py) berisi aturan jenis dokumen, ekstraktor KTP dan KK. [app/certificate_schemas.py](../app/certificate_schemas.py) dan [app/certificate_fields.py](../app/certificate_fields.py) berisi skema dan pembaca sertifikat. |
| Belajar dari petugas | [app/region_reading.py](../app/region_reading.py) membaca isi sebuah kotak di halaman (fungsi murni). [app/field_regions.py](../app/field_regions.py) menyimpan pelajaran dan menerapkannya saat ingest. [app/region_teaching.py](../app/region_teaching.py) mengubah kotak yang digambar atau koreksi ketikan menjadi pelajaran. [app/page_views.py](../app/page_views.py) membangun ulang halaman seperti yang dibaca mesin. Rutenya di [app/routes/regions.py](../app/routes/regions.py). |
| Mutu | [app/field_quality.py](../app/field_quality.py) menghitung ketepatan dari koreksi petugas; rutenya [app/routes/quality.py](../app/routes/quality.py). |
| Benchmark | [scripts/benchmark_reading.py](../scripts/benchmark_reading.py) dan paket [scripts/reading_benchmark/](../scripts/reading_benchmark) mengukur waktu dan ketepatan per jumlah sampel per model. [scripts/measure_resources.py](../scripts/measure_resources.py) mengukur CPU, RAM, dan memori kartu. [scripts/benchmark.py](../scripts/benchmark.py) membandingkan OCR dan KK pada data sintetis dan menyediakan basis data uji sementara. |

## Alur ingest

```mermaid
flowchart TD
    Upload["Upload PDF, gambar, DOCX, XLSX"] --> Queue["Simpan terenkripsi dan antrekan job"]
    Queue --> Page{"Teks digital layak?"}
    Page -->|Ya| Digital["Ambil teks dan koordinat"]
    Page -->|Pindaian, foto, atau teks buruk| OCR["Pra-proses dan PP-OCR (CPU atau GPU)"]
    Digital --> Checkpoint["Checkpoint teks dan posisi per halaman, terenkripsi"]
    OCR --> Checkpoint
    Checkpoint --> Classify["Kenali jenis tiap halaman"]
    Classify --> Extract["Ambil nilai sesuai skema, lalu pelajaran dari petugas"]
    Extract --> Check{"Ada nilai meragukan atau wajib yang kosong?"}
    Check -->|Ya| Review["needs_review: petugas mengecek dengan potongan gambar sumber"]
    Check -->|Tidak| Ready["ready"]
    Review --> DB[(PostgreSQL dengan RLS)]
    Ready --> DB
```

Satu versi dokumen dipublikasikan dalam satu transaksi: nilai versi lama dinonaktifkan, nilai versi baru diaktifkan, status dokumen diperbarui. Mengulang job yang sama tidak menghasilkan nilai ganda.

## Skema sertifikat

Sertifikat dibaca dalam dua lapis.

1. **Empat field umum** (jenis, nomor, penerbit, tanggal terbit) dibaca untuk semua sertifikat oleh `extract_certificate_fields` di [app/extractors.py](../app/extractors.py).
2. **Field khusus jenis** dibaca setelah jenisnya dikenali. Definisinya ada di [app/certificate_schemas.py](../app/certificate_schemas.py) dan pembacanya di [app/certificate_fields.py](../app/certificate_fields.py).

Setiap skema berisi daftar field. Tiap field punya nama, bentuk nilai (teks, tanggal, nomor, nilai uang, luas), susunan kata label dalam bahasa Indonesia dan Inggris, tanda wajib, dan tanda sensitif. Jenis dikenali dari kata penanda berbobot pada teks halaman. Pemenang harus unggul minimal satu poin dari jenis kedua; kalau tidak, halaman dibiarkan tanpa jenis. Halaman dengan lebih dari 450 kata dianggap narasi, bukan sertifikat.

Status `ditemukan` hanya diberikan bila nilai dibaca dari baris berlabel, bentuknya sah, dan keyakinan OCR cukup. Sisanya `perlu_verifikasi`:

- field wajib yang tidak terbaca,
- nilai yang bentuknya tidak sah, misalnya nilai uang tanpa mata uang,
- pasangan tanggal yang urutannya terbalik,
- nomor atau nilai uang wajib pada pindaian yang dua kali bacanya berbeda (`_confirm_by_second_read`).

Jenis yang dikenali disimpan sebagai field `tipe_sertifikat`, jadi tidak ada perubahan skema basis data. Field baru memakai tabel `extracted_fields` yang sama, sehingga hak akses, review, dan bukti gambar langsung berlaku.

Untuk menambah jenis atau susunan kata label, cukup ubah `SCHEMAS`. Contoh buatan untuk tiap jenis ada di [app/certificate_samples.py](../app/certificate_samples.py) dan dipakai oleh tes serta `scripts.evaluate_certificate_schemas`.

## Akurasi pada dokumen klien

Dokumen nyata tidak punya kunci jawaban, jadi pemeriksaan reviewer dipakai sebagai label. Saat reviewer menyimpan field, `review_history` mencatat status dan keyakinan sebelum review serta apakah nilainya berubah (migrasi `0006`). Perbandingan nilai dilakukan sebelum NIK disamarkan, supaya koreksi satu digit di tengah tetap terhitung.

[app/field_quality.py](../app/field_quality.py) menghitung dari pemeriksaan pertama tiap field: berapa nilai otomatis yang diperiksa, berapa yang ternyata salah, dan berapa tanda review yang memang salah. Fungsi `summarize` murni sehingga mudah diuji; `load_outcomes` membaca lewat sesi berizin sehingga RLS tetap berlaku. Rutenya [app/routes/quality.py](../app/routes/quality.py), panelnya [web/src/components/QualityPanel.tsx](../web/src/components/QualityPanel.tsx).

## Belajar dari petugas

Sistem tidak melatih ulang model dari koreksi. Yang disimpan adalah **pelajaran**: satu baris di tabel `field_regions` (migrasi `0008`) per ruang kerja, jenis dokumen, dan field, berisi kotak (pecahan lebar dan tinggi halaman) serta label yang ada di sebelah kotak itu saat diajarkan.

Dua jalan masuk:

1. **Kotak yang digambar.** Petugas menarik kotak di gambar halaman. Isi kotak dibaca dari kata-kata yang sudah tersimpan saat ingest; bila kotak itu kosong pada halaman pindaian, potongan gambarnya dibaca ulang. Setelah petugas mengecek nilainya, nilai disimpan ke dokumen itu dan letaknya menjadi pelajaran.
2. **Koreksi ketikan.** Setelah petugas menyimpan koreksi, tugas latar mencari nilai itu di halaman. Bila ditemukan di tepat satu tempat, tempat itu menjadi pelajaran. Bila tidak ditemukan atau ada di beberapa tempat, tidak ada yang dipelajari.

Saat berkas baru dari jenis yang sama masuk, pelajaran diterapkan setelah pembacaan biasa. Aturannya tidak pernah melonggarkan pemeriksaan yang sudah ada:

| Keadaan | Hasil |
| --- | --- |
| Pembacaan biasa dan pelajaran menghasilkan nilai yang sama | Nilai lama dan statusnya dipertahankan |
| Field kosong, label di sebelah kotak sama, format sah, kata sudah ada di halaman | Diisi, status `ditemukan` |
| Label di sebelah kotak berbeda (tata letak lain), format tidak sah, atau potongan gambar dibaca ulang | Diisi, status `perlu_verifikasi` |
| Pembacaan biasa sudah yakin dan tata letaknya berbeda | Pelajaran diabaikan |

Nilai dari pelajaran membawa `schema_version = taught-region-v1`, sehingga ketepatannya bisa dipisahkan di panel **Seberapa tepat?**. Setiap pelajaran bisa dilihat dan dihapus di **Yang sudah diajarkan**. Melatih ulang model OCR dari koreksi sengaja tidak dilakukan otomatis: itu butuh ratusan contoh per jenis, uji pembanding sebelum dipakai, dan cara membatalkan, sedangkan aturan letak bisa diperiksa orang satu per satu.

## Dokumen yang tidak dikenali

Pengguna boleh mengunggah dokumen apa saja. Berkas yang tidak cocok dengan KTP, KK, atau sertifikat tetap disimpan sebagai `dokumen_umum` selama memuat minimal 8 kata yang terbaca (`GENERIC_DOCUMENT_MIN_WORDS` di [app/ingest_pipeline.py](../app/ingest_pipeline.py)). Sensitivitasnya `confidential` kecuali ada penanda publik, dan naik ke `sensitive_pii` bila memuat NIK, NPWP, atau nomor rekening. Berkas yang hampir kosong atau tidak terbaca tetap `unrecognized` dan berstatus `needs_review`.

Untuk dokumen umum, nilai saat ini hanya diambil dari pelajaran petugas. Ekstraksi generik (pasangan label-nilai, identitas, tanggal, jumlah uang, tabel) dengan bukti per nilai adalah fase 2 [rencana implementasi](implementation-plan.md).

## Versi dokumen dan volume besar

Ketika volume dokumen bertumbuh ribuan berkas per hari dan kebijakan terus diperbarui:
- **Pembaruan versi atomik (`is_active`)**: Mengunggah revisi baru melalui `POST /api/v1/documents/{id}/versions` memproses pembacaan dan ekstraksi di latar belakang tanpa mengganggu versi lama. Saat transaksi publikasi selesai, nilai versi lama ditandai `is_active = false` dan versi baru menjadi aktif seketika.
- **Pemisahan jalur beban**: worker ingest mengambil job dari tabel `ingest_jobs` dengan `FOR UPDATE SKIP LOCKED`, sehingga beberapa worker bisa berjalan bersamaan tanpa layanan antrean tambahan ([ADR 0002](architecture-decisions/0002-antrean-postgresql.md)). OCR memakai GPU bila tersedia.

## Rujukan penelitian dan penerapannya

| Referensi | Adaptasi dan implementasi | Eksperimen, metrik, dan status |
| --- | --- | --- |
| Rawat dan Kumar, SSRN 7355983, abstrak | Ingest per halaman dengan checkpoint, ID halaman, dan inferensi lokal. [SSRN](https://doi.org/10.2139/ssrn.7355983) | Diterapkan di [ingest](../app/ingest.py). Python menolak koneksi keluar selama pengujian. |
| PaddleOCR 3.0, arXiv 2507.05595 v1 dan dokumentasi v3.6.0 | Detektor mobile, pengenal Latin yang mendukung Indonesia, dan klasifikasi orientasi baris. OpenCV melakukan deskew dan koreksi pencahayaan. OCR ulang pada crop NIK atau nomor sertifikat memakai skor kandidat yang benar-benar dipilih. Berjalan di CPU atau GPU lewat ONNX Runtime. [Laporan](https://arxiv.org/abs/2507.05595) · [Bahasa](https://www.paddleocr.ai/v3.6.0/en/version3.x/algorithm/PP-OCRv5/PP-OCRv5_multi_languages.html) | Diterapkan di [OCR](../app/ocr.py) dan [ekstraktor](../app/extractors.py). Uji **OCR** mengukur exact match, akurasi field yang diterima otomatis, dan porsi dokumen menuju review per kondisi. |
| Docling, arXiv 2408.09869 v5 | Pelihara relasi sel nama–NIK dalam satu baris. Parser grid lokal memakai kolom dan anchor NIK. Pembanding Docling memakai TableFormer di CPU, artefak pra-unduh, dan `enable_remote_services=False`. [Laporan](https://arxiv.org/abs/2408.09869v5) · [Opsi pipeline](https://docling-project.github.io/docling/reference/pipeline_options/) | Grid diterapkan di [ekstraktor](../app/extractors.py). Uji **KK** menghitung asosiasi salah, nama terpotong, baris hilang, dan p95 pada KK satu halaman serta KK dengan tabel berlanjut. |
| PostgreSQL RLS 18 dan 16 | Tenant dan izin menentukan dokumen yang terlihat. NIK ditampilkan tersamar per izin. File asli KTP/KK dan potongan sensitif memerlukan izin membuka NIK lengkap. Pencabutan izin tersimpan di PostgreSQL dan diperiksa pada setiap permintaan. [RLS 18](https://www.postgresql.org/docs/18/ddl-rowsecurity.html) · [RLS 16](https://www.postgresql.org/docs/16/ddl-rowsecurity.html) | Diterapkan di [migrasi](../migrations/versions) dan [API](../app/api.py). Uji **Akses** gagal jika daftar dokumen, detail, bukti, preview, atau unduhan mengembalikan data yang tidak diizinkan. |
| UU No. 27 Tahun 2022 tentang Pelindungan Data Pribadi | Tujuan pemrosesan, pembatasan field, kontrol akses, dan retensi dicatat di bawah. [JDIH BPK](https://peraturan.bpk.go.id/Details/229798/uu-no-27-tahun-2022) | Diterapkan sebagai acuan tata kelola. Enkripsi, masking, audit, dan penghapusan aktif diuji. Jadwal retensi dan dasar pemrosesan menunggu keputusan pengendali data. |

Model dan lisensi yang dipakai atau dikandidatkan untuk fase berikutnya (PaddleOCR-VL-1.6, PP-StructureV3, Docling, Qwen3-VL) dicatat di [rujukan riset dan model](research-references.md).
