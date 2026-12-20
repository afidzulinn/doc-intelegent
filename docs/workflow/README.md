# DocIntel Lokal dalam Docker

Pilih langkah awal untuk [Windows](../instalasi-windows.md), [Linux](../instalasi-linux.md) atau [macOS](../instalasi-macos.md). Untuk pemasangan CPU tanpa internet, gunakan [petunjuk paket luring](../instalasi-luring.md).

Untuk server dan PC NVIDIA, ikuti [instalasi GPU](../instalasi-gpu.md) atau [panduan PDF](../panduan/instalasi-gpu.pdf). Gunakan `setup-gpu` saat GPU wajib tersedia. Gunakan `start` dalam mode `auto` jika OCR boleh berpindah ke CPU.

[Ekstraksi terstruktur dengan Qwen3-VL](../qwen-vl.md) menambahkan isian berbukti dan kolom PostgreSQL per jenis. Untuk versi baru, Docker mewajibkan persetujuan petugas secara bawaan.

Baca [panduan operator](../panduan/panduan-docintel.pdf) bersama [PDF latihan](../panduan/latihan-docintel.pdf). Halaman 14 menjelaskan cara memisahkan ruang latihan dari data dan aturan layanan utama.

Gunakan [aplikasi lokal](http://127.0.0.1:8787/#/alur) untuk mengolah dokumen. [Kanvas luring](studio.html) menjalankan simulasi. [Peta kode](index.html), [PowerPoint V.3](OCR-benchmark-datauji-Eximbank-V.3.pptx) dan [PDF V.3](OCR-benchmark-datauji-Eximbank-V.3.pdf) mendokumentasikan fondasi dan pengukuran sebelumnya.

## 1. Menjalankan aplikasi

Jika menerima arsip `docintel-local.zip`, ekstrak seluruh isinya, buka folder `docintel-local` yang berisi `MULAI.txt`, lalu jalankan perintah di bawah. Paket ini berisi sumber untuk membangun aplikasi dan materi pendamping. Siapkan model dan image secara terpisah. Untuk membuat arsip dari repositori lengkap, jalankan `python -m scripts.build_workflow_atlas` lalu `python -m scripts.package_local`.

Jalankan perintah dari akar repositori di PowerShell, Terminal macOS atau shell Linux. Docker perlu menjalankan kontainer Linux dan menyediakan Docker Compose dengan opsi `--wait`. Gunakan Docker Desktop di Windows dan macOS, atau Docker Engine dan Compose di Linux. Python, Node dan PostgreSQL host tidak diperlukan. Profil standar menggunakan ONNX Runtime untuk PP-OCRv5 mobile. Build frontend memakai arsitektur mesin pembangun.

Pada instalasi baru yang masih terhubung ke internet, siapkan bobot sebelum menjalankan layanan. Jika folder `models/` sudah berisi model yang Anda kelola sendiri, periksa kecocokan lokasi dan lewati langkah ini. Pengunduh berhenti jika ada berkas dengan checksum berbeda.

```sh
docker compose -f compose.local.yaml run --rm --no-deps models
docker compose -f compose.local.yaml run --rm --no-deps qwen-models
```

Mulai aplikasi dengan **`.\start.cmd auto`** di Windows, **`sh ./start.sh auto`** di Linux atau **`sh ./start.sh cpu`** di macOS. Peluncur menunggu layanan siap. Qwen3-VL di semua sistem memakai CPU.

Buka [Proses dokumen](http://127.0.0.1:8787/#/alur) langsung tanpa formulir masuk. Aplikasi memakai sesi operator lokal untuk membuka, mengunggah dan meninjau dokumen. Operator ini dapat membaca data sensitif dan mengubah aturan. Akses API tetap diperiksa per izin dan tenant.

### Bahasa dashboard

Tampilan awal menggunakan bahasa Indonesia jika pengguna belum memilih bahasa. Pilih **EN** atau **ID** di bagian bawah navigasi kiri. Di ponsel, pilihan **EN / ID** berada di samping tombol menu. Pada kanvas layar penuh dan studio luring, pilihan bahasa ada di bilah atas.

Browser menyimpan pilihan per alamat aplikasi. Bahasa bisa diubah tanpa memuat ulang halaman. Perubahan ini hanya berlaku untuk antarmuka, tanggal dan angka yang ditampilkan. Bahasa dokumen, hasil OCR, isian petugas, tujuan antrean dan kunci JSON tetap sama.

| English | Bahasa Indonesia |
| --- | --- |
| Process documents | Proses dokumen |
| Document archive | Arsip dokumen |
| Workflow studio | Studio alur |
| Process files | Proses berkas |
| Rules | Aturan |
| Documents | Dokumen |
| Output | Keluaran |
| View trace and evidence | Periksa jejak dan bukti |
| Supported formats | Format yang didukung |
| Preview pages | Pratinjau halaman |
| Previous page / Next page | Halaman sebelumnya / Halaman berikutnya |
| Approve and forward | Setujui dan teruskan |

**Gunakan hanya di komputer tepercaya.** Pengguna dan proses di mesin ini dapat memperoleh akses setara operator. Semua tindakan antarmuka menggunakan identitas bersama. Pertahankan binding 127.0.0.1. Untuk layanan bersama, perlukan identitas per orang melalui SSO atau gerbang internal dan nonaktifkan penerbitan sesi lokal. Jangan meneruskan port melalui proksi publik. Volume lama dipertahankan, instalasi baru dimulai tanpa dokumen demo.

| Pemeriksaan | Yang perlu dilihat |
| --- | --- |
| [Status aplikasi](http://127.0.0.1:8787/health) | `offline_mode` aktif |
| [Kesiapan database dan model](http://127.0.0.1:8787/ready) | `status` bernilai `ok`, `worker_status` bernilai `ready`, `ocr_files` bernilai `present` dan `device` menunjukkan `gpu` atau `cpu`. |
| `docker compose -f compose.local.yaml ps` | Layanan `db`, `api` dan `worker` berstatus `healthy` |
| Dokumen hasil pindai | Uji dengan berkas sintetis. Pemeriksaan berkas model hanya memeriksa keberadaannya. |

Tanpa bobot, pengguna masih bisa membuka kanvas dan memproses PDF digital yang teksnya memadai. Jika `ocr_files` bernilai `missing`, siapkan bobot sebelum mengunggah halaman yang perlu OCR. Tiga folder yang diperlukan berada di `models/paddleocr/official_models/` dan berisi `inference.onnx` serta `inference.yml`.

- `PP-OCRv5_mobile_det`
- `latin_PP-OCRv5_mobile_rec`
- `PP-LCNet_x1_0_textline_ori`

`deploy/prepare_onnx.py` mengambil versi tetap dari repositori publik PaddlePaddle dan memverifikasi SHA-256 setiap berkas. Layanan persiapan hanya dijalankan secara eksplisit. API dan worker memasang model sebagai volume baca saja. Bila folder dibuat oleh Docker sebagai root di Linux, pastikan pengelola lokal memiliki hak yang sesuai untuk memperbarui model.

## 2. Mengoperasikan layanan

### Pemilihan GPU dan CPU

| Kebutuhan | Windows PowerShell | Linux dan macOS |
| --- | --- | --- |
| Otomatis, termasuk setelah perubahan kode | `.\start.cmd` | `sh ./start.sh` |
| Otomatis memakai image yang sudah disiapkan | `.\start.cmd auto --offline` | `sh ./start.sh auto --offline` |
| CPU tanpa pemeriksaan GPU | `.\start.cmd cpu` | `sh ./start.sh cpu` |
| Wajib GPU, laporkan kesalahan bila tidak tersedia | `.\start.cmd gpu` | `sh ./start.sh gpu` |

Pada mode otomatis, peluncur memulai database dan API lalu meminta satu perangkat NVIDIA ke Docker. Pemeriksaan ringan menggunakan image CPU tanpa volume dan tanpa jaringan. Bila driver CUDA mendeteksi perangkat, peluncur menambahkan `compose.gpu.yaml`. Hanya worker OCR yang memakai image GPU. Worker menguji deteksi dan pengenalan teks pada gambar sintetis di memori sebelum mengambil pekerjaan. Bila pemeriksaan, build atau inisialisasi GPU gagal, peluncur otomatis menjalankan worker CPU untuk antrean dan volume yang sama.

Gunakan [Docker Desktop dengan WSL 2 di Windows](https://docs.docker.com/desktop/features/gpu/) atau [Docker yang dikonfigurasi untuk NVIDIA di Linux](https://docs.docker.com/compose/how-tos/gpu-support/). Jalur GPU ini ditujukan untuk kontainer Linux x86-64 dengan NVIDIA dan [ONNX Runtime CUDA](https://onnxruntime.ai/docs/execution-providers/CUDA-ExecutionProvider.html). Image GPU memasang `onnxruntime-gpu` beserta CUDA 12 dan cuDNN 9. Image CPU memasang `onnxruntime`. Mesin ARM, macOS, Intel atau AMD tanpa CUDA yang kompatibel memakai CPU. Unduhan pustaka GPU saat build pertama bisa mencapai beberapa GB.

Periksa [status worker](http://127.0.0.1:8787/ready). `device_mode` menunjukkan pilihan saat mulai, `device` dan `precision` menunjukkan konfigurasi worker. Selama worker belum melapor atau laporannya kedaluwarsa, `worker_status` bernilai `unavailable` dan `device` bernilai `null`. Status API dan database diperiksa secara terpisah.

| Nilai `fallback_reason` | Arti dan tindakan |
| --- | --- |
| `null` | Perangkat yang dipilih tersedia. |
| `gpu_unavailable` | Docker tidak dapat menjalankan pemeriksaan CUDA atau driver tidak menemukan perangkat yang kompatibel. Periksa dengan `docker compose -f compose.local.yaml -f compose.gpu.yaml run --rm -T --no-deps --pull never gpu-check`. |
| `gpu_start_failed` | Periksa build image GPU, ketersediaan image dalam mode luring, berkas model dan inisialisasi CUDA. Mode `gpu` dapat digunakan untuk diagnosis. |

Saat memori GPU tidak cukup untuk suatu halaman, OCR mencoba ulang halaman itu di CPU. `gpu_fallback_pages` menghitung percobaan ulang sejak worker dimulai. Jika perangkat berubah atau driver terputus, jalankan kembali peluncur agar Docker memeriksa ulang. Perintah langsung `docker compose -f compose.local.yaml up -d --build --wait` menjalankan profil CPU. Perintah `start` menggunakan kembali konfigurasi kontainer sebelumnya.

### Hentikan dan mulai kembali

Untuk profil Qwen, jalankan `docker compose -f compose.local.yaml -f compose.qwen.yaml stop` lalu gunakan peluncur agar semua layanan kembali aktif. Perintah di bawah berlaku untuk profil dasar.

```sh
docker compose -f compose.local.yaml stop
docker compose -f compose.local.yaml start
```

Perintah `docker compose -f compose.local.yaml down` menghentikan dan melepas kontainer sambil mempertahankan volume. Jalankan kembali dengan peluncur otomatis. Hindari `down -v` karena opsi itu menghapus database, dokumen dan kunci.

Untuk mesin tanpa internet, siapkan image di mesin terhubung dengan arsitektur target yang sama. Salin repositori, folder model terverifikasi dan arsip image melalui media yang diizinkan. Jangan memindahkan data operasional atau kredensial untuk membuat instalasi baru.

```sh
docker compose -f compose.local.yaml build api
docker pull postgres:16
docker image save -o docintel-images.tar docintel-local:cpu postgres:16
```

Jika tujuan mendukung NVIDIA, siapkan juga image GPU pada mesin pembangun Linux x86-64. Sertakan image CPU agar perpindahan perangkat tetap berfungsi saat luring.

```sh
docker compose -f compose.local.yaml -f compose.gpu.yaml build worker
docker image save -o docintel-images-gpu.tar docintel-local:cpu docintel-local:gpu postgres:16
```

Untuk profil Qwen, ikuti [pemindahan empat image dan model ke server luring](../instalasi-gpu.md#6-instalasi-tanpa-internet). Kedua arsip di atas hanya mencakup OCR, API dan database.

Di mesin tujuan, muat arsip yang dipilih dengan `docker image load -i docintel-images.tar` atau `docker image load -i docintel-images-gpu.tar`, lalu jalankan peluncur dengan `auto --offline`. Opsi ini mencegah build dan pengunduhan image.

Variabel opsional berikut dapat ditetapkan di lingkungan shell atau berkas konfigurasi Compose lokal yang tidak masuk Git. Terapkan perubahan dengan menjalankan kembali peluncur.

| Variabel | Bawaan | Pengaruh |
| --- | --- | --- |
| `DOCINTEL_PORT` | `8787` | Port pada 127.0.0.1. Ubah jika sudah digunakan. |
| `DOCINTEL_REQUIRE_REVIEW` | `true` | Wajib tinjau untuk dokumen baru. Bila Qwen aktif, persetujuan wajib meskipun opsi ini diubah. |
| `DOCINTEL_QWEN_TIMEOUT` | `90` | Batas detik untuk pemanggilan Qwen dalam satu dokumen. |
| `DOCINTEL_QWEN_MAX_PAGES` | `3` | Jumlah halaman awal yang boleh dianalisis Qwen. OCR dasar tetap membaca semua halaman. |
| `DOCINTEL_ENGINE` | `ppocrv5_mobile` | Pilih mesin yang bobotnya sudah disiapkan. |
| `DOCINTEL_AGENTIC` | `true` | Mengaktifkan pemeriksaan OCR adaptif. Nilai `false` menonaktifkan pemeriksaan ini dan mempertahankan orkestrasi aturan. |
| `DOCINTEL_MODE` | `assisted` | Pendamping verifikasi. Gunakan `shadow` untuk pembandingan tanpa menerapkan keputusan adaptif. |
| `DOCINTEL_RUNTIME` | `onnxruntime` | Pilihan `paddle` memerlukan build ulang dan artefak Paddle, belum diuji dalam profil ini. |
| `DOCINTEL_IMAGE` | `docintel-local:cpu` | Tag image API dan worker CPU. |
| `DOCINTEL_GPU_IMAGE` | `docintel-local:gpu` | Tag terpisah untuk worker NVIDIA. |
| `DOCINTEL_GPU_MEMORY_MB` | `3072` | Batas alokasi arena CUDA per sesi model dalam MiB. Pemakaian total worker dapat lebih besar. |

## 3. Menjalankan Agentic OCR

Untuk pekerjaan harian, buka **Proses dokumen**, pilih berkas atau cari namanya di daftar, cocokkan isian dengan sumber dan unduh versi siap. [Panduan pemeriksaan](../agentic-ocr/alur-dokumen-umum.md) menjelaskan koreksi dan persetujuan.

Untuk mengelola aturan dan melihat jalur teknis, buka [Studio alur](http://127.0.0.1:8787/#/alur/studio) di bagian **Lanjutan**. Jika dokumen sudah dipilih, tombol **Studio alur** di halaman hasil mempertahankan pilihan tersebut.

1. Buka **Proses berkas** lalu **Aturan**. Pilih jenis dokumen. Tetapkan label wajib, jumlah kata minimum, skor minimum isian, kewajiban tinjauan, unit penerima dan kode antrean. Gunakan nama label dan nama unit tanpa mengisi data nasabah. Simpan aturan sebelum mengunggah. Versi yang sudah diproses mempertahankan aturan saat evaluasi.
2. Pilih **Dokumen** lalu **Unggah dan proses**. Buka **Format yang didukung** untuk melihat jenis berkas. Satu berkas mewakili satu dokumen logis. Pisahkan berkas yang menggabungkan beberapa dokumen. Pilih berkas yang sudah diproses untuk menampilkan jalur aktual dan jumlah hasil per halaman.
3. Pilih **Periksa jejak dan bukti**. Tinjau nilai, tabel dan teks per halaman sesuai izin. **Lihat bukti di Dokumen** membuka halaman bukti untuk dokumen terpilih. Perbaiki nilai berdasarkan sumber. Kembali ke **Agentic OCR** untuk melihat keputusan terbaru.
4. Untuk hasil tertahan, selesaikan syarat yang masih kurang. Jika tersedia, konfirmasikan pemeriksaan dan pilih **Setujui dan teruskan**. Hasil yang ditolak, jenis yang berubah, halaman tanpa bacaan, gambar yang masih belum terbaca dan label wajib yang hilang memerlukan versi baru yang bisa diperiksa. Koreksi atas hasil yang pernah disetujui menahannya kembali.
5. Buka **Keluaran**. Pilih versi siap untuk mengunduh JSON, CSV atau XLSX. Panel menampilkan 100 rujukan terkini. Berkas lama tanpa jejak orkestrator dapat dibuka di **Arsip dokumen**. Unggah versi baru untuk mengevaluasinya dengan aturan baru.

![Kanvas Agentic OCR setelah persetujuan dokumen sintetis tiga halaman](agentic-ocr.png)

Contoh di atas memperlihatkan tiga jalur pada dokumen uji sintetis. Halaman pertama memakai teks asli, halaman kedua memerlukan OCR, dan halaman ketiga memadukan teks asli dengan OCR. Angka pada tampilan menggambarkan berkas uji tersebut.

### Apa yang dilakukan agen

| Tahap | Keputusan dan batas |
| --- | --- |
| 1. Orkestrator | Menjalankan pembaca, klasifikasi berbasis isi, ekstraksi, pemeriksaan dan penyerahan untuk satu versi. Pembacaan awal dibutuhkan agar jenis dokumen dapat dikenali. |
| 2. Ekstraksi | Utamakan lapisan teks PDF yang layak. Untuk gambar, jalankan PP-OCRv5 mobile lokal melalui ONNX Runtime dengan perangkat yang dipilih saat mulai. Tata letak memakai posisi kata pada kedua jalur. Tabel dan pasangan label dengan nilai dapat muncul bersamaan dengan isian skema. |
| 3. Validasi | Cek skema, bukti dan aturan. Skor minimum berlaku pada isian berisi nilai dan baris anggota. Jika skor dipersyaratkan tetapi tidak ada, serahkan ke petugas. Skor bukan jaminan probabilitas benar. |
| 4. Pengayaan | Ambil tim dan antrean dari konfigurasi tenant dan jenis dokumen. Tim tanpa konfigurasi berstatus `not_configured`. Metadata ini terpisah dari nilai dokumen. |
| 5. Aksi sistem | Hasil yang lolos otomatis atau disetujui petugas masuk antrean PostgreSQL lokal. Sistem tujuan dapat mengambil hasil melalui API. Aplikasi tidak mengirim data ke layanan eksternal. |

Untuk PDF berisi teks asli dan gambar pada satu halaman, OpenCV memeriksa pola komponen di luar kotak teks asli. Bila terdeteksi, pembaca menggabungkan teks asli dengan hasil OCR area gambar dalam koordinat bukti yang sama. Kasus ini masuk tinjauan selama belum ada kalibrasi pada data operasional. Huruf kecil, dekorasi, tulisan tangan, bayangan dan tabel kompleks tetap dapat menimbulkan kesalahan. Gunakan sampel berlabel terpisah untuk mengukur kelengkapan isian, kesalahan yang lolos otomatis, proporsi tinjauan dan latensi per jalur.

OCR adaptif memakai LangGraph lokal dengan batas percobaan. Mode `assisted` dapat membantu membaca ulang area NIK yang memenuhi syarat. Petugas mengonfirmasi kandidat. Agen lain menjalankan fungsi pembacaan, klasifikasi dan aturan lokal. Aplikasi tidak memerlukan API AI eksternal.

### API sistem internal

Gunakan token berizin dan ambil antrean dengan `GET /api/v1/workflow/outbox?queue=operasi&limit=50&offset=0`. Gunakan kode antrean konfigurasi Anda. Dapatkan keputusan melalui `GET /api/v1/documents/{document_id}/workflow`. Ambil hasil melalui `GET /api/v1/documents/{document_id}/export?version_id={version_id}&format=json`. Kode 409 berarti status atau versi perlu diperiksa kembali. Gunakan `version_id` untuk menghindari pemrosesan ganda dan periksa ulang status setelah koreksi. Antrean menampilkan kondisi terkini. Sistem penerima bertanggung jawab atas pencabutan hasil yang telanjur disalin.

Aturan tersedia melalui `GET /api/v1/workflow/rules/{kind}`. Saat menyimpan dengan `PUT`, kirim `?expected_revision=` beserta nomor revisi yang dibaca. Kanvas melakukannya secara otomatis untuk mencegah penimpaan perubahan dari tab lain.

### Format dan pratinjau

Kanvas, jejak dokumen, unggah massal, dan penggantian versi memakai pilihan berkas yang sama. API memeriksa isi berkas saat menerima unggahan.

| Format | Cara baca | Hal yang perlu diperiksa |
| --- | --- | --- |
| PDF | Teks digital, OCR atau keduanya per halaman | Periksa halaman yang menggabungkan teks digital dengan hasil pindai. |
| TIFF, TIF | OCR setiap halaman sesuai urutan | Buka kembali berkas lama yang hanya terbaca satu halaman dengan **Replace Version**. |
| JPG, JPEG, PNG, WebP | OCR satu gambar | Gunakan gambar statis. Untuk beberapa halaman, gunakan PDF atau TIFF. |
| DOCX | Konversi paragraf dan tabel isi utama menjadi PDF | Maksimal 6.000 blok paragraf dan tabel. |
| XLSX | Konversi teks dan nilai sel menjadi tabel PDF | Simpan hasil perhitungan rumus lebih dahulu. Batas teks satu sel adalah 400 karakter. |

Batas bawaan unggahan adalah 25 MiB. PDF hasil konversi juga diperiksa. PDF dan TIFF dibatasi 50 halaman. Lebar dan tinggi gambar per halaman harus berada di antara 16 dan 8.000 piksel. Untuk TIFF, perkiraan kebutuhan memori semua halaman dalam format BGR juga diperiksa terhadap anggaran memori worker.

Tabel Word dan lembar Excel dibatasi 2.000 baris berisi data dan 12 kolom. Jika batas terlampaui, bagi tabel atau unggah hasil ekspor PDF. Model tidak menghitung ulang rumus. PDF hasil konversi menggantikan berkas Office asli di penyimpanan terenkripsi. Untuk gambar tersemat, tanda tangan, bagan, format angka khusus atau tata letak asli, gunakan PDF dari aplikasi sumber.

Di halaman **Documents**, pilih dokumen lalu **Preview pages**. Gunakan tombol panah atau daftar halaman. Pratinjau meminta versi yang dipilih. Bila versi aktif berubah, tutup pratinjau dan muat ulang dokumen. Potongan bukti suatu nilai tetap terikat ke halaman sumbernya.

Pada Docker QA terpisah di port 18787, jalankan `python web/scripts/check_formats.py` untuk menguji tujuh format, navigasi halaman, dan penanganan berkas rusak. Skrip memerlukan Playwright, Chrome atau Chromium, Pillow dan PyMuPDF. Pengujian ini menambah dokumen sintetis ke antrean QA dan tidak mengukur akurasi operasional.

### Simulasi

Pilih **Simulasi** untuk mencoba PDF digital, gambar atau PDF campuran. Ubah kondisi model dan hasil validasi, lalu pilih **Uji alur**. Seret kartu untuk menata diagram, tambahkan tahap opsional, atau sambungkan kembali jalur yang terputus. Draf dan unduhan rancangan JSON hanya memuat tata letak beserta sambungan. Pekerjaan asli mengikuti aturan server. Perubahan draf tidak menerbitkan kode ke worker.

## 4. Batas penerapan dan pemulihan

- PostgreSQL berkomunikasi melalui soket Unix bersama. Database dan worker tidak memiliki jaringan TCP eksternal. API memublikasikan satu port pada loopback. Penjaga jaringan lokal tetap aktif. Untuk jaringan terisolasi, terapkan juga pembatasan keluar di tingkat host.
- Volume `pg_data` menyimpan PostgreSQL, `pg_key` menyimpan sandi database, dan `app_data` menyimpan vault terenkripsi, kunci Fernet, rahasia JWT serta sandi awal. `pg_socket` hanya untuk komunikasi. Cadangkan tiga volume persisten secara konsisten dan lindungi kunci secara terpisah. Hilangnya kunci dapat membuat dokumen tidak terbaca. Uji pemulihan pada salinan terisolasi.
- Konfigurasi ini untuk evaluasi lokal. Pengelola Docker memiliki akses ke volume. Untuk penggunaan bank, pindahkan rahasia ke pengelola kunci, pisahkan hak administrasi, batasi akses Docker dan tinjau log serta kebijakan cadangan. Akses pengelolaan skema dan antrean masih memakai peran pemilik sesuai fondasi aplikasi.
- Satu worker membaca satu pekerjaan pada satu waktu. Ukur p95 antrean, waktu baca, memori puncak, penolakan dan salah lolos sebelum menambah proses. Angka proyeksi di V.3 tidak digunakan sebagai jaminan kapasitas Docker.

## 5. Pemeriksaan untuk pengembang

Untuk menguji jalur sungguhan di instalasi **uji**, jalankan `docker compose -f compose.local.yaml exec -T api python -m deploy.check_stack`. Perintah ini menggunakan sandi awal dan **menambah** PDF digital serta PNG sintetis ke penyimpanan lokal jika bobot tersedia. Di instalasi baru tanpa bobot, hanya PDF yang diuji. Hasil tes hanya berisi tipe berkas, status dan jumlah tahap.

Untuk uji antarmuka, gunakan stack sekali pakai pada port 18787, nama proyek Compose dan volume terpisah, serta bobot lokal. Jalankan `python web/scripts/check_workspace.py` dengan Playwright, Chromium atau Chrome, dan PyMuPDF. Pengujian memperbarui aturan, mengunggah PDF sintetis dan menyetujui hasil. Jangan jalankan pada data kerja.

Regenerasi pratinjau kanvas dengan `npm --prefix web run studio`. Bangun ulang atlas menggunakan `python -m scripts.build_workflow_atlas` dari checkout Git. Halaman HTML dapat dibuka langsung. Pertahankan posisi folder `.archify/` relatif terhadap `docs/workflow/`. Lima diagram Archify memuat referensi ke revisi tertentu. Atlas indeks memasukkan perubahan kerja lokal pada saat regenerasi. Grafik per berkas meliputi impor Python, TypeScript, JavaScript dan CSS serta rujukan konfigurasi yang dipetakan eksplisit.
