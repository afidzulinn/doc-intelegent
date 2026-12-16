# DocIntel Lokal dalam Docker

Gunakan [peta kode](index.html) untuk menelusuri arsitektur, [kanvas luring](studio.html) untuk mencoba alur tanpa akun, atau [aplikasi lokal](http://127.0.0.1:8787/#/alur) untuk memeriksa berkas setelah masuk. [PowerPoint V.3](OCR-benchmark-datauji-Eximbank-V.3.pptx) dan [PDF V.3](OCR-benchmark-datauji-Eximbank-V.3.pdf) membahas alur kerja dan bukti pengukuran. V.2 tetap sebagai arsip.

## 1. Menjalankan aplikasi

Jika menerima arsip `docintel-local.zip`, ekstrak seluruh isinya, buka folder `docintel-local` yang berisi `MULAI.txt`, lalu jalankan perintah di bawah. Paket ini berisi sumber untuk membangun aplikasi dan materi pendamping. Siapkan model dan image secara terpisah. Untuk membuat arsip dari repositori lengkap, jalankan `python -m scripts.build_workflow_atlas` lalu `python -m scripts.package_local`.

Jalankan perintah dari akar repositori di PowerShell, Terminal macOS atau shell Linux. Docker perlu menjalankan kontainer Linux dan menyediakan Docker Compose dengan opsi `--wait`. Gunakan Docker Desktop di Windows dan macOS, atau Docker Engine dan Compose di Linux. Python, Node dan PostgreSQL host tidak diperlukan. Profil standar menggunakan CPU dan ONNX Runtime untuk PP-OCRv5 mobile. Build frontend memakai arsitektur mesin pembangun.

Pada instalasi baru yang masih terhubung ke internet, siapkan bobot sebelum menjalankan layanan. Jika folder `models/` sudah berisi model yang Anda kelola sendiri, periksa kecocokan lokasi dan lewati perintah pertama. Pengunduh berhenti jika ada berkas dengan checksum berbeda.

```sh
docker compose -f compose.local.yaml run --rm --no-deps models
docker compose -f compose.local.yaml up -d --build --wait
docker compose -f compose.local.yaml ps
```

Buka [Studio alur](http://127.0.0.1:8787/#/alur). Masuk sebagai `admin`. Untuk melihat sandi acak pertama, jalankan ini pada terminal pribadi. Jangan masukkan hasilnya ke tiket, tangkapan layar atau log.

```sh
docker compose -f compose.local.yaml exec api cat storage/admin-password
```

Kredensial disimpan dalam volume lokal yang persisten. Startup berikutnya menggunakan akun yang sudah ada. Aplikasi Docker dimulai tanpa dokumen demo. Instalasi lama dan database dalam `docker-compose.yml` tetap terpisah.

| Pemeriksaan | Yang perlu dilihat |
| --- | --- |
| [Status aplikasi](http://127.0.0.1:8787/health) | `offline_mode` aktif |
| [Kesiapan database dan model](http://127.0.0.1:8787/ready) | `status` bernilai `ok` dan `ocr_files` bernilai `present` |
| `docker compose -f compose.local.yaml ps` | Layanan `db`, `api` dan `worker` berstatus `healthy` |
| Dokumen hasil pindai | Uji dengan berkas sintetis. Pemeriksaan berkas model hanya memeriksa keberadaannya. |

Tanpa bobot, pengguna masih bisa membuka kanvas dan memproses PDF digital yang teksnya memadai. Jika `ocr_files` bernilai `missing`, siapkan bobot sebelum mengunggah halaman yang perlu OCR. Tiga folder yang diperlukan berada di `models/paddleocr/official_models/` dan berisi `inference.onnx` serta `inference.yml`.

- `PP-OCRv5_mobile_det`
- `latin_PP-OCRv5_mobile_rec`
- `PP-LCNet_x1_0_textline_ori`

`deploy/prepare_onnx.py` mengambil versi tetap dari repositori publik PaddlePaddle dan memverifikasi SHA-256 setiap berkas. Layanan persiapan hanya dijalankan secara eksplisit. API dan worker memasang model sebagai volume baca saja. Bila folder dibuat oleh Docker sebagai root di Linux, pastikan pengelola lokal memiliki hak yang sesuai untuk memperbarui model.

## 2. Mengoperasikan layanan

```sh
docker compose -f compose.local.yaml stop
docker compose -f compose.local.yaml start
```

Perintah `docker compose -f compose.local.yaml down` menghentikan dan melepas kontainer sambil mempertahankan volume. Jalankan kembali dengan `docker compose -f compose.local.yaml up -d --wait`. Setelah perubahan kode gunakan `--build`. Hindari `down -v` karena opsi itu menghapus database, dokumen dan kunci.

Untuk mesin tanpa internet, siapkan image di mesin terhubung dengan arsitektur target yang sama. Salin repositori, folder model terverifikasi dan arsip image melalui media yang diizinkan. Jangan memindahkan data operasional atau kredensial untuk membuat instalasi baru.

```sh
docker compose -f compose.local.yaml build api
docker pull postgres:16
docker image save -o docintel-images.tar docintel-local:cpu postgres:16
```

Di mesin tujuan, muat image, kemudian mulai layanan tanpa build maupun unduh.

```sh
docker image load -i docintel-images.tar
docker compose -f compose.local.yaml up -d --no-build --pull never --wait
```

Variabel opsional berikut dapat ditetapkan di lingkungan shell atau berkas konfigurasi Compose lokal yang tidak masuk Git. Terapkan perubahan dengan menjalankan kembali `up -d --wait`.

| Variabel | Bawaan | Pengaruh |
| --- | --- | --- |
| `DOCINTEL_PORT` | `8787` | Port pada 127.0.0.1. Ubah jika sudah digunakan. |
| `DOCINTEL_ENGINE` | `ppocrv5_mobile` | Pilih mesin yang bobotnya sudah disiapkan. |
| `DOCINTEL_AGENTIC` | `false` | Aktifkan hanya untuk pengujian alur adaptif terpisah. |
| `DOCINTEL_MODE` | `shadow` | Mode pembanding ketika fitur diaktifkan. |
| `DOCINTEL_RUNTIME` | `onnxruntime` | Pilihan `paddle` memerlukan build ulang dan artefak Paddle, belum diuji dalam profil ini. |
| `DOCINTEL_IMAGE` | `docintel-local:cpu` | Tag image yang digunakan bersama oleh API dan worker. |

## 3. Memilih dan menguji alur

**Rekomendasi untuk pilot adalah kanvas dengan jalur terkontrol.** Pola interaksi seperti Dify memudahkan petugas memahami keputusan tiap tahap. Tahap wajib, pemisahan peran dan jejak audit tetap terjaga.

1. Di **Studio alur**, seret kartu atau gunakan tombol arah di panel tahap. Tambahkan OCR adaptif atau ekspor dari pemilih tahap. Gunakan titik sambungan untuk menyambung kembali alur yang terputus. Memutus cabang wajib akan menghentikan pengujian.
2. Di **Skenario**, uji PDF digital, pindai dan kombinasi. Matikan ketersediaan model untuk memeriksa penanganan gagal. Pilih isian wajib hilang atau identitas meragukan untuk menelusuri tinjauan.
3. **Uji alur** menjalankan simulasi keputusan. Draf posisi dan sambungan disimpan di peramban per akun dan tenant. JSON yang diunduh mendeskripsikan rancangan. Tidak ada penerbitan otomatis ke worker.
4. Untuk berkas sesungguhnya, masuk ke **Jejak dokumen**. Unggah satu dokumen logis per berkas. Satu paket dengan KTP, KK dan NPWP perlu dipisahkan lebih dulu. Periksa sepuluh tahap aktual, status versi, bukti dan wewenang ekspor.
5. Koreksi masuk ke jalur evaluasi tersendiri. Pengujian ambang memakai label terverifikasi dan pembanding pada hasil ekstraksi yang sama. Persetujuan rilis tetap manual. Pisahkan kewenangan rilis dan registri antar-tenant sebelum penerapan multi-organisasi.

## 4. Batas penerapan dan pemulihan

- PostgreSQL berkomunikasi melalui soket Unix bersama. Database dan worker tidak memiliki jaringan TCP eksternal. API memublikasikan satu port pada loopback. Penjaga jaringan lokal tetap aktif. Untuk jaringan terisolasi, terapkan juga pembatasan keluar di tingkat host.
- Volume `pg_data` menyimpan PostgreSQL, `pg_key` menyimpan sandi database, dan `app_data` menyimpan vault terenkripsi, kunci Fernet, rahasia JWT serta sandi awal. `pg_socket` hanya untuk komunikasi. Cadangkan tiga volume persisten secara konsisten dan lindungi kunci secara terpisah. Hilangnya kunci dapat membuat dokumen tidak terbaca. Uji pemulihan pada salinan terisolasi.
- Konfigurasi ini untuk evaluasi lokal. Pengelola Docker memiliki akses ke volume. Untuk penggunaan bank, pindahkan rahasia ke pengelola kunci, pisahkan hak administrasi, batasi akses Docker dan tinjau log serta kebijakan cadangan. Akses pengelolaan skema dan antrean masih memakai peran pemilik sesuai fondasi aplikasi.
- Satu worker membaca satu pekerjaan pada satu waktu. Ukur p95 antrean, waktu baca, memori puncak, penolakan dan salah lolos sebelum menambah proses. Angka proyeksi di V.3 tidak digunakan sebagai jaminan kapasitas Docker.

## 5. Pemeriksaan untuk pengembang

Untuk menguji jalur sungguhan di instalasi **uji**, jalankan `docker compose -f compose.local.yaml exec -T api python -m deploy.check_stack`. Perintah ini menggunakan sandi awal dan **menambah** PDF digital serta PNG sintetis ke penyimpanan lokal jika bobot tersedia. Di instalasi baru tanpa bobot, hanya PDF yang diuji. Hasil tes hanya berisi tipe berkas, status dan jumlah tahap.

Regenerasi pratinjau kanvas dengan `npm --prefix web run studio`. Bangun ulang atlas menggunakan `python -m scripts.build_workflow_atlas` dari checkout Git. Halaman HTML dapat dibuka langsung. Pertahankan posisi folder `.archify/` relatif terhadap `docs/workflow/`. Lima diagram Archify memuat referensi ke revisi tertentu. Atlas indeks memasukkan perubahan kerja lokal pada saat regenerasi. Grafik per berkas meliputi impor Python, TypeScript, JavaScript dan CSS serta rujukan konfigurasi yang dipetakan eksplisit.
