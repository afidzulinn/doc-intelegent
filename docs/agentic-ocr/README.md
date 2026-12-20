# Laporan implementasi OCR adaptif

Pembaruan 20 Desember 2026 tersedia di [Alur dokumen umum dan evaluasi pembacaan ulang](alur-dokumen-umum.md). Bagian di bawah mendokumentasikan versi awal yang diuji pada 16 Desember.

16 Desember 2026 · DocIntel Lokal · Indonesia Eximbank

## 1. Ringkasan eksekutif

Fondasi lama tetap menjadi jalur pengolahan utama dan pembanding E0. Worker kini dapat mengevaluasi hasil baca, memeriksa kesesuaian antarnilai, memilih pembacaan ulang NIK yang terbatas, lalu memberi petugas bukti untuk mengambil keputusan. Fitur mulai dalam keadaan **OFF**. Rekomendasi saat ini adalah uji **SHADOW** pada lingkungan terpisah sebelum mengubah keputusan operasional.

Pada 60 PDF digital sintetis, E0 dan E5 sama-sama cocok pada 510 dari 512 nilai acuan. Dua dokumen tetap memerlukan pemeriksaan. Tidak ada pembacaan ulang pada sampel ini. Manfaat pada hasil pindai, tingkat penerimaan keliru di lapangan dan biaya GPU masih perlu diukur. Belum ada dasar untuk menyatakan siap produksi.

- [Desain, diagram, privasi, kontrak API, dan pembelajaran](design.md)
- [Pengujian, metode ablasi, dan hasil aktual](testing-report.md)
- [Pemetaan syarat dan 40 skenario uji](traceability.md)
- [ADR 0007](../architecture-decisions/0007-ocr-adaptif.md)

## 2. Hasil audit fondasi

Titik awal pemeriksaan adalah `e5805da` dengan perubahan lokal pada `prompt.md`. Dokumen instruksi dipertahankan. [Analisis awal](../architecture-gap-analysis.md) mengacu ke revisi lebih lama. Kondisi yang menjadi dasar perubahan ini dirangkum di bawah.

| Bagian | Yang dipertahankan | Kesenjangan dan tindakan |
| --- | --- | --- |
| `app/ingest*.py`, `app/db.py` | Antrean PostgreSQL, penguncian pekerjaan, halaman, versi dan publikasi | Hubungkan keputusan setelah ekstraksi. Periksa pembatalan dan versi sebelum publikasi. |
| `app/ocr*.py`, `app/page_quality.py` | Pemeriksaan teks PDF per halaman, OpenCV, Paddle, ONNX dan pemrosesan CPU bila memori GPU habis | Batasi pembacaan tambahan menurut mesin, model, kamus digit, memori, koordinat dan biaya. |
| `app/canonical/`, `app/certificate_schemas.py` | Bentuk kanonik, bukti dan registri sertifikat | Tambahkan pengamatan bahasa, alias serta kandidat terpisah. Kemunculan label tidak membuktikan dukungan format. |
| `app/extractors.py`, `app/region_reading.py` | Aturan KTP, KK, NPWP, sertifikat, potongan dan wilayah yang diajarkan petugas | Hitung pengulangan NIK yang sudah terjadi. Tandai konflik dan penggantian karakter menyerupai digit. |
| `app/security.py`, `app/routes/review.py` | Izin, RLS, audit, bukti terenkripsi, koreksi terversi | Lindungi kandidat, cek versi aktif dan pertahankan penahanan dokumen setelah keputusan petugas. |
| `app/ml_loop.py` | Penyetelan ambang, label, registri dan persetujuan versi yang ada | Simulasi ambang lama tidak mengukur hasil strategi OCR lain. Pisahkan uji berpasangan dan kalibrasi per tenant serta mesin. |
| `web/`, `scripts/reading_benchmark/` | React, TypeScript, Vite dan acuan pengukuran lama | Tambah panel pemeriksaan, pemantauan serta eksperimen tanpa mengubah generator awal. |

## 3 sampai 10. Arsitektur, riset dan pembelajaran

[OCR-Agent oleh Wen dkk.](https://arxiv.org/html/2602.21053v1) mengilhami penyaringan alat menurut kemampuan dan penggunaan riwayat untuk menghindari langkah berulang. Evaluasi makalah pada OCRBench v2 tidak menjadi acuan akurasi dokumen Indonesia. Implementasi ini memakai aturan yang dapat diuji, keadaan bertipe, batas operasional serta pemeriksaan petugas. Tidak ada perencana VLM umum, pembelajaran bobot antardokumen otomatis, atau pengiriman jejak ke layanan eksternal.

[Desain teknis](design.md) menjelaskan alur LangGraph, kedua mekanisme refleksi, normalisasi Indonesia dan Inggris, umpan balik, serta syarat persetujuan model. Kalibrasi baru dapat diuji secara luring. Pemilihan strategi terlatih dan prediksi manfaat percobaan ulang masih menunggu bukti berlabel yang cukup.

## 11 sampai 17. Perubahan yang diserahkan

| Cakupan | Lokasi dan isi |
| --- | --- |
| Modul baru | `app/agentic/` berisi kontrak, observasi, bahasa, normalisasi, alat, kebijakan, graf, penyimpanan dan laporan. `app/learning/` berisi umpan balik dan kalibrasi. |
| Integrasi | `app/api.py`, `app/config.py`, `app/ingest_worker.py`, `app/extractors.py`, `app/ocr_runtime.py`, `app/region_reading.py`, `app/security.py`, `app/vlm_adapter.py`, `app/routes/review.py`. |
| Basis data | `migrations/versions/0011_agent_runs.py` setelah `0010_automl_model_registry`. Tabel `agent_runs`, indeks, kunci gabungan, RLS dan satu hasil per versi. Hanya diterapkan di basis data sementara untuk tes. |
| Dependensi | `pyproject.toml` mengunci NumPy 1.26.4, OpenCV 4.10.0.84, PaddlePaddle 3.3.1, PaddleOCR 3.7.0, PaddleX 3.7.2 dan ekstra Torch 2.5.1. LangGraph 1.3.3 untuk Python mulai 3.11 dan 1.0.10 untuk 3.10. Eksekusi diuji dengan Python 3.12.14. Python 3.10 baru diperiksa resolusi paketnya. |
| Konfigurasi | `.env.example` dan validasi `Settings`. Sakelar utama, mode, anggaran, bobot biaya, pembaca visual dan kebijakan terlatih. Konfigurasi layanan pengguna tidak diganti. |
| API | `app/routes/agentic.py` menyediakan tujuh operasi. Ringkasan langkah dan metrik berada bersama riwayat versi aktif. Lihat [kontrak](design.md#kontrak-http). |
| Antarmuka | `web/src/api/agentic.ts`, `components/AgentProcessing.tsx` dan `styles/agentic.css` ditambahkan di bawah `web/src/`. Integrasi pada detail dokumen, antrean tinjauan dan AutoML. Teks utama, navigasi dan status memakai bahasa Indonesia. Sebagian teks lama masih berbahasa Inggris. |
| Uji dan riset | `scripts/benchmark_agentic.py`, `scripts/reading_benchmark/agent_metrics.py`, `tests/agentic/`, `tests/bilingual/`, `tests/learning/` dan kontrak `tests/test_swagger_portal.py`. Sumber portal Swagger dan berkas paket yang hilang dipulihkan dari riwayat lokal di `swagger_portal/`. |

## 18 sampai 21. Bukti dan batasan

[Laporan uji](testing-report.md) memisahkan hasil aktual, dependensi yang tidak tersedia dan simulasi. Tes memeriksa akses lintas tenant, penyamaran metadata, pembatalan, pengulangan pekerjaan, bukti terenkripsi, dan efek koreksi. Pengujian ini belum mencakup audit keamanan independen, uji beban, kegagalan proses di semua titik transaksi, verifikasi browser menyeluruh atau validasi terhadap populasi dokumen bank.

## 22. Profil perangkat

- CPU menjadi profil yang diuji. PDF dengan teks yang cukup diproses tanpa bobot OCR. Hasil pindai memerlukan berkas lokal sesuai mesin di `models/`. Pilih satu varian ONNX Runtime. Pastikan penggunaan memori diukur pada beban nyata.
- RTX 3050 4 GB merupakan target uji berikut. Siapkan lingkungan GPU tersendiri dengan `onnxruntime-gpu`, CUDA dan cuDNN yang kompatibel. Jangan memuat pembaca visual bersamaan tanpa pengukuran memori. Belum ada pengukuran kartu tersebut pada perubahan ini.
- Untuk server, ukur konsumsi memori per worker dan per halaman, waktu antre serta p95 sebelum menambah proses. Satu slot pemulihan berlaku per proses. Pengaturan beberapa proses masih memerlukan kendali memori tingkat mesin.

## 23. Mengaktifkan di lingkungan uji

Gunakan lingkungan Python berisi paket yang dipatok, model lokal yang disetujui, kunci penyimpanan yang benar dan PostgreSQL uji. Terapkan migrasi sampai `0011_agent_runs` melalui prosedur Alembic aplikasi pada basis data uji. Pasang paket dari sumber internal yang telah diverifikasi. Perintah berikut hanya mengatur sesi PowerShell untuk proses API dan worker berikutnya.

```powershell
$env:OFFLINE_MODE = "true"
$env:OCR_DEVICE = "cpu"
$env:AGENTIC_OCR_ENABLED = "true"
$env:AGENTIC_OCR_MODE = "shadow"
$env:AGENT_LOCAL_VLM_ENABLED = "false"
$env:AGENT_LEARNED_POLICY_ENABLED = "false"
$env:LANGSMITH_TRACING = "false"
$env:LANGCHAIN_TRACING_V2 = "false"
```

Pastikan API dan worker menerima konfigurasi yang sama. Verifikasi mode dengan `GET /api/v1/agent-capabilities` memakai hak baca. Uji unggahan sintetis baru, lalu lihat riwayat di detail dokumen. Ubah mode menjadi `assisted` untuk memeriksa bukti. Gunakan `active` hanya setelah pengukuran dan persetujuan proses bisnis.

## 24. Menonaktifkan dan memulihkan perilaku awal

```powershell
$env:AGENTIC_OCR_ENABLED = "false"
$env:AGENTIC_OCR_MODE = "off"
$env:AGENT_LOCAL_VLM_ENABLED = "false"
$env:AGENT_LEARNED_POLICY_ENABLED = "false"
```

Hentikan pengambilan pekerjaan baru saat jendela perubahan, biarkan transaksi berjalan selesai, lalu muat konfigurasi pada proses berikut. Pastikan mode `off` dan tidak ada rekaman baru pada unggahan uji. Pertahankan migrasi maju, kunci lama, bukti dan riwayat audit. Rollback ini berlaku untuk pekerjaan berikutnya. Periksa versi lama yang sudah ditahan melalui jalur tinjauan. Jangan mengubah statusnya secara massal.

## 25. Prioritas berikutnya

1. Sediakan bobot resmi dan manifest sintetis yang diizinkan, ulangi enam tes tertahan, lalu ukur pemulihan pada pindai dengan kesalahan NIK, KK, NPWP, rotasi dan kontras rendah.
2. Jalankan uji pembanding per kelompok dokumen asal dan bahasa. Tetapkan ambang risiko penerimaan keliru bersama pemilik proses, ukur waktu petugas dan waktu antre.
3. Selesaikan validasi antarmuka dengan peran berbeda, retensi, rotasi kunci, pembatasan memori lintas proses dan evaluasi risiko sebelum memperluas penggunaan.
4. Setelah ada audit acak independen, bandingkan kalibrasi, manfaat pengulangan, dan risiko per kelompok. Promosi kebijakan memerlukan penilaian manusia serta prosedur pengembalian versi.
