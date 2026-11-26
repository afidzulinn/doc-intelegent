# Hasil pengukuran

Dokumen ini mencatat apa yang sudah diukur, pada perangkat apa, dan cara mengulanginya. Semua angka berasal dari data sintetis atau paket uji di repositori ini pada laptop RTX 3050 4 GB. Angka itu belum mewakili dokumen dan beban produksi.

## Kamus istilah

Tabel di dokumen ini memakai beberapa istilah teknis. Ini artinya dalam bahasa sehari-hari.

| Istilah | Artinya |
| --- | --- |
| p95 | Waktu yang cukup untuk 19 dari 20 permintaan. Kalau p95 jawaban 2 detik, hampir semua orang menunggu paling lama 2 detik, dan hanya 1 dari 20 yang menunggu lebih lama. Angka ini dipakai karena rata-rata menyembunyikan pengalaman orang yang paling lama menunggu. |
| Median | Waktu yang paling umum. Separuh permintaan lebih cepat, separuh lebih lambat. |
| Hangat | Model sudah dimuat ke memori dan sudah menjawab setidaknya sekali. Ini kondisi pemakaian sehari-hari. |
| Dingin (cold start) | Model baru dinyalakan. Jawaban pertama lebih lambat karena model masih dimuat. |
| Token | Potongan kata. Satu kata biasanya 1 sampai 3 token. Kecepatan model diukur dalam token per detik. |
| Token pertama (TTFT) | Lama menunggu sampai kata pertama jawaban muncul. |
| OCR | Membaca tulisan dari gambar, pindaian, atau foto. |
| Retrieval | Mencari bagian dokumen yang berkaitan dengan pertanyaan. |
| Recall@k | Dari k hasil pencarian teratas, apakah bagian yang benar ikut muncul. |
| Abstensi | Sistem menolak menjawab karena dokumen tidak memuat jawabannya. Ini perilaku yang diinginkan. |
| VRAM | Memori kartu grafis (GPU). Model harus muat di sini. |
| Goodput | Jumlah permintaan per detik yang selesai cukup cepat, bukan sekadar selesai. |

## Pengukuran 26 November 2026 (Qwen3 asli di GPU)

Diukur lewat server demo dengan `llama-server` di RTX 3050 Laptop 4 GB.

| Yang diukur | Hasil |
| --- | --- |
| Lima soal preset `exim-demo`, Qwen3-4B | 4/4 jawaban benar, 1/1 penolakan benar |
| Lima soal preset `exim-demo`, Qwen3-1.7B | 4/4 jawaban benar, 1/1 penolakan benar |
| Token pertama sampai ke browser (4B) | 0,8 sampai 0,9 detik |
| Total per jawaban (4B, setelah pertanyaan pertama) | 1,0 sampai 1,5 detik |
| Kecepatan menulis (4B) | sekitar 53 token per detik |
| Pertanyaan pertama setelah server menyala | 15 sampai 31 detik, karena model embedding baru dimuat |
| Unggah DOCX satu halaman lewat Chat sampai siap ditanya | sekitar 1 detik |
| Unggah gambar pindaian satu halaman (OCR) sampai siap ditanya | 3,5 sampai 10 detik, berbeda antar-percobaan |
| VRAM terpakai saat 4B dimuat | sekitar 3,5 GB dari 4 GB |

Sampelnya kecil: lima soal preset dan dua dokumen baru. Tabel benchmark GPU di bagian "Hasil baseline" diukur sebelum prompt diubah ke label `B1..Bn` dan belum diulang.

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

## Cara mengulang pengukuran

Siapkan dependensi dan artefak saat jaringan tersedia. Gunakan virtualenv Python 3.10 atau lebih baru yang terpisah dari paket global. Runtime inferensi sepenuhnya Python; Node.js tidak diperlukan. Setup tersedia melalui Windows PowerShell.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e '.[dev]'
.\.venv\Scripts\python.exe -m scripts.prepare_models
```

`ragas==0.4.4` menarik `openai` 1.x dan `langchain-openai` 1.1.x. Pada virtualenv yang juga membaca paket global (`include-system-site-packages = true`), pastikan `huggingface-hub<1.0` dan `datasets<5` agar cocok dengan Transformers 4.44.

Untuk mereplikasi versi lokal yang memakai PyTorch 2.5.1, gunakan NumPy 1.26.4 dan OpenCV 4.10.0.84. `USE_TF=0` memilih backend PyTorch pada host yang juga memiliki TensorFlow. Perintah di bawah memakai bobot dan dependensi yang sudah tersedia. Untuk verifikasi egress tingkat OS, jalankan pada host uji dengan akses jaringan keluar diblokir dan loopback diizinkan. PostgreSQL benchmark start dan stop dengan `pgserver` di direktori sementara yang terpisah dari database aplikasi.

```powershell
$env:OFFLINE_MODE = 'true'
$env:USE_TF = '0'
$env:OMP_NUM_THREADS = '4'
$python = '.\.venv\Scripts\python.exe'
& $python -m scripts.benchmark ocr --split calibration --output benchmarks/results/ocr-calibration.json
& $python -m scripts.benchmark ocr --output benchmarks/results/ocr.json
& $python -m scripts.benchmark kk --output benchmarks/results/kk.json
& $python -m scripts.benchmark rag --split calibration --output benchmarks/results/rag-calibration.json
& $python -m scripts.benchmark rag --output benchmarks/results/rag.json
& $python -m scripts.benchmark gpu --repeats 1 --output benchmarks/results/gpu-langchain.json
& $python -m scripts.benchmark scale --counts 10,25,50 --scan-ratio 0.0 --output benchmarks/results/eximbank-scale.json
& $python -m scripts.benchmark scale --counts 10,25,50 --scan-ratio 0.25 --output benchmarks/results/eximbank-scale-scan25.json
& $python -m scripts.benchmark ragas --output benchmarks/results/eximbank-ragas.json   # butuh llama-server; tambah --no-llm-judge tanpa GPU
& $python -m pytest -o addopts= -p no:dash
```

Pembanding Docling memakai ekstra `complex-tables` pada virtualenv terpisah atau pada instalasi yang kompatibel. Jalankan persiapan Docling saat jaringan tersedia, lalu jalankan pembanding secara lokal.

```powershell
& $python -m pip install -e '.[complex-tables]'
& $python -m scripts.prepare_models --only docling
& $python -m scripts.benchmark kk --docling --output benchmarks/results/kk-docling.json
```

Suite GPU menjalankan server dari `bin/llama-cpp/llama-server.exe` pada 127.0.0.1:8181 dan menjalankan kedua GGUF secara bergantian. Nilai awal adalah 3.072 token konteks, maksimal 256 token jawaban, satu slot, mode reasoning mati, dan cache prompt mati. `--gpu-layers 99` meminta seluruh lapisan pada GPU. Gunakan `--gpu-layers 20` dan nama output terpisah untuk mengulang dengan offload parsial. Cold start mengukur peluncuran proses hingga health siap dan mencatat permintaan pertama terpisah. Peak RSS mencakup proses benchmark dan server LLM. Peak VRAM adalah penggunaan GPU total hasil sampling `nvidia-smi`, termasuk proses lain yang memakai GPU.

Seed 11–12 menjadi data kalibrasi dan 21–23 menjadi data uji. KK dan OCR memakai semua seed pada split. Korpus retrieval memakai seed pertama pada split dan satu set pertanyaan yang sama untuk setiap varian. Hasil OCR menghitung satu field target per dokumen. Review pada tabel berarti field target tertahan atau kosong. Akurasi field otomatis adalah jumlah exact match dibagi jumlah penerimaan otomatis. Recall@k memeriksa apakah dokumen dan halaman berlabel muncul dalam k chunk teratas. Akurasi jawaban memakai nilai target dalam jawaban dan akurasi kutipan mengharuskan himpunan dokumen–halaman yang tepat. Hasil fixture sintetis dan sampel p95 kecil dipakai untuk keputusan awal MVP.

## Hasil baseline

Artefak baseline di bawah memakai transport HTTPX dan chunk per bagian sebelum integrasi ini. Perintah GPU di atas menjalankan transport yang dipilih oleh `LLM_TRANSPORT` dan mencatatnya di hasil.

Model dan runtime yang dipakai mencakup Python 3.10.6, PostgreSQL 16.2, pgvector extension 0.6.2, pgvector Python 0.5.1, PyMuPDF 1.28.2, PaddleOCR 3.7.0, PaddlePaddle 3.3.1, PaddleX 3.7.2, OpenCV 4.10.0.84, NumPy 1.26.4, Sentence Transformers 3.0.1, Transformers 4.44.0, dan PyTorch 2.5.1. E5 menggunakan revisi `614241f622f53c4eeff9890bdc4f31cfecc418b3` dan bobot `model.safetensors`. Kedua revisi GGUF ditetapkan dalam skrip persiapan. [Skrip persiapan](../scripts/prepare_models.py)

| Eksperimen | Hasil uji pada fixture |
| --- | --- |
| OCR halaman penuh | 9/12 exact, 9/9 field otomatis akurat, dan 3/12 menuju review. Ketiga kegagalan berasal dari foto miring dengan silau. |
| OCR dengan preprocessing | 12/12 exact dan 12/12 otomatis akurat. Pada foto miring dengan silau naik dari 0/3 ke 3/3 exact. |
| OCR dengan preprocessing dan crop ambigu | 12/12 exact dan 12/12 otomatis akurat. Varian crop belum menambah hasil exact pada fixture ini. |
| KK posisi | 3/15 nama tidak lengkap pada satu halaman dan 3/15 pada tabel yang berlanjut. Seluruh 30 baris ditemukan dan tidak ada NIK yang berpindah baris. |
| KK grid | 30/30 baris ditemukan dengan nama utuh dan pasangan NIK yang sesuai. |
| KK Docling lokal | 30/30 baris ditemukan dengan pasangan yang tepat. p95 sebesar 13,45 detik untuk satu halaman dan 11,45 detik untuk tabel berlanjut. Pada run yang sama, parser grid mencapai 6,10 ms dan 11,69 ms. |
| RAG keyword / dense / hybrid | Ketiganya mencapai Recall@1, @3, dan @5 sebesar 5/5, termasuk dua pertanyaan layout. Keyword memiliki p95 terendah pada korpus ini. |
| RAG ekstraktif deterministik | Konteks penuh dan `scr_medium` mendapat 5/5 untuk jawaban, 5/5 untuk kutipan dan 2/2 abstensi. `scr_minimal` mendapat 4/5 untuk jawaban dan kutipan, serta 2/2 abstensi. |
| Smoke test scan | PP-OCRv5 membaca PDF raster, worker menyelesaikan indeks, dan query mendapat jawaban serta kutipan dari halaman 1. Uji memakai egress guard Python, PostgreSQL loopback, dan bobot lokal. |
| Akses | Fixture canary lulus untuk tiga mode retrieval, lookup, kutipan, preview, masking, dan unduhan. Uji ulang lulus setelah pencabutan izin atau akun, termasuk ketika jawaban sedang dibuat, versi pengganti masih dalam antrean, dan API dibuat ulang. |

Saat baseline ini diukur, suite regresi lulus 19/19. Per 26 November 2026 suite berisi 85 tes dan seluruhnya lulus. Worker menyiapkan model saat pertama kali mendeteksi halaman raster. Batas 45 detik diterapkan pada pemrosesan halaman setelah tahap pemuatan model.

Docling 2.60.1 memakai Transformers 4.57.1, Layout Heron revisi `8f39ad3`, dan TableFormer Accurate v2.3.0 yang telah tersedia lokal. Lihat rincian per kondisi, seed, dan varian. [OCR](../benchmarks/results/ocr.json) · [Kalibrasi OCR](../benchmarks/results/ocr-calibration.json) · [KK](../benchmarks/results/kk.json) · [Docling](../benchmarks/results/kk-docling.json) · [Retrieval dan smoke](../benchmarks/results/rag.json) · [Kalibrasi retrieval](../benchmarks/results/rag-calibration.json)

Pada RTX 3050 Laptop 4.096 MiB dengan driver 621.24 dan llama.cpp build 12676 (`d35dc4d9e`), Qwen3 4B memakai peak VRAM 3.215 MiB. Qwen3 1.7B memakai 1.788 MiB. Uji startup terpisah mengonfirmasi 37/37 dan 29/29 lapisan pada GPU. Kedua model dapat berjalan tanpa memindahkan lapisan ke CPU pada konfigurasi ini. Puncak RSS terukur dari proses benchmark dan server sekitar 3.224 MiB untuk 4B dan 3.001 MiB untuk 1.7B. Startup membutuhkan 11,55 detik untuk 4B dan 2,79 detik untuk 1.7B. [Hasil GPU](../benchmarks/results/gpu.json)

| Model dan konteks | Jawaban benar / kutipan benar / penolakan benar | Waktu jawab saat model sudah siap (19 dari 20 jawaban) | Waktu jawab saat OCR sedang berjalan (19 dari 20 jawaban) |
| --- | --- | ---: | ---: |
| Qwen3 1.7B penuh | 0/6 · 2/6 · 2/2 | 1.030 ms | 18.086 ms |
| Qwen3 1.7B `scr_medium` | 1/6 · 3/6 · 2/2 | 901 ms | 7.502 ms |
| Qwen3 1.7B `scr_minimal` | 1/6 · 3/6 · 2/2 | 1.182 ms | 18.507 ms |
| Qwen3 4B penuh | 5/6 · 6/6 · 2/2 | 1.991 ms | 9.985 ms |
| Qwen3 4B `scr_medium` | 5/6 · 6/6 · 2/2 | 1.747 ms | 20.265 ms |
| Qwen3 4B `scr_minimal` | 4/6 · 5/6 · 2/2 | 1.706 ms | 19.674 ms |

Untuk MVP pada beban dengan OCR, kandidat sementara adalah preprocessing di CPU, parser KK grid, dan Qwen3 4B dengan konteks penuh. Di antara konfigurasi yang memberikan 6/6 kutipan dan 2/2 abstensi, kandidat ini memiliki p95 terendah saat OCR berjalan. Keyword menjadi pilihan retrieval pada korpus sintetis yang diukur dengan p95 4,87 ms. Angka kualitas GPU masih di bawah usulan target jawaban, sehingga keputusan produksi tetap terbuka.

Untuk mengulang konfigurasi GPU kandidat melalui API, gunakan `LLM_MODEL_NAME=Qwen3-4B-Q4_K_M.gguf` dan alias server yang sama. Set `retrieval_mode` ke `hybrid` dan `context_reduction` ke `full`. Perbandingan model GPU memakai hybrid yang sama untuk semua varian.

Skor jawaban mensyaratkan nilai beserta satuan jika tercantum pada label. Dalam pemeriksaan ulang, satu jawaban 4B mengembalikan `45` untuk jawaban berlabel `45 detik` dengan kutipan halaman yang benar. Sebagian keluaran 1.7B mengulang awalan `evidence_id=` dalam ID kutipan sehingga ditahan oleh pemeriksaan ID.

Sejak 26 November 2026 blok bukti di prompt diberi label pendek `B1..Bn` dan kutipan model dipetakan kembali ke ID asli, termasuk bila model menambah awalan `evidence_id=`. Pada lima soal preset `exim-demo` di RTX 3050, 1.7B naik dari 0/4 menjadi 4/4 jawaban dan 4B dari 2/4 menjadi 4/4, keduanya 1/1 abstensi. Angka benchmark GPU di atas diukur sebelum perubahan ini dan belum diulang. Pemeriksaan otomatis di halaman Evaluasi (`answer_matches_ground_truth`) kini mencocokkan angka dan satuan, bukan potongan teks: semua angka label harus ada, angka lain ditolak kecuali sudah disebut di pertanyaan, dan satuan boleh dihilangkan hanya bila pertanyaan sudah menyebutnya (`15` diterima untuk "Berapa miliar ...?"). Skor `scripts.benchmark` tetap mensyaratkan satuan.

Jawaban chat kini dialirkan per token. Teks yang mengalir bersifat sementara: bila pemeriksaan kutipan gagal setelah model selesai, server mengirim event `reset` dan UI menggantinya dengan `bukti_tidak_cukup`. Izin dibaca ulang sebelum token pertama, kira-kira tiap detik selama model menulis, dan sebelum hasil akhir.

Usulan target untuk dibahas dengan pemilik sistem adalah p95 retrieval 150 ms, akurasi field yang diterima otomatis 99%, akurasi jawaban berkutipan dan abstensi 95%, dan peak VRAM 3.584 MiB agar ada ruang pada kartu 4 GiB. Porsi review perlu dipantau bersamaan dengan akurasi penerimaan otomatis. Satu temuan akses lintas akun yang tidak diizinkan menggagalkan uji akses. SLA dan keputusan produksi memerlukan dokumen serta volume yang mewakili pemakaian bisnis.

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
| `office` (5) | DOCX dan XLSX | teks dapat dicari 5/5, sensitivitas 5/5 |
| `rahasia_tanpa_cap` (5) | memo kredit tanpa kata RAHASIA | sensitivitas 5/5 |

Angka akurasi KTP di atas diukur sebelum pengaman resolusi rendah ditambahkan. Pada pengukuran itu 4 nilai salah lolos berstatus `ditemukan`, semuanya dari varian resolusi rendah. Setelah pengaman aktif, kelima KTP resolusi rendah masuk `needs_review` dengan 0 nilai salah yang lolos.

Aturan yang menangani dokumen berantakan:

- **Default-deny sensitivitas** (`classify_document`): dokumen naratif atau tak dikenal tanpa penanda publik menjadi `confidential` walau tanpa cap RAHASIA. NIK berformat valid, NPWP, atau nomor rekening berlabel menaikkannya ke `sensitive_pii`.
- **Review nama** (`name_needs_review`): nama satu kata sepanjang 10 huruf atau lebih, kata di atas 14 huruf, atau karakter di luar huruf, spasi, apostrof, titik, dan koma masuk `perlu_verifikasi` walau keyakinan OCR tinggi.
- **Resolusi rendah**: gambar dengan sisi pendek di bawah 320 px membuat seluruh field KTP masuk `perlu_verifikasi`.
- **Sertifikat berbahasa Inggris**: label `Certificate Number`, `Issued By`, `Date of Issue`; jenis dan tanggal yang disimpulkan dari kalimat selalu `perlu_verifikasi`.
- **Intake DOCX/XLSX** (`app/normalize.py`): diubah ke PDF teks saat unggah dengan pustaka standar saja, disimpan sebagai `nama.docx.pdf`. Berkas Office asli tidak disimpan.
- **Jenis per halaman** (migrasi `0005`, kolom `document_pages.page_doc_type`): tiap halaman diklasifikasi sendiri, bundel mewarisi sensitivitas halaman paling ketat, dan jenis dokumen mengikuti jenis halaman terbanyak.

`dataset/messy/qa/standar_pelayanan_qa.json` memuat 40 pertanyaan berlabel (36 terjawab dengan nomor halaman, 4 tanpa bukti) untuk PDF standar pelayanan. Labelnya disusun dari teks PDF dan masih perlu diverifikasi manusia.
