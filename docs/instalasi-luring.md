# Memindahkan DocIntel dan Qwen ke mesin CPU tanpa internet

[Windows](instalasi-windows.md) · [Linux](instalasi-linux.md) · [macOS](instalasi-macos.md) · [Paket khusus GPU NVIDIA](instalasi-gpu.md#6-instalasi-tanpa-internet)

**Untuk instalasi baru.** Panduan ini memindahkan aplikasi, tiga image Docker dan bobot model. Database dan dokumen lama tetap di mesin asal. Jika aplikasi sebelumnya sudah terpasang lengkap di mesin tujuan, langsung gunakan perintah mulai ulang dengan `--offline` di panduan sistem operasi.

Docker dan Compose harus sudah tersedia di tujuan. Opsi `--offline` mencegah pengunduhan dan build. Opsi tersebut memerlukan semua image dan model tersedia sebelumnya.

## 1. Cocokkan arsitektur

Di kedua mesin, jalankan perintah berikut. Gunakan mesin persiapan yang menghasilkan platform sama dengan mesin tujuan. Mesin persiapan bisa berupa Linux atau macOS dengan shell POSIX.

```sh
docker version --format "{{.Server.Os}}/{{.Server.Arch}}"
```

| Mesin tujuan | Platform yang harus cocok |
| --- | --- |
| Windows x64 dengan WSL 2, Linux x86-64, Mac Intel | `linux/amd64` |
| Mac Apple silicon, Linux ARM64 | `linux/arm64` |

Gunakan paket `docintel-local.zip` tepercaya. Jika Anda mengelola repositori lengkap, buat paket dari akar proyek dengan `python -m scripts.package_local` dan ambil `dist/docintel-local.zip`. Proses pengemasan memerlukan Python di mesin persiapan. Simpan setiap platform di direktori terpisah. Jangan mencampur arsip yang namanya sama.

## 2. Buat paket pada mesin terhubung

Gunakan folder kerja baru yang hanya berisi `docintel-local.zip`. Pastikan tidak ada penggantian nama image melalui variabel lingkungan. Jalankan perintah satu per satu dan hentikan bila salah satu gagal.

```sh
unzip docintel-local.zip
cd docintel-local
docker compose -f compose.local.yaml run --rm -T --no-deps models
docker compose -f compose.local.yaml run --rm -T --no-deps qwen-models
docker compose -f compose.local.yaml build api
docker compose -f compose.local.yaml -f compose.qwen.yaml pull db qwen
docker compose -f compose.local.yaml run --rm -T --no-deps --pull never verify-models
```

API dan worker CPU memakai image yang sama. Beri nama lokal pada image llama.cpp yang ditentukan rilis agar Docker tetap dapat menemukannya setelah impor. Pastikan referensi yang dicetak memuat digest berawalan `sha256:bb30a85b3f19` untuk rilis ini. Jika berbeda, periksa konfigurasi dan sesuaikan tag di semua langkah berikutnya sebelum melanjutkan.

```sh
ref=$(docker compose -f compose.local.yaml -f compose.qwen.yaml config --images qwen)
printf '%s\n' "$ref"
```

Pastikan folder model hanya berisi berkas yang baru disiapkan. Simpan tiga image dengan [docker image save](https://docs.docker.com/reference/cli/docker/image/save/).

```sh
docker image tag "$ref" docintel-qwen:bb30a85b3f19
docker image save -o ../docintel-cpu.tar docintel-local:cpu postgres:16 docintel-qwen:bb30a85b3f19
tar -cf ../docintel-models.tar models/paddleocr/official_models/PP-OCRv5_mobile_det models/paddleocr/official_models/latin_PP-OCRv5_mobile_rec models/paddleocr/official_models/PP-LCNet_x1_0_textline_ori models/qwen3-vl-4b
cd ..
```

Buat manifes SHA-256 dengan **satu** perintah sesuai mesin persiapan.

**Linux**

```sh
sha256sum docintel-local.zip docintel-cpu.tar docintel-models.tar > docintel-cpu.sha256
```

**macOS**

```sh
shasum -a 256 docintel-local.zip docintel-cpu.tar docintel-models.tar > docintel-cpu.sha256
```

Kirim hanya ketiga arsip melalui media yang diizinkan. Sampaikan manifes `docintel-cpu.sha256` beserta nama platform melalui jalur tepercaya. Jangan menyalin `.env`, volume, kunci, dokumen, atau data produksi.

## 3. Periksa tujuan sebelum impor

Tempatkan tiga arsip dan manifes di satu folder baru. Periksa dengan **satu** cara sesuai mesin tujuan. Hentikan proses jika ada perbedaan, file hilang atau platform salah.

**Linux**

```sh
sha256sum -c docintel-cpu.sha256
```

**macOS**

```sh
shasum -a 256 -c docintel-cpu.sha256
```

**PowerShell Windows**

```powershell
Get-FileHash .\docintel-local.zip, .\docintel-cpu.tar, .\docintel-models.tar -Algorithm SHA256 | Format-List
Get-Content .\docintel-cpu.sha256
```

Di Windows, bandingkan nilai lengkap untuk setiap nama berkas. Di macOS atau Linux, pastikan ketiganya berstatus `OK`. Periksa `docker image ls` dan `docker compose ls --all` sebelum impor. [docker image load](https://docs.docker.com/reference/cli/docker/image/load/) menggunakan nama dan tag di arsip. Jangan mengganti image yang sedang dipakai sistem lain.

## 4. Pasang di tujuan

Pilih blok sesuai sistem operasi. Perintah pembuatan `.env` khusus direktori instalasi baru. Jika sudah ada `.env`, tinjau isinya dan gabungkan pengaturan dengan editor tanpa menimpa pengaturan lain. Berhenti bila pemeriksaan bobot gagal.

**Linux atau macOS**

```sh
unzip docintel-local.zip
docker image load -i docintel-cpu.tar
cd docintel-local
tar -xf ../docintel-models.tar
printf '%s\n' 'DOCINTEL_QWEN_IMAGE=docintel-qwen:bb30a85b3f19' > .env
docker compose -f compose.local.yaml run --rm -T --no-deps --pull never verify-models
export DOCINTEL_QWEN=1
sh ./start.sh cpu --offline
```

**Windows**

```powershell
Expand-Archive -LiteralPath .\docintel-local.zip -DestinationPath .
docker image load -i .\docintel-cpu.tar
Set-Location .\docintel-local
tar -xf ..\docintel-models.tar
Set-Content -Encoding ascii -Path .env -Value 'DOCINTEL_QWEN_IMAGE=docintel-qwen:bb30a85b3f19'
docker compose -f compose.local.yaml run --rm -T --no-deps --pull never verify-models
$env:DOCINTEL_QWEN='1'
.\start.cmd cpu --offline
```

## 5. Uji tanpa internet

```sh
docker compose -f compose.local.yaml -f compose.qwen.yaml ps
```

Tunggu `db`, `api`, `worker` dan `qwen` berstatus `healthy`. Periksa [kesehatan](http://127.0.0.1:8787/health) dan [kesiapan](http://127.0.0.1:8787/ready). Harapkan `offline_mode=true`, `status=ok`, `worker_status=ready`, `device=cpu` serta `ocr_files=present`. Untuk server jarak jauh, gunakan [terowongan SSH](instalasi-linux.md#5-buka-dashboard).

Buka [dashboard](http://127.0.0.1:8787/#/alur) dan uji [PDF latihan](panduan/latihan-docintel.pdf) di lingkungan uji. Periksa jalur teks, OCR serta jejak Qwen sebelum menyetujui hasil. Simpan `.env` untuk mempertahankan tag lokal dan gunakan selalu `--offline` pada peluncur hingga pembaruan terencana.
