# Memasang DocIntel di Windows 11

[PDF untuk dicetak](panduan/instalasi-windows.pdf) · [Linux](instalasi-linux.md) · [macOS](instalasi-macos.md) · [Pemasangan tanpa internet](instalasi-luring.md)

Gunakan **PowerShell di Windows 11 x64**. Docker Desktop menjalankan kontainer Linux melalui WSL 2. Pilih **otomatis** jika OCR boleh memakai CPU atau GPU NVIDIA. Pilih **wajib GPU** jika instalasi harus berhenti saat CUDA tidak tersedia. Qwen3-VL memakai CPU pada kedua pilihan.

Untuk instalasi baru, gunakan PC tepercaya, port `8787` yang kosong, dan ruang disk untuk image Docker, dokumen, serta dua berkas Qwen berukuran total sekitar 2,95 GB. Perintah pertama kali membutuhkan internet. Untuk PC yang sudah terpasang, langsung ke [pengoperasian harian](#5-pengoperasian-harian).

## 1. Siapkan Docker Desktop

1. Aktifkan virtualisasi di BIOS/UEFI. Jika WSL belum terpasang, buka PowerShell sebagai Administrator, jalankan `wsl --install`, lalu mulai ulang PC sesuai [panduan Microsoft](https://learn.microsoft.com/en-us/windows/wsl/install).
2. Jalankan `wsl --update` dan `wsl --version`. Periksa persyaratan [Docker Desktop untuk Windows](https://docs.docker.com/desktop/setup/install/windows-install/). Gunakan WSL versi 2.1.5 atau lebih baru.
3. Pasang Docker Desktop. Aktifkan **Settings > General > Use the WSL 2 based engine** dan pilih kontainer Linux. Tunggu hingga mesin Docker berjalan. Untuk Windows Server, gunakan host Linux yang didukung tim infrastruktur.
4. Buka PowerShell biasa dan periksa lingkungan.

```powershell
docker version
docker compose version
docker version --format "{{.Server.Os}}/{{.Server.Arch}}"
docker compose ls --all
```

Pastikan bagian **Server** muncul dan platformnya `linux/amd64`. Jika `docintel-local` sudah terdaftar, periksa instalasi tersebut sebelum melanjutkan. Folder kedua bisa memakai volume yang sama. Gunakan Docker Engine yang masih didukung, versi 28 atau lebih baru untuk [isolasi port lokal](https://docs.docker.com/engine/network/port-publishing/).

## 2. Buka folder aplikasi

Pilih **satu** cara. Jika folder proyek sudah terbuka dan berisi `Dockerfile`, `compose.local.yaml` serta `start.cmd`, langsung ke langkah 3.

**Dengan Git** di folder kerja yang boleh ditulisi.

```powershell
git clone https://github.com/afidzulinn/doc-intelegent.git
Set-Location .\doc-intelegent
```

**Dengan paket instalasi** dari folder yang berisi `docintel-local.zip`.

```powershell
Expand-Archive -LiteralPath .\docintel-local.zip -DestinationPath .
Set-Location .\docintel-local
```

## 3. Pasang model dan jalankan

### Pilihan A. Otomatis atau CPU

Satu perintah menyiapkan model, menjalankan aplikasi, lalu memeriksa koneksi worker ke Qwen. Untuk CPU saja, ganti `auto` dengan `cpu`.

```powershell
.\start.cmd auto --setup-qwen
```

### Pilihan B. Wajib GPU NVIDIA

Perbarui driver NVIDIA di Windows sesuai [panduan GPU Docker Desktop](https://docs.docker.com/desktop/features/gpu/). Pastikan dua perintah awal mengenali GPU. Skrip pemasangan sudah mencakup penyiapan OCR dan Qwen.

```powershell
nvidia-smi
docker run --rm --network none --gpus 1 ubuntu:24.04 nvidia-smi
.\setup-gpu.cmd
.\setup-gpu.cmd --check
```

## 4. Periksa hasil

```powershell
docker compose -f compose.local.yaml -f compose.qwen.yaml ps
Invoke-RestMethod http://127.0.0.1:8787/health
Invoke-RestMethod http://127.0.0.1:8787/ready
```

- Tunggu sampai `api`, `db`, `worker` dan `qwen` berstatus `healthy`. Periksa `offline_mode=true`, `status=ok`, `worker_status=ready` dan `ocr_files=present`. Periksa juga `qwen.status=ready` di `/ready`. Jika belum siap, lihat [status Qwen](qwen-vl.md#periksa-kesiapan).
- `device` menunjukkan perangkat OCR. Pada pilihan B harus terbaca `gpu` dan `fallback_reason` harus kosong. Perintah `--check` khusus GPU akan gagal jika OCR memakai CPU.
- Buka [dashboard](http://127.0.0.1:8787/#/alur), pilih **ID**, lalu **Proses dokumen > Pilih berkas**. Di ruang uji, unggah [PDF latihan](panduan/latihan-docintel.pdf). Periksa teks digital, halaman OCR dan jejak Qwen di **Studio alur > Dokumen > Ekstraksi terstruktur**. Cocokkan bukti sebelum menyetujui hasil. Lihat [panduan operator](panduan/panduan-docintel.pdf).

Dashboard memakai sesi bersama tanpa login. Pertahankan alamat `127.0.0.1`. Hindari publikasi port ke LAN atau internet.

## 5. Pengoperasian harian

Setelah antrean selesai, hentikan aplikasi tanpa menghapus volume.

```powershell
docker compose -f compose.local.yaml -f compose.qwen.yaml stop
```

Setelah reboot, buka Docker Desktop, kembali ke folder yang sama dan pilih satu perintah. Opsi `--offline` memakai image dan model yang sudah tersedia. Untuk mewajibkan Qwen, tetapkan `$env:DOCINTEL_QWEN='1'` di PowerShell lebih dahulu.

Untuk membaca dua dokumen sekaligus, tetapkan `$env:DOCINTEL_WORKERS='2'` sebelum perintah peluncur. Pada CPU dengan Qwen, dua salinan berkas KTP dan KK selesai dalam 359 detik dengan dua worker, dibanding 485 detik dengan satu worker. Puncak memori naik dari 5,3 GB menjadi 6,3 GB. Pakai satu worker jika memori Docker di bawah 10 GB atau GPU hanya 4 GB.

| Tujuan | Perintah |
| --- | --- |
| Deteksi GPU dan izinkan CPU | `.\start.cmd auto --offline` |
| Gunakan CPU saja | `.\start.cmd cpu --offline` |
| Wajib GPU | `.\start.cmd gpu --offline` |
| Verifikasi ulang instalasi GPU aktif | `.\setup-gpu.cmd --check` |

Sebelum pembaruan, cadangkan `pg_data`, `pg_key` dan `app_data` secara konsisten saat layanan berhenti. Lindungi cadangan dan uji pemulihannya. Hindari `down -v`.

## Jika ada kendala

| Gejala | Tindakan |
| --- | --- |
| Docker tidak menemukan server atau named pipe | Buka Docker Desktop, tunggu hingga siap, lalu pastikan mode kontainer Linux aktif. |
| Hanya PostgreSQL yang berjalan | Di repositori lengkap, `docker compose up` tanpa opsi hanya menjalankan basis data pengembangan. Gunakan peluncur di langkah 3. |
| GPU tersedia di Windows tetapi OCR memakai CPU | Periksa `fallback_reason`, perbarui WSL dan driver, kemudian ulangi uji GPU pada pilihan B. |
| `qwen` tidak muncul | Periksa dua berkas GGUF di `models\qwen3-vl-4b` dan pastikan `DOCINTEL_QWEN` tidak diisi `0`. Siapkan kembali model sesuai langkah 3. |
| Port terpakai | Tetapkan `$env:DOCINTEL_PORT='18787'` sebelum menjalankan peluncur. Gunakan port itu pada URL dashboard dan pemeriksaan. |
| Host tanpa internet | Ikuti [paket CPU luring](instalasi-luring.md) atau [paket NVIDIA luring](instalasi-gpu.md#6-instalasi-tanpa-internet). |
