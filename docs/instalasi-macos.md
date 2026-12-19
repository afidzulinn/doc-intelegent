# Memasang DocIntel di macOS

[PDF untuk dicetak](panduan/instalasi-macos.pdf) · [Windows](instalasi-windows.md) · [Linux](instalasi-linux.md) · [Pemasangan tanpa internet](instalasi-luring.md)

Gunakan **Terminal** dan **Docker Desktop for Mac**. Profil ini memakai CPU untuk PP-OCRv5 dan Qwen3-VL. GPU Apple, Metal, dan Neural Engine belum terhubung ke konfigurasi Docker proyek. Gunakan `sh ./start.sh cpu`. Peluncur `setup-gpu.sh` khusus NVIDIA CUDA.

**Cakupan uji.** API dan worker OCR Linux ARM64 telah diuji melalui emulasi dengan PDF digital serta PNG sintetis. Pengujian langsung seluruh layanan pada Mac fisik masih diperlukan. Jalankan uji di langkah 4 pada Mac tujuan sebelum menggunakan data operasional.

## 1. Pilih Docker Desktop yang sesuai

Buka **Apple menu > About This Mac**. Pilih pemasang di [Docker Desktop untuk Mac](https://docs.docker.com/desktop/setup/install/mac-install/) sesuai informasi perangkat. Periksa versi macOS yang didukung Docker saat mengunduh.

| Perangkat | Pilihan Docker Desktop | Platform Docker yang diharapkan |
| --- | --- | --- |
| Chip Apple seri M | Apple silicon | `linux/arm64` |
| Prosesor Intel | Intel chip | `linux/amd64` |

Pasang dan buka Docker Desktop. Tunggu sampai mesin Docker aktif. Periksa platform yang digunakan oleh server Docker.

```sh
docker version
docker compose version
docker version --format "{{.Server.Os}}/{{.Server.Arch}}"
docker compose ls --all
```

Pastikan hasilnya sesuai tabel. Gunakan Engine yang masih didukung, versi 28 atau lebih baru untuk [isolasi port lokal](https://docs.docker.com/engine/network/port-publishing/). Bila `docintel-local` sudah ada, periksa instalasi tersebut sebelum melanjutkan. Dua folder dapat memakai volume yang sama.

Sediakan ruang untuk image Docker, berkas aplikasi, dokumen dan bobot Qwen sekitar 2,95 GB. Pilih folder lokal di direktori pengguna yang dapat diakses Docker Desktop. Untuk menjaga dokumen tetap lokal, hindari folder yang disinkronkan ke akun cloud.

## 2. Buka folder proyek

Pilih **satu** cara. Bila Terminal sudah berada di folder yang memuat `Dockerfile`, `compose.local.yaml` dan `start.sh`, lanjut ke langkah 3.

**Dengan Git** jika Git sudah terpasang.

```sh
git clone https://github.com/afidzulinn/doc-intelegent.git
cd doc-intelegent
```

**Dengan paket instalasi** dari folder yang berisi `docintel-local.zip`. Jika Finder sudah mengekstrak arsip, cukup masuk ke folder hasil ekstraksi.

```sh
unzip docintel-local.zip
cd docintel-local
```

## 3. Pasang model dan mulai di CPU

Instalasi pertama memerlukan internet. Untuk Mac tanpa akses internet, ikuti [panduan luring untuk CPU](instalasi-luring.md) dengan arsitektur yang sesuai. Jalankan perintah berikut satu per satu dan hentikan jika ada galat.

```sh
docker compose -f compose.local.yaml run --rm --no-deps models
docker compose -f compose.local.yaml run --rm --no-deps qwen-models
sh ./start.sh cpu
```

Dua perintah pertama mengunduh dan memverifikasi model. Peluncur membangun aplikasi serta mengaktifkan Qwen saat kedua berkas GGUF terdeteksi. Python, Node.js, PostgreSQL dan Ollama tidak perlu dipasang terpisah. Pada Apple silicon, biarkan Docker memilih image ARM64. Jangan memaksa `linux/amd64`.

## 4. Verifikasi dan coba dokumen

```sh
docker compose -f compose.local.yaml -f compose.qwen.yaml ps
curl -fsS http://127.0.0.1:8787/health
curl -fsS http://127.0.0.1:8787/ready
```

1. Pastikan `api`, `db`, `worker` dan `qwen` berstatus `healthy`. Jika salah satu belum siap, tunggu pemuatan model lalu periksa lagi.
2. Pastikan `offline_mode=true`, `status=ok`, `worker_status=ready` dan `ocr_files=present`. Nilai `device=cpu` dan `fallback_reason=null` sesuai untuk peluncuran CPU eksplisit. `device` hanya melaporkan perangkat OCR.
3. Buka [dashboard lokal](http://127.0.0.1:8787/#/alur) dan pilih **ID**. Di ruang uji, unggah [PDF latihan](panduan/latihan-docintel.pdf) melalui **Proses berkas > Dokumen**. Halaman pertama menguji teks digital. Halaman kedua memerlukan OCR.
4. Buka **Ekstraksi terstruktur** dan periksa apakah Qwen menyelesaikan halaman yang dianalisis. Cocokkan bukti, setujui versi dan coba ekspor. Lihat [panduan operator](panduan/panduan-docintel.pdf) dan [kamus kolom](kolom-dokumen.csv).

Dashboard menggunakan sesi operator bersama tanpa login. Gunakan hanya di Mac tepercaya dan pertahankan alamat `127.0.0.1`. Jangan publikasikan port ke LAN atau internet.

## 5. Hentikan dan mulai lagi

Tunggu antrean kosong. Dari folder yang sama, jalankan perintah berikut sebelum menutup Docker Desktop.

```sh
docker compose -f compose.local.yaml -f compose.qwen.yaml stop
```

Setelah Mac dinyalakan kembali, buka Docker Desktop lalu jalankan dua perintah ini dari folder instalasi. Baris pertama mewajibkan Qwen. Opsi `--offline` memakai image lokal tanpa melakukan build atau mengunduh image.

```sh
export DOCINTEL_QWEN=1
sh ./start.sh cpu --offline
```

Sebelum memperbarui atau mengatur ulang Docker Desktop, cadangkan volume `pg_data`, `pg_key` dan `app_data` secara konsisten ketika layanan berhenti. Simpan sebagai satu set terenkripsi dan uji pemulihannya. Hindari `down -v`.

## Jika ada kendala

| Gejala | Tindakan |
| --- | --- |
| `Cannot connect to the Docker daemon` | Buka Docker Desktop. Pastikan `docker version` menampilkan bagian Server. |
| `no matching manifest` atau `exec format error` | Periksa platform Docker. Cek `printenv DOCKER_DEFAULT_PLATFORM`. Jika berisi arsitektur yang salah, jalankan `unset DOCKER_DEFAULT_PLATFORM` di Terminal tersebut lalu ulangi build dari langkah 3. Untuk mesin luring, siapkan kembali image yang sesuai. |
| `Mounts denied` | Gunakan folder yang diizinkan di [pengaturan berbagi file Docker Desktop](https://docs.docker.com/desktop/settings-and-maintenance/settings/). Periksa izin akses ke folder proyek dan model. |
| Qwen tidak sehat atau lambat | Tinjau alokasi memori Docker Desktop dan ruang disk. Periksa dua berkas di `models/qwen3-vl-4b/`. Gunakan jejak halaman untuk membedakan pemuatan model dari batas waktu inferensi. |
| Port 8787 dipakai aplikasi lain | Jalankan `export DOCINTEL_PORT=18787` di Terminal sebelum memulai. Gunakan port baru pada dashboard dan pemeriksaan. |
| Hanya PostgreSQL yang berjalan | Gunakan `sh ./start.sh cpu`. Di repositori lengkap, `docker compose up` tanpa opsi hanya memulai basis data pengembangan. |
