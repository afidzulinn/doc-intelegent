# Uji regresi dan benchmark berpasangan

Pengukuran pada 16 Desember 2026 di Windows dengan Python 3.12.14, CPU, `OFFLINE_MODE=true` dan proses PostgreSQL uji sementara. Pengujian hanya menggunakan data sintetis. Tidak ada pembacaan koleksi dokumen pribadi, pengunduhan model, panggilan ke server inferensi pengguna, migrasi basis data operasional, maupun deployment.

## Hasil uji

| Pemeriksaan | Lulus | Gagal | Dilewati | Dikecualikan |
| --- | ---: | ---: | ---: | ---: |
| Fondasi sebelum perubahan | 149 | 7 | 2 | 1 |
| Terfokus pada graf, bahasa, pembelajaran dan portal | 54 | 0 | 0 | 0 |
| Rangkaian penuh setelah perubahan | 202 | 6 | 2 | 1 |

Ke-54 tes terfokus termasuk di dalam rangkaian penuh. Ada 52 kasus baru. Pengujian portal Swagger yang sebelumnya gagal kembali berhasil setelah sumber lokalnya dipulihkan. Build TypeScript dan Vite berhasil untuk 55 modul di `.venv/agent-web`. Aset yang dilayani aplikasi tidak diganti. `uv pip check` memeriksa 127 paket tanpa konflik. Pengujian UI di browser secara menyeluruh belum dilakukan.

**Enam kegagalan yang juga terjadi pada fondasi awal**

| Tes | Prasyarat yang belum tersedia |
| --- | --- |
| `test_ingest_worker_and_retry.py::test_per_page_retry_is_idempotent_and_uses_checkpoint` | Mesin OCR lokal untuk halaman pindai |
| `test_ingest_worker_and_retry.py::test_unknown_upload_is_kept_as_confidential_general_document_and_blank_scan_is_quarantined` | Mesin OCR untuk halaman kosong |
| `test_ocr_and_extractors.py::test_mixed_pdf_uses_digital_layer_for_page1_and_ocr_for_page2` | Bobot untuk halaman kedua |
| `test_taught_regions.py::test_scanned_page_image_lines_up_with_the_stored_words` | Bobot untuk menguji keselarasan hasil pindai |
| `test_web_backend_access.py::test_demo_flag_ocr_summary_and_page_preview_rbac` | Bobot untuk contoh pindai |
| `test_reading_benchmark.py::test_the_pool_is_a_fixed_mix_and_the_warmup_document_is_outside_it` | `dataset/messy/manifest_messy.json` |

Pengujian baseline 61 dan OCRia-nano dilewati oleh tes masing-masing karena artefak belum tersedia. Uji paritas GPU FP16 sengaja dikecualikan. Tidak ada perubahan ekspektasi untuk menghilangkan kegagalan tersebut. Kode keluar rangkaian penuh masih 1.

**Lingkup verifikasi.** Tes integrasi menggunakan FastAPI TestClient, berkas PDF sintetis, penyimpanan terenkripsi, migrasi Alembic, PostgreSQL, RLS dan worker. Pemeriksaan meliputi 401, 403, 404, header tanpa cache, pemisahan tenant, bukti terenkripsi, label pertama, pembatalan sebelum dan selama kerja, penggunaan checkpoint setelah gangguan, publikasi tunggal serta kegagalan saat menyimpan ringkasan pembanding. Tes gambar campuran menggunakan perender PDF dan praproses asli dengan prediksi tiruan untuk simulasi memori GPU habis. Tes pemulihan wilayah memakai potongan asli di memori dan hasil pengenalan tiruan. Hasil tersebut menguji kendali alur. Akurasi mesin pada pindai belum terukur.

## Metode perbandingan

Setiap dokumen menjalani inspeksi halaman dan ekstraksi awal sekali. E0 mengukur bagian ini. E1 sampai E5 menerima salinan hasil awal yang sama dengan urutan tetap dan satu proses. Waktu per dokumen menjumlahkan biaya baca dan ekstraksi bersama dengan waktu tambahan graf. Salinan eksperimen, pembangkitan sampel, pencocokan acuan, antrean, transaksi, transportasi, tampilan, dan waktu tinjauan petugas berada di luar pengukuran.

| Kode | Strategi |
| --- | --- |
| E0 | Jalur awal, termasuk mekanisme baca ulang lama |
| E1 | Pengulangan terbatas dengan alternatif halaman dan kewajiban keselamatan |
| E2 | E1 dengan penyaringan kemampuan sebelum perencanaan |
| E3 | E1 dengan memori langkah |
| E4 | E1 dengan penyaringan kemampuan dan memori langkah |
| E5 | E4 dengan penghentian adaptif dan pembacaan wilayah |
| E6 | Belum tersedia. Memerlukan kalibrasi dan kebijakan terlatih yang disetujui. |
| E7 | Belum tersedia. Memerlukan E6 dan pembaca visual lokal yang disetujui. |

Untuk memberi peluang membandingkan pengulangan, pengujian mengizinkan sampai tiga alternatif halaman pada semua varian graf. Konfigurasi aplikasi awal membatasi satu alternatif. Riwayat menolak duplikasi jika memori aktif. Pemeriksaan keselamatan sebelum eksekusi selalu berlaku. Perbandingan ini menggunakan mode aktif pada salinan di memori. Tidak ada publikasi perubahan ke dokumen asli.

## Hasil PDF digital sintetis

[Ringkasan mesin dalam JSON](benchmark-digital.json) memuat semua varian yang dijalankan serta rincian bahasa untuk E0 dan E5. Kumpulan memuat 56 sertifikat dari 14 kelompok skema dengan dua pilihan bahasa dan dua tata letak, dua paket dua halaman campuran serta dua kasus informasi minim. Total 60 dokumen, 62 halaman, 512 nilai acuan. Penyatuan berdasarkan kesamaan daftar kolom, indeks baris dan nilai acuan menghasilkan 24 grup. Ini perkiraan konservatif untuk generator, tanpa klaim 60 dokumen asal independen.

| Bahasa acuan | Dokumen | Halaman | Bahasa cocok E5 | Nilai cocok E0 dan E5 | Perlu tinjauan |
| --- | ---: | ---: | ---: | ---: | ---: |
| Indonesia | 30 | 30 | 30 | 262/262 | 0 |
| Inggris | 26 | 26 | 26 | 226/226 | 0 |
| Campuran | 2 | 4 | 2 | 22/22 | 0 |
| Belum diketahui | 2 | 2 | 2 | 0/2 | 2 |

Semua varian menghasilkan 510/512 nilai cocok (99,61%), 58/60 dokumen cocok seluruhnya (96,67%) dan 58 dokumen diterima otomatis. Tidak ditemukan dokumen diterima keliru di antara 58 itu. Dua dokumen minim konteks tetap tertahan. E1 sampai E5 mengenali bahasa 60/60. E0 tidak menghasilkan prediksi bahasa. Tidak ada langkah pemulihan tambahan. Data ini belum dapat membedakan manfaat relatif refleksi, memori atau pengulangan.

| Varian | p50 ms | p95 ms | p99 ms | Tambahan rata-rata ms | Total ms |
| --- | ---: | ---: | ---: | ---: | ---: |
| E0 | 26,06 | 40,29 | 105,75 | 0,00 | 1.754,66 |
| E1 | 56,40 | 98,69 | 208,25 | 33,60 | 3.770,90 |
| E2 | 54,82 | 100,82 | 166,44 | 31,51 | 3.645,51 |
| E3 | 53,68 | 95,02 | 132,92 | 30,59 | 3.590,00 |
| E4 | 56,30 | 101,95 | 133,02 | 31,20 | 3.626,49 |
| E5 | 55,35 | 106,81 | 169,65 | 32,14 | 3.683,13 |

Hasil dari eksekusi terakhir tanpa build atau pytest bersamaan. Latensi mesin berfluktuasi. Median E5 saat build berjalan bersamaan mencapai 88,62 ms. Jangan menetapkan SLA dari satu proses pengembangan. Urutan eksekusi dan biaya inisialisasi graf pertama juga dapat memengaruhi perbandingan.

**Bias pengembangan.** Pada percobaan awal satu kuantitas bersatuan ton diperlakukan sebagai uang dan memicu tinjauan tambahan. Aturan satuan diperbaiki dan kamus polis diperluas. Dua sampel `shm_shgb` dengan parameter bahasa Inggris tetap menghasilkan dokumen Indonesia. Label acuan bahasa pada eksperimen baru disesuaikan dengan isi generator. Sumber generator dan nilai acuan ekstraksi tetap sama. Kumpulan yang dipakai mengembangkan aturan ini tidak boleh dipakai untuk mengklaim generalisasi.

## Definisi pengukuran

- Kecocokan memakai `squeezed` yang menyamakan kapitalisasi dan spasi. Angka dan tanda baca lain tetap penting. Indeks baris KK harus sesuai. Presisi terhadap kolom acuan adalah jumlah cocok dibagi jumlah terisi. Recall adalah jumlah cocok dibagi semua kolom acuan. F1 menggabungkan keduanya. Kolom berlebih di luar acuan tidak dievaluasi.
- Cakupan adalah jumlah dokumen berstatus siap dibagi seluruh dokumen. Penerimaan keliru menghitung dokumen siap dengan sedikitnya satu kolom salah atau hilang dibagi seluruh dokumen siap. Proporsi koreksi audit di API memakai satuan kolom terverifikasi dan penyebut berbeda.
- Kandidat format valid hanya dihitung sebagai manfaat terverifikasi jika penggantian hipotesis pada salinan memperbaiki jumlah kolom cocok. Penurunan dihitung terpisah. Tidak ada penggantian nilai identitas secara otomatis pada aplikasi.
- CER dan WER memakai jarak edit karakter atau kata dibagi panjang acuan yang sesuai. Tanpa transkripsi acuan keduanya bernilai `null`. Akurasi struktur tabel lengkap, konsumsi puncak CPU/RAM/VRAM, produktivitas petugas dan biaya operasional per dokumen belum diukur.

## Reproduksi

Gunakan lingkungan uji terpisah. Pengujian kali ini juga memblokir pemanggilan `nvidia-smi` dari Python dan memakai direktori PostgreSQL sementara yang unik. Perintah di bawah untuk pengujian terfokus, build terpisah, dan benchmark digital.

```powershell
$env:OCR_DEVICE = "cpu"
$env:OCR_BACKEND = "onnxruntime"
$env:OFFLINE_MODE = "true"
$env:CUDA_VISIBLE_DEVICES = "-1"
$env:LANGSMITH_TRACING = "false"
$env:LANGCHAIN_TRACING_V2 = "false"
$testDir = Join-Path $env:TEMP ("docintel-check-" + [guid]::NewGuid().ToString("N"))
.\.venv\Scripts\python.exe -m pytest --basetemp=$testDir --tb=no tests/agentic tests/bilingual tests/learning tests/test_swagger_portal.py
npm.cmd --prefix web run build -- --outDir ../.venv/agent-web
.\.venv\Scripts\python.exe -m scripts.benchmark_agentic --source digital --size 60
```

Untuk menyimpan laporan agregat, tambahkan `--output` dengan jalur berkas baru. Ukuran bertahap 3, 5, 7, 10, 15, 20, 30, 40, 50 dan 60 berupa awalan dari kumpulan yang sama. Untuk `--source labelled`, sediakan terlebih dahulu manifest sintetis dan bobot lokal yang disetujui. Jangan memasukkan koleksi pribadi ke eksperimen ini. Lakukan evaluasi berikutnya menurut grup asal, jenis halaman dan tingkat kerusakan pada sampel terpisah.
