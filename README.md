# DocIntel Lokal

## Pilih panduan instalasi Docker

| Sistem operasi | Panduan lengkap | Ringkasan PDF | Jalankan setelah menyiapkan model |
| --- | --- | --- | --- |
| Windows 11 x64 | [PowerShell dan WSL 2](docs/instalasi-windows.md) | [Windows](docs/panduan/instalasi-windows.pdf) | `.\start.cmd auto` |
| Linux | [Docker Engine dan SSH](docs/instalasi-linux.md) | [Linux](docs/panduan/instalasi-linux.pdf) | `sh ./start.sh auto` |
| macOS | [Apple silicon dan Intel](docs/instalasi-macos.md) | [macOS](docs/panduan/instalasi-macos.pdf) | `sh ./start.sh cpu` |

[Instalasi luring dengan CPU](docs/instalasi-luring.md) menjelaskan pemindahan image dan model ke mesin tanpa akses internet. Untuk OCR yang wajib memakai NVIDIA pada Windows atau Linux x86-64, ikuti [instalasi GPU](docs/instalasi-gpu.md) atau [PDF tim IT](docs/panduan/instalasi-gpu.pdf). Qwen3-VL memakai CPU pada semua profil. Pada Mac, OCR juga memakai CPU. Uji ARM64 dilakukan melalui emulasi. Uji langsung pada Mac fisik masih diperlukan.

[Panduan penggunaan dan cara kerja (PDF)](docs/panduan/panduan-docintel.pdf) · [Berkas latihan dua halaman](docs/panduan/latihan-docintel.pdf) · [Sumber LaTeX](docs/panduan/panduan-docintel.tex)

[Qwen3-VL lokal dan kolom PostgreSQL per jenis dokumen](docs/qwen-vl.md) membahas persiapan model, persetujuan manusia, hasil riset dan pengujian. Untuk penyiapan baru, baca panduan Qwen ini bersama PDF.

Untuk mencoba alur dari unggah hingga ekspor, siapkan ruang latihan terpisah mengikuti halaman 14, lalu ikuti contoh di halaman 5 sampai 8.

## Menjalankan seluruh aplikasi dengan Docker

Jalankan Docker Desktop dengan kontainer Linux di Windows atau macOS, atau gunakan Docker Engine dengan Compose di Linux. Saat pertama kali memasang atau setelah pindah PC, pilih satu perintah dari folder proyek. Bobot model tidak ikut dalam Git maupun ZIP. Persiapan ini membutuhkan internet untuk berkas atau image yang belum ada.

| Sistem | Pasang OCR dan Qwen, lalu jalankan aplikasi |
| --- | --- |
| Windows PowerShell | `.\start.cmd auto --setup-qwen` |
| Linux x86-64 | `sh ./start.sh auto --setup-qwen` |
| macOS atau Linux ARM64 | `sh ./start.sh cpu --setup-qwen` |

Peluncur memeriksa SHA-256 berkas, menjalankan aplikasi dan memeriksa koneksi worker ke model visual. Mode `auto` menguji NVIDIA di Docker dengan gambar sintetis. Bila CUDA tidak tersedia atau gagal memulai OCR, worker memakai CPU. Qwen tetap memakai CPU. Untuk pemakaian berikutnya, jalankan perintah pada tabel pertama.

Di [status worker](http://127.0.0.1:8787/ready), periksa `device`, `fallback_reason` dan `qwen.status`. Nilai `ready` pada `qwen.status` menunjukkan worker mengenali model dan dukungan gambar. Jumlah halaman yang selesai dibaca Qwen dan isian yang ditambahkan terlihat pada hasil setiap dokumen baru. Lihat [cara memeriksa Qwen](docs/qwen-vl.md#periksa-kesiapan) jika statusnya berbeda. Perintah `docker compose up` tanpa opsi di repositori ini hanya menyalakan PostgreSQL untuk pengembangan.

Deteksi diulang setiap kali peluncur dijalankan. Perintah langsung `docker compose -f compose.local.yaml up -d --build --wait` tetap tersedia untuk CPU. Lihat [mode perangkat dan instalasi luring](docs/workflow/README.md#pemilihan-gpu-dan-cpu).

Buka [Proses dokumen](http://127.0.0.1:8787/#/alur) langsung tanpa login. Bahasa awal adalah Indonesia. Pilihan **EN** atau **ID** sebelumnya tetap tersimpan di peramban.

1. Pilih **Pilih berkas** atau lepaskan satu dokumen di area unggah. Berkas lama dapat dicari di **Dokumen terbaru**.
2. Saat status **Perlu diperiksa**, buka dokumen dan cocokkan isian dengan sumber. Jika benar, pilih **Sesuai dengan sumber**. Jika keliru, perbaiki nilainya lalu pilih **Simpan koreksi**.
3. Periksa seluruh hasil, centang konfirmasi dan pilih **Setujui dan teruskan** jika tersedia. Saat status **Siap diunduh**, pilih Excel, CSV atau JSON lalu **Unduh hasil**.

Gunakan **Detail lengkap** untuk menandai bagian halaman, memeriksa anggota KK atau mengganti versi. Aturan, jejak, simulasi dan antrean keluaran tersedia di [Studio alur](http://127.0.0.1:8787/#/alur/studio). Lihat [panduan Docker dan API](docs/workflow/README.md). Akses operator bersama mencakup data sensitif. Gunakan hanya di komputer tepercaya melalui loopback.

Untuk meninjau proyek tanpa menjalankan server, buka [peta kode dan lima diagram Archify](docs/workflow/index.html) atau [kanvas simulasi](docs/workflow/studio.html) sebagai berkas lokal. [Presentasi V.3](docs/workflow/OCR-benchmark-datauji-Eximbank-V.3.pptx) dan [versi PDF](docs/workflow/OCR-benchmark-datauji-Eximbank-V.3.pdf) memisahkan keputusan per dokumen, evaluasi model, pengukuran, dan proyeksi kapasitas.

## Implementasi lokal

**Pembaruan 16 Desember 2026.** [OCR adaptif](docs/agentic-ocr/README.md) tersedia untuk evaluasi lokal. Profil Docker menjalankan mode pendamping lokal. Konfigurasi dasar di luar Docker mempertahankan mode nonaktif kecuali diatur eksplisit. Lihat [perbandingan dengan fondasi awal](docs/agentic-ocr/testing-report.md) dan [panduan mengaktifkan atau memulihkan mode](docs/agentic-ocr/README.md#23-mengaktifkan-di-lingkungan-uji).

DocIntel Lokal mengambil data dari dokumen fisik yang sudah dipindai maupun dari berkas digital, seluruhnya di satu mesin tanpa koneksi internet. Berkas diunggah, setiap halaman dibaca (teks asli bila ada, OCR bila berupa gambar), jenis dokumennya dikenali, nilai pentingnya diambil beserta letaknya di halaman, lalu nilai yang meragukan diserahkan ke petugas untuk dicek sebelum dipakai.

Proyek ini adalah Intelligent Document Processing untuk Indonesia Eximbank: KTP, KK, NPWP, sertifikat, polis, dan dokumen lain yang tidak boleh keluar dari jaringan internal. **Tidak ada chatbot, tanya jawab, RAG, atau pencarian vektor** (lihat [ADR 0001](docs/architecture-decisions/0001-ruang-lingkup-idp.md)).

## Mulai dalam lima menit

Yang dibutuhkan: Windows dengan PowerShell, Python 3.10 atau lebih baru, dan Node.js untuk membangun tampilan web. Kartu grafis NVIDIA tidak wajib; bila ada, OCR bisa dijalankan di sana (lihat [Membaca di kartu grafis](#membaca-di-kartu-grafis)).

**1. Pasang sekali saja** (butuh internet untuk mengunduh paket dan model):

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e '.[dev]'
.\.venv\Scripts\python.exe -m scripts.prepare_models
```

**2. Jalankan** (tidak butuh internet):

```powershell
.\.venv\Scripts\python.exe -m scripts.run_demo
```

Perintah ini menyalakan database lokal, mengisi akun dan dokumen contoh, lalu membuka layanan di `http://127.0.0.1:8000`. Tunggu sampai muncul baris `[3/3]`. Buka alamat lokal langsung tanpa login. Pilihan pada peluncur bawaan Windows tersedia di **Ringkasan** pada bagian **Pengaturan sistem**.

| Pilihan | Isi |
| --- | --- |
| Tempat menyimpan data | **Bawaan** (di folder proyek) atau **PostgreSQL di Docker** (kontainer `docintel-postgres`; nyalakan dulu dengan `docker compose up -d postgres`) |
| Pembaca tulisan pada gambar (OCR) | **PP-OCRv5 mobile** (bawaan), **PP-OCRv6 small**, atau **PP-OCRv6 medium**. Yang berkas modelnya belum ada tidak bisa dipilih. |
| Tempat membaca | **Kartu grafis (GPU)** bila paket `onnxruntime-gpu` terpasang, atau **Prosesor (CPU)** |

Klik **Terapkan dan mulai ulang**. Server memulai ulang sendiri di terminal yang sama dan pilihan itu diingat untuk kali berikutnya. Pengaturan ini hanya bisa diubah dari komputer tempat server berjalan.

## Yang terjadi pada berkas yang diunggah

| Isi berkas | Perlakuan |
| --- | --- |
| KTP | NIK, nama, dan tanggal lahir dibaca. NIK diperiksa formatnya dan dicocokkan dengan tanggal lahir. Hasil yang meragukan masuk pengecekan. |
| KK | Setiap baris anggota keluarga dibaca sebagai pasangan nama dan NIK. |
| Sertifikat | Jenisnya dikenali dari 14 jenis, lalu field khusus jenis itu dibaca. Lihat [Jenis sertifikat](#jenis-sertifikat). |
| Dokumen lain yang tidak dikenali | Disimpan sebagai dokumen umum selama memuat minimal 8 kata yang terbaca, dengan tingkat akses rahasia. Nilai yang dibutuhkan bisa ditandai petugas di gambar halaman; dokumen sejenis berikutnya dibaca di posisi itu. Pengambilan otomatis pasangan label dan nilai serta tabel sedang dikerjakan ([rencana](docs/implementation-plan.md), fase 2). |
| Bundel campuran dalam satu PDF | Setiap halaman dikenali sendiri. Satu halaman KTP atau KK membuat seluruh berkas menjadi data pribadi. |
| Berkas kosong atau tidak terbaca | Ditahan dengan status perlu dicek. |

Dashboard menerima PDF digital atau pindai, JPEG, PNG statis, WebP statis, TIFF satu atau banyak halaman, DOCX dan XLSX. Untuk memeriksa hasil per halaman, buka **Document archive > Preview pages** atau **Arsip dokumen > Pratinjau halaman**. TIFF lama yang sebelumnya terbaca satu halaman perlu diunggah kembali sebagai versi baru.

Teks dan tabel Office dikonversi ke PDF lokal. Jika gambar, tanda tangan, grafik atau tata letak penting, unggah PDF yang diekspor dari aplikasi sumber. Lihat [batas konversi](docs/workflow/README.md#format-dan-pratinjau).

### Mengukur ketepatan pada dokumen Anda sendiri

Dokumen nyata tidak punya kunci jawaban, jadi ketepatannya diukur dari pengecekan petugas. Setiap nilai yang dicek dan disimpan di halaman **Dokumen** menjadi satu contoh. Tombol **Seberapa tepat?** di halaman itu membuka ringkasannya per jenis dokumen, dengan perkiraan hati-hati (batas bawah 95%) dan bukan hanya persentase mentah. Supaya angkanya jujur, petugas perlu mengecek juga sebagian dokumen yang sudah **Siap**, dipilih acak.

## Benchmark baca per jumlah sampel

Untuk pertanyaan "kalau ada n dokumen, berapa lama membacanya, dengan model apa, dan seberapa tepat":

```powershell
.\.venv\Scripts\python.exe -m scripts.benchmark_reading                                    # 60 dokumen buatan berkunci jawaban
.\.venv\Scripts\python.exe -m scripts.benchmark_reading --dir dataset/raw_data_sample_1    # folder pindaian asli, hanya hitungan dan waktu
```

Hasilnya per n (3, 5, 7, 10, 15, 20, 30, ... sampai jumlah dokumen) per model, di `benchmarks/results/reading-*.json`. Untuk folder pindaian asli tidak ada kunci jawaban, jadi yang dilaporkan adalah waktu, kesepakatan antar-pembaca, dan apa yang dilakukan aplikasi. Bila ada kunci jawaban, taruh `kunci-jawaban.csv` (kolom `berkas,nama_data,nilai`) di folder itu. Angka terakhir ada di [Hasil pengukuran](docs/hasil-pengukuran.md).

## Membaca di kartu grafis

OCR berjalan di kartu grafis lewat ONNX Runtime CUDA. Pada 60 dokumen uji, satu dokumen rata-rata selesai dalam 0,5 detik di RTX 3050 4 GB, dibanding 4,7 detik di prosesor, dengan hasil baca yang sama persis ([ADR 0005](docs/architecture-decisions/0005-inferensi-cpu-gpu.md)).

Yang dibutuhkan, dipasang di lingkungan terpisah atau menggantikan `onnxruntime` (keduanya memakai nama modul yang sama, jadi tidak boleh terpasang bersamaan):

```powershell
.\.venv\Scripts\python.exe -m pip uninstall -y onnxruntime
.\.venv\Scripts\python.exe -m pip install onnxruntime-gpu==1.19.0 "nvidia-cudnn-cu12>=9.1,<9.4" "nvidia-cublas-cu12>=12.4,<12.7" "nvidia-cuda-runtime-cu12>=12.4,<12.7" nvidia-cufft-cu12 nvidia-curand-cu12 "nvidia-cuda-nvrtc-cu12>=12.4,<12.7"
```

Lalu pilih **Kartu grafis** di Pengaturan sistem, atau jalankan dengan `--ocr-device gpu`. Batas memori kartu untuk OCR diatur `OCR_GPU_MEMORY_MB` (bawaan 3072, dibagi tiga model OCR).

## Tempat mengunduh model

`python -m scripts.prepare_models` mengunduh semuanya sekaligus. Bila ingin mengunduh sendiri:

| Peran | Model | Sumber | Taruh di |
| --- | --- | --- | --- |
| Membaca gambar (OCR), bawaan | PP-OCRv5 mobile: `PP-OCRv5_mobile_det`, `latin_PP-OCRv5_mobile_rec`, `PP-LCNet_x1_0_textline_ori` | <https://github.com/PaddlePaddle/PaddleOCR> (diunduh otomatis oleh PaddleOCR) | `models/paddleocr/official_models/<nama model>/` |
| Membaca gambar (OCR), generasi baru | PP-OCRv6: `PP-OCRv6_small_det` + `PP-OCRv6_small_rec`, atau `PP-OCRv6_medium_det` + `PP-OCRv6_medium_rec` | `https://paddle-model-ecology.bj.bcebos.com/paddlex/official_inference_model/paddle3.0.0/<nama model>_infer.tar`, lalu ekstrak dan beri nama folder sesuai nama model | `models/paddleocr/official_models/<nama model>/` |
| Percepatan OCR (CPU dan GPU) | `inference.onnx` untuk tiap model OCR di atas | `https://huggingface.co/PaddlePaddle/<nama model>_onnx/resolve/main/inference.onnx` | di dalam folder model yang sama |
| Pembaca halaman sulit (uji, belum di alur ingest) | PaddleOCR-VL-1.5: `PaddleOCR-VL-1.5.gguf` dan `PaddleOCR-VL-1.5-mmproj.gguf` | <https://huggingface.co/PaddlePaddle/PaddleOCR-VL-1.5-GGUF> | `models/vlm/` |
| Server model penglihatan | llama.cpp (`llama-server.exe`) | <https://github.com/ggml-org/llama.cpp/releases> | `bin/llama-cpp/` |

Lisensi dan versi tiap model ada di [Rujukan riset dan model](docs/research-references.md).

## Jenis sertifikat

Sistem mengenali 14 jenis sertifikat yang biasa diperiksa lembaga pembiayaan ekspor. Tiap jenis punya daftar field sendiri.

| Kelompok | Jenis | Contoh field khusus |
| --- | --- | --- |
| Transaksi dan komoditas | Certificate of Origin / SKA | Eksportir, negara asal, negara tujuan, kode HS |
| | Certificate of Analysis | Produk, nomor batch, tanggal sampel, kesimpulan |
| | Inspeksi / kualitas | Komoditas, jumlah, tanggal dan lokasi inspeksi, kapal |
| | Fitosanitari / kesehatan | Komoditas, negara tujuan, nomor kontainer |
| | Fumigasi | Bahan fumigan, dosis, lama paparan, tanggal fumigasi |
| | Asuransi pengiriman | Tertanggung, nilai pertanggungan, kapal, masa berlaku |
| Legalitas dan standar | NIB / Sertifikat Standar | Nama pelaku usaha, kode KBLI, skala usaha |
| | Halal, SNI, ISO, SVLK, RSPO | Pemegang sertifikat, produk atau ruang lingkup, berlaku sampai |
| Agunan dan penjaminan | SHM / SHGB | Jenis hak, pemegang hak, luas tanah, letak tanah |
| | Polis penjaminan LPEI | Tertanggung, nilai penjaminan, pembeli, masa berlaku |

Aturan yang menjaga supaya nilai salah tidak lolos diam-diam:

- **Field wajib yang tidak terbaca** membuat berkas masuk pengecekan.
- **Bentuk nilai diperiksa**: tanggal harus tanggal, nilai uang harus punya mata uang, nomor harus memuat angka.
- **Tanggal yang urutannya janggal** (berakhir sebelum terbit) masuk pengecekan.
- **Nomor dan nilai uang pada pindaian dibaca dua kali.** Bila dua bacaan berbeda, nilai masuk pengecekan.
- **Label yang tidak dikenal** membuat field kosong, bukan terisi dengan tebakan.
- **Sertifikat agunan dan polis penjaminan** otomatis bertingkat akses rahasia.

Daftar field lengkap ada di `GET /api/v1/certificate-schemas`. Skemanya didefinisikan di [app/certificate_schemas.py](app/certificate_schemas.py).

## Halaman web

| Halaman | Isi |
| --- | --- |
| **Proses dokumen** | Unggah, cari, periksa isian dan unduh hasil. |
| **Arsip dokumen** | Pratinjau halaman, penandaan nilai, koreksi lanjutan dan penggantian versi. |
| **Antrean tinjauan** | Antrean pemeriksaan dan pengecekan sampel. |
| **Ringkasan** | Jumlah dokumen, status antrean dan kapasitas pemrosesan. |
| **Studio alur** | Kanvas alur, simulasi, aturan, jejak pemrosesan dan antrean keluaran. |
| **Model dan mutu** | Pemantauan mutu, simulasi dan status model. |

## Batasan yang perlu diketahui

- **Dokumen tanpa skema khusus** dapat menghasilkan teks, pasangan label dan nilai, serta tabel. Periksa kelengkapan dan makna setiap isian sebelum menggunakannya.
- **Ekspor tersedia dalam XLSX, CSV dan JSON.** Di alur Agentic OCR, unduh setelah versi aktif disetujui.
- **Angka kinerja berasal dari laptop RTX 3050 4 GB dan data contoh.** Angka itu belum mewakili server dan dokumen produksi.
- **Dokumen lama tidak diklasifikasi ulang** saat aturan berubah. Unggah ulang berkasnya agar aturan baru berlaku.
- **Berkas DOCX dan XLSX asli tidak disimpan.** Yang disimpan adalah PDF hasil konversinya.
- **Tulisan tangan, stempel, tanda tangan, dan kode QR** belum dibaca.

## Perintah lain

```powershell
$python = '.\.venv\Scripts\python.exe'

& $python -m pytest                                # seluruh tes
& $python -m scripts.benchmark_reading            # benchmark baca per jumlah sampel, semua model
& $python -m scripts.prepare_messy_package        # membuat paket uji dokumen berantakan
& $python -m scripts.evaluate_messy_package       # menilainya
& $python -m scripts.evaluate_certificate_schemas  # menilai 14 jenis sertifikat, digital dan pindaian
& $python -m scripts.compare_ocr_engines          # membandingkan PP-OCRv5 dan PP-OCRv6 pada pindaian yang sama
& $python -m scripts.measure_resources            # mengukur CPU, RAM, memori kartu grafis, dan kecepatan pembaca (matikan server dulu)
& $python -m scripts.prepare_demo_files           # membuat berkas contoh untuk demo
& $python -m scripts.generate_exim_report         # menulis laporan uji (LaTeX) dari hasil pengukuran
npm --prefix web run build                        # membangun ulang tampilan web setelah mengubah web/src
```

## Dokumentasi lanjutan

| Dokumen | Untuk siapa | Isi |
| --- | --- | --- |
| [AGENTS.md](AGENTS.md) | Engineer dan agen kode | Aturan kerja di repo ini, perintah, dan peta folder. |
| [Analisis kesenjangan](docs/architecture-gap-analysis.md) | Engineer dan arsitek | Apa yang sudah ada dan apa yang belum, dibanding sasaran platform IDP. |
| [Rencana implementasi](docs/implementation-plan.md) | Engineer dan PM | Fase kerja dan kemajuannya. |
| [Keputusan arsitektur](docs/architecture-decisions/) | Arsitek | ADR 0001 sampai 0006: ruang lingkup, antrean, web, penyimpanan, CPU/GPU, representasi kanonik. |
| [Rujukan riset dan model](docs/research-references.md) | Engineer dan kepatuhan | Model yang dipakai, lisensinya, dan sumbernya. |
| [Registri model](docs/model-registry.md) | Engineer dan operasional | Model terpasang, ukuran, perangkat, dan pemakaian sumber daya terukur. |
| [Arsitektur](docs/arsitektur.md) | Engineer | Bagian sistem, alur unggah, peta kode. |
| [Benchmark baca per jumlah sampel](docs/benchmark-baca-per-sampel.md) | PM dan evaluator | Waktu dan ketepatan membaca n dokumen untuk tiap model, CPU dan GPU, dengan contoh hasil. |
| [Hasil pengukuran](docs/hasil-pengukuran.md) | Engineer dan evaluator | Semua angka yang sudah diukur dan cara mengulanginya. |
| [Evaluasi document intelligence](docs/evaluasi-dokumen.md) | Engineer dan evaluator | Evaluasi KK 11 level: teks, tabel, isian, anggota, link antartabel, recovery, performa dan risiko, dengan dataset fiktif dan perintah ulang. |
| [Keamanan dan pengelolaan data](docs/keamanan-dan-data.md) | Pemilik sistem dan kepatuhan | Tingkat akses, hak tiap akun, retensi, dan keputusan yang masih terbuka. |
| [Panduan API dan Swagger](docs/panduan-swagger.md) | Engineer integrasi | Menjalankan layanan tanpa skrip demo dan mencoba seluruh endpoint. |
| [Panduan demo](docs/panduan-demo-eximbank.md) | Pembawa demo | Urutan demo dan kalimat kunci. |
| [Sistem desain](DESIGN.md) | Perancang tampilan | Warna, tipografi, dan alasan tiap keputusan visual. |
