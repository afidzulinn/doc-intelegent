# Evaluasi document intelligence (KK)

Kerangka ini mengukur hasil baca KK terhadap kunci jawaban berlabel. CER dan WER saja tidak cukup. Sistem bisa membaca semua huruf dengan benar, tetapi menempelkan nilai ke anggota yang salah. Karena itu, evaluasi menilai 11 level, dari teks sampai risiko bisnis.

Semua angka dihitung dari prediksi nyata. Dataset saat ini fiktif (sintetis). Angkanya tidak mewakili akurasi dokumen asli dan tidak cukup untuk klaim siap produksi.

## Cara menjalankan

```powershell
# 1. Bangun dataset fiktif (64 sumber, 8 varian, 488 dokumen). Hasilnya di datasets/kk.
.\.venv\Scripts\python.exe scripts\evaluate_document_intelligence.py build

# 2. Jalankan evaluasi di venv (PDF digital saja; venv tidak punya onnxruntime).
.\.venv\Scripts\python.exe scripts\evaluate_document_intelligence.py run --split test --variants digital --configs A,B,D,E,F,G --workers 1,2

# 3. Jalankan evaluasi dengan OCR di image Docker CPU (semua varian).
docker run --rm --network none -e OCR_DEVICE=cpu -v "${PWD}:/work" -v "${PWD}\models:/srv/docintel/models:ro" -w /work --entrypoint python docintel-local:cpu scripts/evaluate_document_intelligence.py run --split test --variants digital scan low_resolution photo rotated rotated_90 blur compression --configs A,B,D,E,F,G --workers 1,2

# 4. Uji evaluator.
.\.venv\Scripts\python.exe -m pytest tests\evaluation
```

Hasil ditulis ke `reports/evaluation/run_<waktu>/`:
- Mesin: `config.yaml`, `dataset_manifest.json`, `metrics.json`, dan tujuh CSV.
- Manusia: `benchmark_summary.md`, `evaluation_report.html`, dan `charts/`.
- Aplikasi: halaman **Benchmark** (`#/siklus/benchmark`) menampilkan metrik keseluruhan dan status target dari run terbaru lewat `GET /api/v1/quality/evaluation` (izin `doc:read`). Di Docker, folder `reports/evaluation` dipasang baca-saja ke kontainer. Rincian per kelompok tetap ada di folder run.

Nilai di `error_analysis.csv` disamarkan secara bawaan. Opsi `--unmasked` hanya untuk data fiktif.

## Konfigurasi

| Kode | Isi | Status |
| --- | --- | --- |
| A | Teks atau OCR tanpa pra-proses | Dijalankan |
| B | OCR dengan pra-proses | Dijalankan |
| C | OCR dengan deteksi layout | NOT_EVALUATED: jalur KK tidak punya detektor layout terpisah |
| D | Pembaca tabel dan anggota | Dijalankan |
| E | Pipeline deterministik lengkap, termasuk validasi | Dijalankan |
| F | E dengan recovery adaptif (agen) | Dijalankan |
| G | F dengan VLM lokal (Qwen) | Hanya dengan `--qwen` bila server Qwen bisa dijangkau |
| H | Hasil yang sudah diverifikasi manusia | NOT_EVALUATED: butuh dokumen hasil review |

Setiap konfigurasi memprediksi semua dokumen lebih dulu. Kunci jawaban baru dibuka setelah semua prediksi konfigurasi itu ada. Pipeline tidak pernah menerima kunci jawaban.

## Aturan pencocokan

- **NIK dan Nomor KK:** harus sama digit per digit. Salah satu digit tetap salah. Galat digit dilaporkan terpisah.
- **Tanggal:** benar bila harinya sama, setelah diubah ke ISO.
- **Isian teks lain:** dibandingkan setelah huruf besar-kecil, spasi, dan tanda baca disamakan. Huruf tidak pernah diubah menjadi angka.
- **Kemiripan nama dan alamat:** hanya diagnostik, bukan syarat benar.
- **Anggota:** prediksi dicocokkan ke baris tabel A lewat geometri baris (IoU vertikal minimal 0,5), bukan lewat nilai yang sedang dinilai.
- **Link tabel A ke B:** dinilai dari geometri baris B yang dipakai prediksi.
- **Baris kosong:** slot tabel yang tidak terisi tidak dihitung sebagai anggota yang hilang.
- **Kontaminasi:** anggota yang memuat nilai milik anggota lain menurut kunci jawaban.

## Statistik dan target

- **Proporsi tingkat dokumen:** interval Wilson 95%.
- **Isian, anggota, dan link:** bootstrap per dokumen (1000 ulangan, seed 20261221). Intervalnya dilebarkan ke Wilson dengan n = jumlah dokumen, karena bootstrap menghasilkan interval nol-lebar saat semua dokumen sama.
- **PASS atau FAIL** hanya bila seluruh interval berada di satu sisi target. Bila tidak, statusnya INSUFFICIENT_DATA. Penyebut nol berstatus NOT_EVALUATED, tidak pernah 0 atau 1.
- **Target bawaan:** ada di `scripts/evaluation/records.py` (`TARGETS`). Target adalah sasaran rekayasa, bukan hasil.

## Dataset

- Generator: `scripts/evaluation/dataset.py`, versi `kk-synthetic-1`. Semua nama dan nomor fiktif.
- Skenario: 1, 2, 3, 5, 8, dan 10 anggota, nama panjang dua baris, nama mirip, isian opsional kosong, baris terisi sebagian, nomor baris hilang atau dobel, baris tabel B hilang, slot kosong bernomor, garis tabel putus, dan tabel B di halaman 2.
- Dua template (`kk-2016`, `kk-2010`) dan delapan varian: PDF digital, pindaian, resolusi rendah, foto ponsel dengan perspektif, bayangan, silau, dan blur, rotasi 4 derajat, rotasi 90 derajat, blur, dan JPEG kualitas 20.
- Split ditentukan dari hash rumah tangga. Semua varian satu sumber selalu berada di split yang sama. Pemeriksaan kebocoran mencakup rumah tangga, sumber, Nomor KK, dan NIK.
- `datasets/kk/metadata/test_lock.json` membekukan kunci jawaban split test. Build berhenti bila kunci jawaban test berubah, kecuali dengan `--relock`.

## Batas

- Belum ada kunci jawaban berlabel untuk dokumen asli. Akurasi dunia nyata belum bisa dilaporkan.
- L2 layout tidak dinilai karena jalur KK tidak menghasilkan region. Kotak tabelnya hanya gabungan baris anggota, jadi `table_detection_accuracy` juga NOT_EVALUATED.
- GriTS belum diimplementasikan. Sel gabungan tidak ada di kunci jawaban.
- Metrik GPU, VRAM, biaya, dan waktu tinjauan manusia NOT_EVALUATED pada mesin tanpa GPU dan tanpa log tinjauan.
