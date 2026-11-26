# DocIntel Lokal

DocIntel Lokal membaca dokumen internal berbahasa Indonesia dan menjawab pertanyaan tentang isinya, seluruhnya di satu mesin tanpa koneksi internet. Anda mengunggah berkas, lalu bertanya lewat halaman chat. Setiap jawaban menyertakan halaman sumbernya, dan sistem menolak menjawab bila buktinya tidak ada di dokumen.

Sistem ini dibuat sebagai demo untuk dokumen rahasia perbankan: KTP, KK, sertifikat, kebijakan, SOP, dan berkas lain yang tidak boleh keluar dari jaringan internal.

## Mulai dalam lima menit

Yang dibutuhkan: Windows dengan PowerShell, Python 3.10 atau lebih baru, dan Node.js untuk membangun tampilan web. GPU NVIDIA 4 GB dipakai bila ada; tanpa GPU, pakai `--no-llm`.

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

Perintah ini menyalakan database lokal, mengisi akun dan dokumen contoh, memuat model Qwen3-4B ke GPU, lalu membuka layanan di `http://127.0.0.1:8000`. Tunggu sampai muncul baris `[4/4]`.

**3. Masuk** dengan salah satu akun demo. Sandinya `EximDemo2026!`.

| Akun | Untuk siapa | Halaman |
| --- | --- | --- |
| `klien-demo` | Petugas yang mengunggah dan bertanya | Dokumen, Chat |
| `reviewer-demo` | Petugas yang memeriksa hasil baca KTP dan KK | Dokumen, Chat |
| `evaluator-admin` | Tim yang membandingkan model dan menghitung kapasitas | Dokumen, Chat, Evaluasi, Sizing |

Pilihan saat menjalankan:

| Perintah | Kegunaan |
| --- | --- |
| `-m scripts.run_demo --no-llm` | Tanpa GPU. Jawaban diambil langsung dari kalimat dokumen. |
| `-m scripts.run_demo --model Qwen3-1.7B-Q4_K_M.gguf` | Memakai model yang lebih kecil. |
| `-m scripts.run_demo --check-only` | Menyiapkan database dan dokumen contoh, lalu keluar. |
| `-m scripts.run_demo --database-url "postgresql+psycopg://postgres:postgres_owner_password@127.0.0.1:5432/docintel"` | Memakai PostgreSQL + pgvector yang sudah berjalan, misalnya kontainer dari `docker compose up -d postgres`, alih-alih database bawaan skrip. |

Bila terminal ditutup paksa, `llama-server.exe` bisa tertinggal dan menahan memori GPU. Periksa dengan `Get-Process llama-server` dan hentikan dengan `Stop-Process -Name llama-server` sebelum menjalankan ulang.

## Mencoba dengan dokumen Anda sendiri

Anda tidak terikat pada dokumen contoh. Unggah berkas apa pun, lalu tanyakan isinya.

1. Buka halaman **Tanya Jawab RAG**.
2. Klik tombol **+** di kotak pertanyaan dan pilih satu atau beberapa berkas. Format yang diterima: PDF, PNG, JPEG, DOCX, dan XLSX.
3. Tunggu kartu berkas berubah menjadi **Siap ditanya**. Dokumen teks satu halaman siap dalam sekitar satu detik; halaman pindaian butuh beberapa detik karena dibaca dengan OCR.
4. Tulis pertanyaan dan tekan Enter. Jawaban muncul kata demi kata.
5. Klik chip **Sumber** di bawah jawaban untuk melihat halaman aslinya.

Klik **Tanya dokumen ini saja** pada kartu berkas bila ingin membatasi pertanyaan ke satu dokumen.

### Memilih model

Di kotak pertanyaan ada dua pilihan:

- **Model** menentukan model bahasa yang menjawab. Daftarnya diambil dari berkas `.gguf` di folder `models/llm`, jadi model baru muncul begitu berkasnya ditaruh di sana. Mengganti model butuh 1 sampai 6 detik pada pertanyaan pertama setelah diganti, dan berlaku untuk semua pengguna karena kartu grafis 4 GB hanya memuat satu model.
- **OCR** menunjukkan mesin pembaca gambar yang dipakai untuk berkas unggahan. Saat ini hanya PP-OCRv5 mobile yang terpasang. Pilihan lain tampil sebagai "belum diunduh" dan belum bisa dipilih.

### Tempat mengunduh model

`python -m scripts.prepare_models` mengunduh semuanya sekaligus. Bila ingin mengunduh sendiri:

| Peran | Model | Sumber | Taruh di |
| --- | --- | --- | --- |
| Menjawab | Qwen3-4B-Q4_K_M.gguf | <https://huggingface.co/Qwen/Qwen3-4B-GGUF> | `models/llm/` |
| Menjawab (kecil) | Qwen3-1.7B-Q4_K_M.gguf | <https://huggingface.co/ggml-org/Qwen3-1.7B-GGUF> | `models/llm/` |
| Server model | llama.cpp (`llama-server.exe`) | <https://github.com/ggml-org/llama.cpp/releases> | `bin/llama-cpp/` |
| Mencari (embedding) | multilingual-e5-small | <https://huggingface.co/intfloat/multilingual-e5-small> | `models/multilingual-e5-small/` |
| Membaca gambar (OCR) | PP-OCRv5 mobile: deteksi, pengenalan Latin, orientasi baris | <https://github.com/PaddlePaddle/PaddleOCR> (diunduh otomatis oleh PaddleOCR) | `models/paddleocr/official_models/` |

### Angka yang tampil di chat

Di bawah setiap jawaban:

| Tulisan di layar | Artinya |
| --- | --- |
| Mencari dokumen | Berapa lama sistem mencari bagian dokumen yang berkaitan dengan pertanyaan Anda. |
| Dibaca ... potongan dokumen | Berapa bagian dokumen yang diserahkan ke model untuk dibaca. |
| Mulai menjawab | Berapa lama Anda menunggu sampai kata pertama muncul. |
| Model membaca ... token, menulis ... token | Seberapa panjang teks yang dibaca dan ditulis model. |
| Menulis ... token per detik | Seberapa cepat model menulis. |
| Selesai dalam | Berapa lama dari pertanyaan dikirim sampai jawaban lengkap. |
| Model | Nama model yang menjawab. |

Token adalah potongan kata. Satu kata biasanya terdiri dari 1 sampai 3 token.

Di bagian atas halaman ada ringkasan untuk seluruh percakapan:

| Tulisan di layar | Artinya |
| --- | --- |
| Biasanya selesai dalam | Waktu jawab yang paling umum. Separuh jawaban lebih cepat dari ini, separuh lebih lambat. |
| Paling lambat sekitar | Dari 20 jawaban, 19 selesai dalam waktu ini atau lebih cepat. Angka ini menunjukkan pengalaman terburuk yang wajar terjadi. |
| Mulai menjawab setelah | Rata-rata waktu tunggu sampai kata pertama muncul. |
| Mencari dokumen | Rata-rata waktu pencarian. |
| Kecepatan menulis | Rata-rata kecepatan model menulis. |
| Terjawab / tanpa bukti | Berapa pertanyaan yang dijawab, dan berapa yang ditolak karena dokumen tidak memuat jawabannya. |

Pada kartu berkas tampil jenis dokumen, siapa yang boleh mengaksesnya, jumlah halaman, berapa halaman yang berupa pindaian atau foto, waktu membaca isinya, dan berapa lama sampai berkas siap ditanya.

Pertanyaan pertama setelah server menyala lebih lambat (15 sampai 31 detik pada laptop uji) karena model pencarian baru dimuat ke memori.

### Yang terjadi pada berkas yang diunggah

| Isi berkas | Perlakuan |
| --- | --- |
| KTP | NIK, nama, dan tanggal lahir dibaca. Hasil yang meragukan masuk review. |
| KK | Setiap baris anggota keluarga dibaca sebagai pasangan nama dan NIK. |
| Sertifikat | Nomor, jenis, penerbit, dan tanggal dibaca. Isinya juga bisa ditanya. |
| Kebijakan, SOP, perjanjian | Isinya bisa ditanya. |
| Dokumen lain yang tidak dikenali | Tetap bisa ditanya, selama memuat minimal 8 kata yang terbaca. Tingkat aksesnya rahasia. |
| Bundel campuran dalam satu PDF | Setiap halaman dikenali sendiri. Satu halaman KTP atau KK membuat seluruh berkas menjadi data pribadi. |
| Berkas kosong atau tidak terbaca | Ditahan dengan status perlu review dan tidak bisa ditanya. |

Dokumen berstatus **Perlu review** baru bisa ditanya setelah petugas memeriksanya di halaman Dokumen & OCR.

## Empat halaman

| Halaman | Isi |
| --- | --- |
| **Dokumen & OCR** | Daftar berkas, hasil baca per field, potongan gambar sumber, dan meja review. |
| **Tanya Jawab RAG** | Chat dengan unggah berkas, kutipan halaman, dan angka kinerja. |
| **Evaluasi Model** | Membandingkan Qwen3-1.7B dan Qwen3-4B pada soal yang sama, dengan penilaian otomatis dan manual. |
| **Benchmark & Sizing** | Hasil uji kapasitas dan kalkulator kebutuhan server GPU. |

## Batasan yang perlu diketahui

- **Chat tidak mengingat pertanyaan sebelumnya.** Setiap pertanyaan dijawab mandiri dari dokumen. Riwayat di layar hilang saat pindah halaman.
- **Jawaban tampil sebelum pemeriksaan bukti selesai.** Bila pemeriksaan gagal, teksnya ditarik dan diganti "Bukti tidak cukup".
- **Angka kinerja berasal dari laptop RTX 3050 4 GB dan data contoh.** Angka itu belum mewakili server dan dokumen produksi.
- **Dokumen lama tidak diklasifikasi ulang** saat aturan berubah. Unggah ulang berkasnya agar aturan baru berlaku.
- **Berkas DOCX dan XLSX asli tidak disimpan.** Yang disimpan adalah PDF hasil konversinya.
- **Email, ZIP, dan gambar di dalam DOCX belum didukung.**

## Perintah lain

```powershell
$python = '.\.venv\Scripts\python.exe'

& $python -m pytest -o addopts= -p no:dash        # seluruh tes
& $python -m scripts.prepare_messy_package        # membuat paket uji dokumen berantakan
& $python -m scripts.evaluate_messy_package       # menilainya, sekitar 10 menit di CPU
npm --prefix web run build                        # membangun ulang tampilan web setelah mengubah web/src
```

Perintah benchmark lengkap ada di [Hasil pengukuran](docs/hasil-pengukuran.md).

## Dokumentasi lanjutan

| Dokumen | Untuk siapa | Isi |
| --- | --- | --- |
| [Arsitektur](docs/arsitektur.md) | Engineer | Bagian sistem, alur unggah dan tanya jawab, peta kode, siklus evaluasi, rujukan penelitian. |
| [Hasil pengukuran](docs/hasil-pengukuran.md) | Engineer dan evaluator | Semua angka yang sudah diukur dan cara mengulanginya. |
| [Keamanan dan pengelolaan data](docs/keamanan-dan-data.md) | Pemilik sistem dan kepatuhan | Tingkat akses, hak tiap akun, retensi, dan keputusan yang masih terbuka. |
| [Panduan API dan Swagger](docs/panduan-swagger.md) | Engineer integrasi | Menjalankan layanan tanpa skrip demo dan mencoba seluruh endpoint. |
| [Laporan sizing](docs/report/laporan-sizing-dan-scaleup.pdf) | Perencana infrastruktur | Perhitungan kapasitas untuk GPU kelas server. |
| [Sistem desain](DESIGN.md) | Perancang tampilan | Warna, tipografi, dan alasan tiap keputusan visual. |
