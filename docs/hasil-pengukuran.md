# Hasil pengukuran

Dokumen ini mencatat apa yang sudah diukur, pada perangkat apa, dan cara mengulanginya. Semua angka berasal dari data sintetis atau paket uji di repositori ini pada laptop RTX 3050 4 GB. Angka itu belum mewakili dokumen dan beban produksi.

## Kamus istilah

Tabel di dokumen ini memakai beberapa istilah teknis. Ini artinya dalam bahasa sehari-hari.

| Istilah | Artinya |
| --- | --- |
| p95 | Waktu yang cukup untuk 19 dari 20 dokumen. Kalau p95 baca 2 detik, hampir semua dokumen selesai paling lama 2 detik, dan hanya 1 dari 20 yang lebih lama. Angka ini dipakai karena rata-rata menyembunyikan dokumen yang paling lama. |
| Median | Waktu yang paling umum. Separuh dokumen lebih cepat, separuh lebih lambat. |
| OCR | Membaca tulisan dari gambar, pindaian, atau foto. |
| Token | Potongan kata yang ditulis model penglihatan saat menyalin halaman. Satu kata biasanya 1 sampai 3 token. |
| VRAM | Memori kartu grafis (GPU). Model harus muat di sini. |

Hasil baca per jumlah sampel (3, 5, 7, 10, ... dokumen) untuk tiap model ada di [benchmark baca per sampel](benchmark-baca-per-sampel.md).

## Uji dengan pindaian asli (tiga PDF di `dataset/raw_google`)

Tiga PDF berisi pindaian KTP, KK, dan NPWP dari dunia nyata, 7 halaman, sebagian dipindai miring 90 derajat. Tidak ada kunci jawaban, jadi yang diukur adalah apakah berkas selesai diproses, apa yang ditemukan, dan apakah hasil yang meragukan masuk review. Kebenaran nilai per field belum diverifikasi manusia.

| | Sebelum perbaikan | Sesudah perbaikan |
| --- | --- | --- |
| Berkas selesai diproses | 1 dari 3 (dua gagal kena batas waktu 45 detik) | 3 dari 3 |
| Waktu per berkas | 64 sampai 279 detik | 35 sampai 105 detik |
| Waktu OCR per halaman padat (KK, 180 baris teks) | 75 sampai 140 detik | 11 sampai 13 detik saat mesin tidak sibuk |
| NIK KTP terbaca dengan format valid | 0 dari 3 | 2 dari 3 |
| Baris anggota KK terbaca | 0 | 12 baris dari 3 halaman KK |
| Berkas yang lolos tanpa review | 0 | 0 (ketiganya masuk review) |

Perbaikannya:

- **Kecepatan.** Pengenalan teks kini memakai akselerasi oneDNN, sedangkan deteksi tetap tanpa akselerasi karena gagal pada paddlepaddle 3.3.1. Teks yang dihasilkan identik pada tiga halaman pembanding.
- **Halaman miring.** Bila kebanyakan kotak teks berdiri tegak, halaman dibaca pada dua putaran seperempat dan yang lebih banyak terbaca dipakai.
- **KK tanpa judul.** Halaman dengan beberapa nomor 16 digit dan nama kolom tabel keluarga dikenali sebagai KK walau judulnya tidak terbaca.
- **KK dengan tata letak berbeda.** Bila pembaca tabel tidak menemukan baris, baris dibaca dari posisi NIK dan semuanya masuk review.
- **Halaman identitas yang kosong.** Satu halaman KTP atau KK tanpa hasil membuat seluruh berkas masuk review.
- **Batas waktu per halaman** dinaikkan dari 45 ke 120 detik.

Yang belum: NPWP belum punya pembaca field sendiri dan disimpan sebagai teks biasa. Satu KTP masih tidak terbaca NIK-nya. Waktu OCR berubah-ubah sampai dua kali lipat antar-percobaan pada laptop yang sama.

## Mesin pembaca gambar: PP-OCRv5, PP-OCRv6, dan model penglihatan (27 November 2026)

### PP-OCRv5 dibanding PP-OCRv6

Diukur dengan `python -m scripts.compare_ocr_engines` pada 56 pindaian sertifikat buatan (14 jenis, dua bahasa, dua tata letak; 150 DPI, diputar sedikit, diburamkan, JPEG), 488 nilai. Hasil lengkap di `benchmarks/results/ocr-engines.json`.

| Mesin | Nilai benar dan diterima | Nilai salah yang lolos diam-diam | Nilai hilang atau salah yang tertahan | Detik per halaman |
| --- | --- | --- | --- | --- |
| PP-OCRv5 mobile, cara lama (Paddle) | 487 dari 488 | 0 | 0 | 6 sampai 7 |
| PP-OCRv5 mobile, ONNX Runtime | 487 dari 488 | 0 | 0 | 3 |
| PP-OCRv6 small, ONNX Runtime | 465 dari 488 | 4 | 19 | 2 |
| PP-OCRv6 medium, ONNX Runtime | 475 dari 488 | 1 | 11 | 25 |

Satu nilai sisanya pada PP-OCRv5 terbaca benar tetapi ditahan untuk dicek. Kolom detik diukur pada satu halaman saat laptop tidak mengerjakan hal lain; waktu di berkas hasil lebih besar karena uji lain berjalan bersamaan.

Kesimpulan:

- **PP-OCRv6 tidak lebih baik untuk dokumen berbahasa Indonesia di sistem ini.** Ia sering menghilangkan spasi: "SNI 7188.7:2016" terbaca "SNI7188.7:2016", dan titik dua menempel ke label ("Nomor SNI:"). PP-OCRv5 yang dipakai adalah model khusus huruf Latin, sedangkan PP-OCRv6 satu model untuk 50 bahasa. Halaman resmi PP-OCRv6 sendiri menyebut angka keunggulannya diukur pada kumpulan uji yang berbeda dari PP-OCRv5, jadi tidak bisa dibandingkan langsung.
- **Yang benar-benar membantu adalah mengganti cara menjalankannya.** PP-OCRv5 yang sama, dijalankan dengan ONNX Runtime, menghasilkan teks yang persis sama dalam separuh waktu. Ini sekarang bawaan bila berkas `inference.onnx` ada.
- PP-OCRv5 mobile tetap bawaan. PP-OCRv6 bisa dipilih di **Pengaturan sistem** bagi yang ingin mencobanya pada dokumen berhuruf Cina atau Jepang.

Tiga pindaian asli di `dataset/raw_google` diulang dengan ONNX Runtime: hasilnya sama (3 dari 3 selesai, 2 dari 3 NIK KTP berformat sah, 12 baris KK, semuanya masuk review) dan waktu per berkas turun dari 35 sampai 105 detik menjadi 22 sampai 84 detik.

### Model penglihatan (membaca gambar langsung)

Ini uji coba kecil, belum dipasang di alur ingest. Semuanya dijalankan di CPU lewat `llama-server`. Catatan: uji ini dijalankan sebelum diketahui bahwa `llama-server` tetap meminjam kartu grafis untuk sebagian pekerjaan kecuali diberi `--device none`, jadi waktu di tabel ini bukan CPU murni. Angka yang benar-benar terpisah antara CPU dan kartu grafis, pada pindaian asli, ada di bagian berikutnya.

| Model | Yang diuji | Hasil | Waktu di CPU |
| --- | --- | --- | --- |
| PaddleOCR-VL-1.5 (arXiv 2601.21957, 0,9 miliar parameter, khusus dokumen) | 3 pindaian, menyalin seluruh halaman | 21 dari 21 nilai tercetak tersalin persis, spasi utuh | 36 sampai 42 detik per halaman |
| PaddleOCR-VL-1.5 | 6 potongan kecil berisi satu nilai | Terbaca sesuai isi potongan | 3,1 sampai 3,5 detik per potongan |

Yang perlu diketahui sebelum memakainya:

- Jumlah contohnya sangat sedikit dan semuanya dokumen buatan. Ini menunjukkan arah, bukan angka ketepatan.
- Dalam mode salin teks, model ini tidak memberi letak tiap kata. Pembacaan field, potongan bukti, dan fitur tandai di gambar di sistem ini bergantung pada letak kata, jadi model ini belum bisa langsung menggantikan PP-OCRv5 sebagai pembaca utama.
- Kecepatan di kartu grafis belum diukur. Paper melaporkan 0,53 halaman per detik pada RTX 3060 12 GB; kartu 4 GB tidak ada di tabel mereka.
- Model penglihatan bisa menulis kata yang masuk akal tetapi tidak ada di gambar. Halaman PP-OCRv6 menyebut risiko ini. Karena itu hasilnya tetap harus dicocokkan dengan pembaca lain atau dicek orang.

## Pemakaian CPU, RAM, dan kartu grafis tiap model (27 November 2026)

Diukur dengan `python -m scripts.measure_resources` pada laptop acuan (Intel i5-12500H 12 inti 16 thread, RAM 16 GB, RTX 3050 4 GB) dengan kartu grafis kosong. Bahan OCR dan pembaca penglihatan adalah isi `dataset/raw_google`: 4 berkas, 8 halaman pindaian KTP, KK, dan NPWP asli. Tidak ada kunci jawaban untuk berkas itu, jadi yang dihitung adalah waktu, pemakaian mesin, dan seberapa sering dua pembaca sepakat. Hasil lengkap di `benchmarks/results/resource-usage.json`; berkas itu hanya berisi hitungan dan waktu.

"Inti CPU" berarti jumlah inti yang sibuk penuh; laptop ini punya 16.

### PP-OCRv5 di CPU

| Model | Kecepatan | Inti CPU sibuk | Tambahan RAM |
| --- | --- | --- | --- |
| PP-OCRv5 mobile (membaca gambar) | 2,6 sampai 9,2 detik per halaman, tengah 4,4; sekitar 13 halaman per menit | 7,4 rata-rata, 9 puncak | 2,4 GB |

PP-OCRv5 di sini tidak memakai kartu grafis sama sekali; angka PP-OCRv5 di kartu grafis ada di [benchmark baca per sampel](benchmark-baca-per-sampel.md). Waktu OCR pada halaman yang sama pernah terukur 2 sampai 3 kali lebih lama saat laptop sedang sibuk atau panas, jadi angka di atas adalah keadaan lancar.

### PaddleOCR-VL-1.5 (pembaca penglihatan dari arXiv 2601.21957)

| Pemakaian | Di mana | Memori kartu grafis | Inti CPU sibuk | RAM | Waktu |
| --- | --- | --- | --- | --- | --- |
| Membaca potongan kecil berisi satu nomor | Kartu grafis | 1,9 GB dimuat, 2,0 GB puncak | 0,9 | 1,4 GB | 0,25 detik per potongan |
| Membaca potongan kecil berisi satu nomor | CPU saja | 0 | 11,8 | 1,9 GB | 2,9 detik per potongan |
| Menyalin satu halaman penuh | Kartu grafis | 2,1 GB puncak | 1,2 | 1,8 GB | 2,0 sampai 20,9 detik, tengah 5,6; 154 token per detik |

Yang terlihat pada halaman asli:

- **Sebagai pembaca halaman penuh, ia belum bisa diandalkan untuk halaman padat.** Pada 3 dari 8 halaman, keluarannya berulang-ulang sampai batas 3.000 token dan berhenti di situ (inilah yang 20 detik). Dari 16 nomor 16 digit yang ditemukan PP-OCRv5, pembacaan halaman penuh hanya memberi nomor yang sama untuk 8.
- **Sebagai pembaca kedua untuk potongan kecil, hasilnya bagus.** Ke-16 potongan nomor terbaca sebagai nomor berformat NIK yang sah, sedangkan bacaan PP-OCRv5 hanya sah untuk 14. Keduanya sepakat pada 12 dari 16. Dari 4 yang berbeda, 2 adalah nomor yang oleh PP-OCRv5 dibaca dengan format tidak sah. Format sah bukan bukti nomornya benar, jadi 4 nomor itu tetap harus dicek orang; yang penting, perbedaannya tertangkap.

## Cara mengulang pengukuran

Siapkan dependensi dan artefak saat jaringan tersedia. Gunakan virtualenv Python 3.10 atau lebih baru yang terpisah dari paket global. Runtime inferensi sepenuhnya Python; Node.js tidak diperlukan. Setup tersedia melalui Windows PowerShell.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e '.[dev]'
.\.venv\Scripts\python.exe -m scripts.prepare_models
```

Untuk mereplikasi versi lokal yang memakai PyTorch 2.5.1, gunakan NumPy 1.26.4 dan OpenCV 4.10.0.84. `USE_TF=0` memilih backend PyTorch pada host yang juga memiliki TensorFlow. Perintah di bawah memakai bobot dan dependensi yang sudah tersedia. Untuk verifikasi egress tingkat OS, jalankan pada host uji dengan akses jaringan keluar diblokir dan loopback diizinkan. PostgreSQL benchmark start dan stop dengan `pgserver` di direktori sementara yang terpisah dari database aplikasi.

```powershell
$env:OFFLINE_MODE = 'true'
$env:USE_TF = '0'
$env:OMP_NUM_THREADS = '4'
$python = '.\.venv\Scripts\python.exe'
& $python -m scripts.benchmark ocr --split calibration --output benchmarks/results/ocr-calibration.json
& $python -m scripts.benchmark ocr --output benchmarks/results/ocr.json
& $python -m scripts.benchmark kk --output benchmarks/results/kk.json
& $python -m scripts.benchmark_reading   # waktu dan ketepatan baca per n dokumen
& $python -m pytest -o addopts= -p no:dash
```

Pembanding Docling memakai ekstra `complex-tables` pada virtualenv terpisah atau pada instalasi yang kompatibel. Jalankan persiapan Docling saat jaringan tersedia, lalu jalankan pembanding secara lokal.

```powershell
& $python -m pip install -e '.[complex-tables]'
& $python -m scripts.prepare_models --only docling
& $python -m scripts.benchmark kk --docling --output benchmarks/results/kk-docling.json
```
Seed 11 sampai 12 menjadi data kalibrasi dan 21 sampai 23 menjadi data uji. KK dan OCR memakai semua seed pada split. Hasil OCR menghitung satu field target per dokumen. Review pada tabel berarti field target tertahan atau kosong. Akurasi field otomatis adalah jumlah yang persis sama dibagi jumlah yang diterima otomatis.

## Hasil baseline

Model dan runtime yang dipakai mencakup Python 3.10.6, PostgreSQL 16.2, PyMuPDF 1.28.2, PaddleOCR 3.7.0, PaddlePaddle 3.3.1, PaddleX 3.7.2, OpenCV 4.10.0.84, NumPy 1.26.4, Transformers 4.44.0, dan PyTorch 2.5.1. Revisi model ditetapkan dalam skrip persiapan. [Skrip persiapan](../scripts/prepare_models.py)

| Eksperimen | Hasil uji pada fixture |
| --- | --- |
| OCR halaman penuh | 9/12 exact, 9/9 field otomatis akurat, dan 3/12 menuju review. Ketiga kegagalan berasal dari foto miring dengan silau. |
| OCR dengan preprocessing | 12/12 exact dan 12/12 otomatis akurat. Pada foto miring dengan silau naik dari 0/3 ke 3/3 exact. |
| OCR dengan preprocessing dan crop ambigu | 12/12 exact dan 12/12 otomatis akurat. Varian crop belum menambah hasil exact pada fixture ini. |
| KK posisi | 3/15 nama tidak lengkap pada satu halaman dan 3/15 pada tabel yang berlanjut. Seluruh 30 baris ditemukan dan tidak ada NIK yang berpindah baris. |
| KK grid | 30/30 baris ditemukan dengan nama utuh dan pasangan NIK yang sesuai. |
| KK Docling lokal | 30/30 baris ditemukan dengan pasangan yang tepat. p95 sebesar 13,45 detik untuk satu halaman dan 11,45 detik untuk tabel berlanjut. Pada run yang sama, parser grid mencapai 6,10 ms dan 11,69 ms. |
| Smoke test scan | PP-OCRv5 membaca PDF raster dan worker menyimpan field beserta letaknya. Uji memakai egress guard Python, PostgreSQL loopback, dan bobot lokal. |
| Akses | Fixture canary lulus untuk lookup, preview, masking, dan unduhan. Uji ulang lulus setelah pencabutan izin atau akun, termasuk ketika versi pengganti masih dalam antrean dan API dibuat ulang. |

Saat baseline ini diukur, suite regresi lulus 19/19. Per 26 November 2026 suite berisi 85 tes dan seluruhnya lulus. Worker menyiapkan model saat pertama kali mendeteksi halaman raster. Batas 45 detik diterapkan pada pemrosesan halaman setelah tahap pemuatan model.

Docling 2.60.1 memakai Transformers 4.57.1, Layout Heron revisi `8f39ad3`, dan TableFormer Accurate v2.3.0 yang telah tersedia lokal. Lihat rincian per kondisi, seed, dan varian. [OCR](../benchmarks/results/ocr.json) · [Kalibrasi OCR](../benchmarks/results/ocr-calibration.json) · [KK](../benchmarks/results/kk.json) · [Docling](../benchmarks/results/kk-docling.json)

## Dokumen berantakan dan paket uji 2

Paket uji 1 (61 dokumen) rapi dan terkategori. Paket uji 2 meniru berkas yang benar-benar diterima bank dan dibangun sepenuhnya offline dari paket 1:

```powershell
& $python -m scripts.prepare_messy_package      # dataset/messy/ + manifest_messy.json
& $python -m scripts.evaluate_messy_package     # benchmarks/results/messy-package.json
```

| Kategori | Isi | Hasil terukur (CPU, PP-OCRv5) |
|---|---|---|
| `ktp_distorsi` (30) | foto perspektif, miring, buram, silau, terpotong, resolusi rendah | NIK 29/30, nama 26/30, tanggal lahir 24/30; sekitar 9 detik per gambar |
| `kk_pindai` (10) | KK dirender lalu diberi efek pindai | 10/10 dokumen, semua baris NIK dan nama tepat; sekitar 21 detik per dokumen |
| `sertifikat_ekspor` (10) | SKA, ISO, halal, SVLK berbahasa Indonesia | nomor sertifikat 10/10 |
| `bundel_campuran` (5) | perjanjian + KTP + KK dalam satu PDF | jenis per halaman 5/5, sensitivitas `sensitive_pii` 5/5, field KTP 5/5 |
| `office` (5) | DOCX dan XLSX | teks terbaca 5/5, sensitivitas 5/5 |
| `rahasia_tanpa_cap` (5) | memo kredit tanpa kata RAHASIA | sensitivitas 5/5 |

Angka akurasi KTP di atas diukur sebelum pengaman resolusi rendah ditambahkan. Pada pengukuran itu 4 nilai salah lolos berstatus `ditemukan`, semuanya dari varian resolusi rendah. Setelah pengaman aktif, kelima KTP resolusi rendah masuk `needs_review` dengan 0 nilai salah yang lolos.

Aturan yang menangani dokumen berantakan:

- **Default-deny sensitivitas** (`classify_document`): dokumen naratif atau tak dikenal tanpa penanda publik menjadi `confidential` walau tanpa cap RAHASIA. NIK berformat valid, NPWP, atau nomor rekening berlabel menaikkannya ke `sensitive_pii`.
- **Review nama** (`name_needs_review`): nama satu kata sepanjang 10 huruf atau lebih, kata di atas 14 huruf, atau karakter di luar huruf, spasi, apostrof, titik, dan koma masuk `perlu_verifikasi` walau keyakinan OCR tinggi.
- **Resolusi rendah**: gambar dengan sisi pendek di bawah 320 px membuat seluruh field KTP masuk `perlu_verifikasi`.
- **Sertifikat berbahasa Inggris**: label `Certificate Number`, `Issued By`, `Date of Issue`; jenis dan tanggal yang disimpulkan dari kalimat selalu `perlu_verifikasi`.
- **Intake DOCX/XLSX** (`app/normalize.py`): diubah ke PDF teks saat unggah dengan pustaka standar saja, disimpan sebagai `nama.docx.pdf`. Berkas Office asli tidak disimpan.
- **Jenis per halaman** (migrasi `0005`, kolom `document_pages.page_doc_type`): tiap halaman diklasifikasi sendiri, bundel mewarisi sensitivitas halaman paling ketat, dan jenis dokumen mengikuti jenis halaman terbanyak.
