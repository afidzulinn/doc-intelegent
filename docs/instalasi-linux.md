# Memasang DocIntel di Linux

[PDF untuk dicetak](panduan/instalasi-linux.pdf) · [Windows](instalasi-windows.md) · [macOS](instalasi-macos.md) · [Pemasangan tanpa internet](instalasi-luring.md)

Panduan ini memakai **Ubuntu Server 24.04 LTS** sebagai contoh. Untuk Debian, Fedora, RHEL atau distribusi lain, pilih [petunjuk Docker Engine untuk distribusi Anda](https://docs.docker.com/engine/install/) lalu lanjutkan dari pemeriksaan Docker. Gunakan Linux AMD64 untuk OCR dengan GPU NVIDIA. Jalur CPU juga tersedia pada ARM64. Qwen3-VL memakai CPU.

Gunakan mesin tepercaya, port `8787` yang kosong dan ruang disk untuk image, data serta bobot Qwen sekitar 2,95 GB. Instalasi pertama memerlukan internet atau [paket luring](instalasi-luring.md). Untuk instalasi lama, periksa volume dan cadangan sebelum memperbarui. API menjalankan migrasi saat mulai.

## 1. Pasang Docker Engine

Lewati pemasangan bila Docker dan Compose sudah berfungsi. Blok berikut khusus **Ubuntu 24.04 baru**. Periksa paket yang konflik dan kebijakan repositori di [petunjuk resmi Ubuntu untuk Docker Engine](https://docs.docker.com/engine/install/ubuntu/). Jalankan satu langkah setiap kali. Jangan menimpa berkas repositori yang dikelola administrator.

```sh
sudo apt-get update
sudo apt-get install ca-certificates curl git unzip
sudo install -d -m 0755 /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod 0644 /etc/apt/keyrings/docker.asc
sudo tee /etc/apt/sources.list.d/docker.sources >/dev/null <<EOF
Types: deb
URIs: https://download.docker.com/linux/ubuntu
Suites: noble
Components: stable
Architectures: $(dpkg --print-architecture)
Signed-By: /etc/apt/keyrings/docker.asc
EOF
sudo apt-get update
sudo apt-get install docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
sudo systemctl enable --now docker
```

Gunakan akun pengelola yang berizin menjalankan Docker. Jika kebijakan server mewajibkan `sudo`, jalankan `sudo docker ...` dan `sudo sh ./start.sh ...` atau `sudo sh ./setup-gpu.sh` dari folder yang dikendalikan administrator. [Akses ke grup docker setara dengan hak root](https://docs.docker.com/engine/install/linux-postinstall/).

### Periksa Docker

```sh
docker version
docker compose version
docker version --format "{{.Server.Os}}/{{.Server.Arch}}"
docker compose ls --all
```

Pastikan platformnya `linux/amd64` atau `linux/arm64`. Gunakan Engine yang masih didukung, versi 28 atau lebih baru untuk [isolasi port lokal](https://docs.docker.com/engine/network/port-publishing/). Jika proyek `docintel-local` sudah ada, identifikasi pemiliknya dahulu. Mengganti direktori saja tidak memisahkan volume.

## 2. Siapkan aplikasi

Pilih **satu** sumber. Jika folder berisi `Dockerfile`, `compose.local.yaml` dan `start.sh`, lanjut ke langkah 3.

**Dengan Git**

```sh
git clone https://github.com/afidzulinn/doc-intelegent.git
cd doc-intelegent
```

**Dengan paket instalasi**

```sh
unzip docintel-local.zip
cd docintel-local
```

## 3. Pilih perangkat OCR

### Pilihan A. Otomatis atau CPU

Perintah ini menyiapkan model dan memeriksa koneksi worker ke Qwen. Pada ARM64 atau mesin khusus CPU, ganti `auto` dengan `cpu`. Mode `auto` mencoba NVIDIA dan dapat berpindah ke CPU.

```sh
sh ./start.sh auto --setup-qwen
```

### Pilihan B. Wajib GPU NVIDIA pada AMD64

Siapkan driver NVIDIA yang mendukung CUDA 12 dan [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html). Ikuti [langkah khusus Ubuntu](instalasi-gpu.md#2-server-ubuntu-2404-lts) bila belum terpasang. Jadwalkan restart Docker bersama pengelola server. Dua perintah awal harus mendeteksi GPU. Skrip kemudian memasang model dan memeriksa kedua layanan.

```sh
nvidia-smi
docker run --rm --network none --gpus 1 ubuntu:24.04 nvidia-smi
sh ./setup-gpu.sh
sh ./setup-gpu.sh --check
```

## 4. Verifikasi di server

```sh
docker compose -f compose.local.yaml -f compose.qwen.yaml ps
curl -fsS http://127.0.0.1:8787/health
curl -fsS http://127.0.0.1:8787/ready
```

Tunggu hingga `api`, `db`, `worker` dan `qwen` berstatus `healthy`. Periksa `offline_mode=true`, `status=ok`, `worker_status=ready` serta `ocr_files=present`. Periksa juga `qwen.status=ready` di `/ready`. Jika belum siap, lihat [status Qwen](qwen-vl.md#periksa-kesiapan). Gunakan `device` untuk melihat perangkat OCR. Pilihan B mensyaratkan `device=gpu` dan `fallback_reason=null`. Bila `gpu_fallback_pages` bertambah, worker mengulang sebagian halaman di CPU.

## 5. Buka dashboard

Untuk komputer lokal, buka [dashboard](http://127.0.0.1:8787/#/alur) langsung. Untuk server jarak jauh, buka terminal **di komputer operator**. Ganti `akun@server` dengan akun serta tujuan SSH yang disetujui. Verifikasi identitas server saat pertama kali tersambung.

```sh
ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:8787:127.0.0.1:8787 akun@server
```

Biarkan terminal terbuka, lalu buka URL yang sama di browser operator. Tekan Ctrl+C untuk menutup [terowongan SSH](https://man.openbsd.org/ssh.1). Dashboard memakai sesi bersama tanpa login. Pertahankan alamat `127.0.0.1` dan nomor port yang sama di kedua ujung. Hindari publikasi ke LAN atau internet.

Di ruang uji, pilih **ID > Proses dokumen > Pilih berkas** lalu unggah [PDF latihan](panduan/latihan-docintel.pdf) dari komputer operator. Periksa teks digital, halaman OCR dan jejak Qwen di **Studio alur > Dokumen > Ekstraksi terstruktur**. Cocokkan bukti, setujui versi dan periksa hasil ekspor. Lihat [panduan operator](panduan/panduan-docintel.pdf).

## 6. Pengoperasian harian

Setelah antrean kosong, hentikan layanan dari folder aplikasi.

```sh
docker compose -f compose.local.yaml -f compose.qwen.yaml stop
```

Setelah reboot, jalankan kembali peluncur. Pilih mode dengan image yang telah disiapkan. Tetapkan `export DOCINTEL_QWEN=1` di shell sebelum peluncuran jika Qwen wajib tersedia.

| Tujuan | Perintah |
| --- | --- |
| Deteksi GPU dan izinkan CPU | `sh ./start.sh auto --offline` |
| Gunakan CPU saja | `sh ./start.sh cpu --offline` |
| Wajib GPU | `sh ./start.sh gpu --offline` |
| Verifikasi ulang instalasi GPU aktif | `sh ./setup-gpu.sh --check` |

Cadangkan `pg_data`, `pg_key` dan `app_data` secara konsisten saat layanan berhenti. Simpan sebagai satu set terenkripsi dan uji pemulihannya. Hindari `down -v`.

## Jika ada kendala

| Gejala | Tindakan |
| --- | --- |
| Tidak bisa mengakses Docker | Periksa `sudo systemctl status docker` dan izin akun. Jangan membuka izin soket untuk semua pengguna. |
| Hanya PostgreSQL yang muncul | Jalankan peluncur. Di repositori lengkap, `docker compose up` tanpa opsi hanya memulai basis data pengembangan. |
| `gpu_unavailable` atau `gpu_start_failed` | Ulangi pemeriksaan host dan kontainer pada pilihan B. Periksa driver, VRAM dan ketersediaan image GPU. |
| `qwen` tidak muncul atau belum sehat | Periksa RAM serta kedua berkas GGUF di `models/qwen3-vl-4b/`. Pastikan `DOCINTEL_QWEN` tidak diisi `0`. |
| Port sibuk atau HTTP 403 lewat SSH | Atur `DOCINTEL_PORT=18787` di `.env`, jalankan kembali peluncur dan sesuaikan kedua nomor port SSH serta URL. |
| Mesin baru tanpa internet | Gunakan [paket CPU luring](instalasi-luring.md) atau [paket NVIDIA luring](instalasi-gpu.md#6-instalasi-tanpa-internet). |
