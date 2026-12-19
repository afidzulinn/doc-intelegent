# Instalasi DocIntel di komputer dengan GPU NVIDIA

[Panduan siap cetak](panduan/instalasi-gpu.pdf) · [Panduan operator](panduan/panduan-docintel.pdf) · [Kolom dan model Qwen](qwen-vl.md)

Gunakan panduan ini untuk satu instalasi baru pada komputer tepercaya. Pilih **Ubuntu Server 24.04 LTS x86-64** untuk server. Untuk PC Windows 11 x64, gunakan Docker Desktop dengan WSL 2. Jika server tidak terhubung ke internet, siapkan host dengan bantuan tim infrastruktur lalu langsung ke [bagian 6](#6-instalasi-tanpa-internet).

## 1. Pilih jalur instalasi

| Kondisi | Langkah berikutnya |
| --- | --- |
| Server Ubuntu baru | Ikuti bagian 2, kemudian 4 dan 5 |
| PC Windows 11 baru | Ikuti bagian 3, kemudian 4 dan 5 |
| Docker sudah melihat GPU | Ekstrak `docintel-local.zip` dan ikuti bagian 4 |
| Aplikasi sudah berjalan | Gunakan `--check` di bagian 5. Hindari instalasi ulang sebelum mencadangkan data |

**Pembagian kerja.** Worker PP-OCRv5 mobile menjalankan deteksi dan pengenalan dengan ONNX Runtime CUDA. Qwen3-VL-4B-Instruct Q4_K_M memakai CPU dengan empat thread dan satu slot. API dan PostgreSQL memakai CPU. `gpu` di `"device"` pada `/ready` mengacu pada OCR. Mode ini tetap memerlukan persetujuan manusia. Dokumen digital dengan lapisan teks yang baik dapat melewati OCR.

**Kapasitas awal untuk uji satu operator.** Sebagai perkiraan awal, siapkan 8 inti CPU, RAM 32 GB, GPU NVIDIA dengan VRAM 8 GB dan SSD dengan ruang bebas 50 GB di luar penyimpanan dokumen serta cadangan. Ukur penggunaan RAM, VRAM dan waktu per dokumen pada beban sebenarnya. Bobot Qwen dan proyektor sekitar 2,95 GB. Image GPU, pustaka CUDA dan cache build memerlukan tambahan ruang beberapa GB. Python, Node.js, PostgreSQL, CUDA Toolkit dan cuDNN tidak perlu dipasang terpisah di host.

**Batas penggunaan.** Gunakan Docker Engine yang masih didukung, minimal versi 28 untuk menghindari [masalah isolasi port lokal pada versi lama](https://docs.docker.com/engine/network/port-publishing/). Pilih Compose modern dengan `docker compose up --wait`. Pakai daemon Linux amd64 lokal. Pastikan port 8787 kosong. Proyek Compose bernama `docintel-local`. Folder kedua di mesin yang sama dapat memakai volume yang sama. Cek `docker compose ls --all` sebelum memulai. Jika sudah ada instalasi, tinjau bagian 7.

## 2. Server Ubuntu 24.04 LTS

Contoh berikut untuk **server baru** dengan Docker Engine biasa dan akun administrator. Jalankan satu blok per langkah dan berhenti bila ada galat. Lewati komponen yang sudah tersedia. Pada server bersama, koordinasikan pembaruan driver, mulai ulang komputer dan Docker dengan pengelola layanan. Jangan menghapus paket atau menimpa konfigurasi yang dikelola organisasi.

### 2.1 Driver NVIDIA

Jalankan `nvidia-smi`. Jika GPU sudah terlihat dan driver mendukung CUDA 12, lanjut ke 2.2. Pada server baru tanpa driver, gunakan [panduan Ubuntu untuk GPU komputasi](https://ubuntu.com/server/docs/how-to/graphics/install-nvidia-drivers/).

```sh
sudo apt-get update
sudo apt-get install ubuntu-drivers-common
ubuntu-drivers list --gpgpu
sudo ubuntu-drivers install --gpgpu
```

Jika tidak ada driver yang cocok, minta pengelola memilih driver untuk model GPU tersebut. Ikuti petunjuk Secure Boot bila muncul. Setelah memulai ulang server dalam jendela pemeliharaan, jalankan `nvidia-smi` lagi. Lanjutkan jika kartu dan versi driver terlihat.

### 2.2 Docker Engine dan Compose

Jika `docker version` sudah menampilkan klien serta server dan `docker compose version` berhasil, lanjut ke 2.3. Untuk Ubuntu 24.04 amd64 yang bersih, contoh ini mengikuti [repositori resmi Docker](https://docs.docker.com/engine/install/ubuntu/). Periksa paket yang berpotensi konflik pada panduan resmi jika sebelumnya pernah memasang Docker.

```sh
sudo apt-get update
sudo apt-get install ca-certificates curl gnupg unzip
sudo install -d -m 0755 /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod 0644 /etc/apt/keyrings/docker.asc
sudo tee /etc/apt/sources.list.d/docker.sources >/dev/null <<'EOF'
Types: deb
URIs: https://download.docker.com/linux/ubuntu
Suites: noble
Components: stable
Architectures: amd64
Signed-By: /etc/apt/keyrings/docker.asc
EOF
sudo apt-get update
sudo apt-get install docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
sudo systemctl enable --now docker
sudo docker version
sudo docker compose version
```

Contoh selanjutnya memakai akun yang sudah diizinkan mengakses Docker. Jika akses hanya melalui `sudo`, gunakan `sudo docker ...` dan `sudo sh ./setup-gpu.sh` dari folder rilis yang dikendalikan administrator. Jangan memberi semua pengguna akses ke soket Docker. [Hak grup docker setara dengan root](https://docs.docker.com/engine/install/linux-postinstall/).

### 2.3 NVIDIA Container Toolkit

Jika perintah uji di bagian 4 sudah berhasil, lewati langkah ini. Gunakan [repositori stabil NVIDIA](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html). `nvidia-ctk` mengubah konfigurasi daemon Docker. Cadangkan konfigurasi yang sudah ada. Mulai ulang Docker hanya saat layanan lain boleh terganggu.

```sh
sudo apt-get install ca-certificates curl gnupg
sudo install -d -m 0755 /etc/apt/keyrings
sudo curl -fsSL https://nvidia.github.io/libnvidia-container/gpgkey -o /etc/apt/keyrings/nvidia-container.asc
sudo chmod 0644 /etc/apt/keyrings/nvidia-container.asc
sudo tee /etc/apt/sources.list.d/nvidia-container.list >/dev/null <<'EOF'
deb [signed-by=/etc/apt/keyrings/nvidia-container.asc] https://nvidia.github.io/libnvidia-container/stable/deb/amd64 /
EOF
sudo apt-get update
sudo apt-get install nvidia-container-toolkit
sudo nvidia-ctk runtime configure --runtime=docker
sudo systemctl restart docker
```

## 3. PC Windows 11

1. Aktifkan virtualisasi di BIOS/UEFI bila diperlukan. Pasang [driver NVIDIA untuk Windows](https://www.nvidia.com/en-us/drivers/) yang mendukung WSL 2. Jalankan `nvidia-smi` di PowerShell. Driver GPU dikelola Windows. Hindari memasang driver display Linux di WSL sesuai [petunjuk NVIDIA](https://docs.nvidia.com/cuda/wsl-user-guide/index.html).
2. Jika WSL belum ada, buka PowerShell sebagai Administrator, jalankan `wsl --install`, lalu mulai ulang PC. Ikuti [petunjuk Microsoft](https://learn.microsoft.com/en-us/windows/wsl/install). Setelah itu jalankan perintah berikut.

```powershell
wsl --update
wsl --status
wsl --version
```

3. Pasang [Docker Desktop untuk Windows](https://docs.docker.com/desktop/setup/install/windows-install/) sesuai kebijakan organisasi. Jalankan Docker Desktop. Di **Settings > General** aktifkan **Use the WSL 2 based engine** dan gunakan **Linux containers**. Tunggu hingga mesin Docker siap. [Akses GPU Docker Desktop](https://docs.docker.com/desktop/features/gpu/) memerlukan backend WSL 2. Docker Desktop tidak mendukung Windows Server.
4. Buka PowerShell biasa. Lanjut ke bagian 4. Lewati seluruh perintah `apt` dan `nvidia-ctk` Ubuntu.

## 4. Pasang aplikasi dengan internet

Jalankan perintah berikut di mesin target. Uji terakhir mengunduh image Ubuntu kecil dan meminta akses ke satu GPU. Periksa nama GPU pada host dan di dalam kontainer. Jika salah satu gagal, perbaiki host terlebih dahulu. Lihat [contoh uji NVIDIA](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/sample-workload.html).

```sh
nvidia-smi
docker version
docker compose version
docker version --format "{{.Server.Os}}/{{.Server.Arch}}"
docker run --rm --network none --gpus 1 ubuntu:24.04 nvidia-smi
```

Pastikan hasil platform `linux/amd64`. Gunakan folder lokal dengan akses terbatas. Ekstrak paket lengkap. Dari repositori yang sudah terbuka di folder berisi `Dockerfile`, langsung jalankan perintah terakhir untuk OS Anda.

**Ubuntu** dari folder yang berisi ZIP.

```sh
unzip docintel-local.zip
cd docintel-local
sh ./setup-gpu.sh
```

**Windows** dari folder yang berisi ZIP.

```powershell
Expand-Archive -LiteralPath .\docintel-local.zip -DestinationPath .
Set-Location .\docintel-local
.\setup-gpu.cmd
```

Skrip membangun image API/CPU, memeriksa akses CUDA di Docker, mengunduh sekaligus memverifikasi bobot OCR dan Qwen, membangun image worker GPU, lalu menyiapkan PostgreSQL dan llama.cpp. Aplikasi memulai migrasi saat API dijalankan. Worker menguji OCR pada gambar sintetis sebelum menerima antrean. Mode instalasi mewajibkan CUDA dan Qwen. Bila gagal, perbaiki penyebabnya sebelum mengunggah data.

Siapkan akses internet untuk repositori OS, Docker Hub, GHCR, npm, PyPI, Hugging Face dan layanan distribusi berkas terkait saat persiapan. Untuk lingkungan terbatas gunakan bagian 6. Saat memproses dokumen aplikasi memakai model lokal. Profil ini tidak membutuhkan API key AI, berkas `.env` dari instalasi lama, atau instalasi Ollama.

## 5. Verifikasi dan akses dashboard

**Pemeriksaan baca saja** dapat diulang kapan pun dari folder instalasi. Pilih perintah sesuai OS.

| Tujuan | Ubuntu | Windows PowerShell |
| --- | --- | --- |
| Periksa GPU dan Qwen | `sh ./setup-gpu.sh --check` | `.\setup-gpu.cmd --check` |
| Buka status JSON | `curl -fsS http://127.0.0.1:8787/ready` | `Invoke-RestMethod http://127.0.0.1:8787/ready` |

```sh
docker compose -f compose.local.yaml -f compose.qwen.yaml -f compose.gpu.yaml ps
```

| Pemeriksaan | Syarat lulus |
| --- | --- |
| Compose | `db`, `api`, `worker` dan `qwen` berstatus `healthy` |
| [Kesehatan](http://127.0.0.1:8787/health) | `offline_mode` bernilai `true` |
| [Kesiapan](http://127.0.0.1:8787/ready) | `status=ok`, `worker_status=ready`, `device=gpu`, `backend=onnxruntime`, `ocr_files=present`, `fallback_reason=null` |
| Koneksi model | `--check` melaporkan `Qwen3-VL-4B-Instruct` dari worker melalui loopback |
| Pemrosesan | Periksa jejak pada berkas latihan. Model termuat dan proses inferensi berhasil merupakan dua hal yang perlu diuji terpisah |

**PC lokal.** Buka [Dashboard DocIntel](http://127.0.0.1:8787/#/alur) tanpa login dan pilih **ID** jika ingin tampilan Indonesia.

**Server.** Gunakan terowongan [OpenSSH](https://man.openbsd.org/ssh.1) dari PC operator tepercaya dengan akses SSH yang sudah disetujui. Jalankan perintah berikut di PC operator. Ganti `akun@server` dengan tujuan SSH yang sebenarnya. Verifikasi identitas server saat koneksi pertama. Biarkan terminal tetap terbuka.

```sh
ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:8787:127.0.0.1:8787 akun@server
```

Buka URL dashboard yang sama di PC operator. Tekan Ctrl+C untuk menutup terowongan. Kedua nomor port harus cocok dengan `DOCINTEL_PORT` karena aplikasi memeriksa Host dan Origin. Pertahankan binding 127.0.0.1. Jangan membuka 8787 ke LAN atau internet. Sesi bersama bisa melihat data sensitif. Gunakan akses per orang dan nonaktifkan sesi bersama sebelum menyediakan layanan untuk banyak pengguna.

**Uji penerimaan.** Di lingkungan uji, buka **Proses berkas > Dokumen** dan unggah [latihan-docintel.pdf](panduan/latihan-docintel.pdf). Unggahan menambah satu dokumen sintetis. Periksa halaman teks digital serta halaman yang memerlukan OCR. Buka **Ekstraksi terstruktur** dan pastikan Qwen selesai pada halaman yang dianalisis. Periksa apakah `gpu_fallback_pages` bertambah. Cocokkan bukti, lakukan persetujuan lalu uji unduhan hasil. Gunakan berkas sintetis saja sebelum akses, pencadangan dan hasil uji disetujui tim. Uji ini mengukur fungsi. Pengukuran akurasi membutuhkan dokumen berlabel.

## 6. Instalasi tanpa internet

Gunakan mesin persiapan tepercaya dengan Docker Linux amd64 dan akses unduhan yang diizinkan. Gunakan folder rilis bersih tanpa `.env` atau penggantian nama image. Mesin persiapan bisa membangun image GPU tanpa memasang kartu. GPU fisik diperlukan saat uji penerimaan di target.

**A. Mesin persiapan.** Buka terminal Linux di dalam `docintel-local` hasil ekstraksi ZIP yang sama. Jalankan satu per satu dan hentikan jika ada yang gagal.

```sh
docker compose -f compose.local.yaml run --rm -T --no-deps models
docker compose -f compose.local.yaml run --rm -T --no-deps qwen-models
docker compose -f compose.local.yaml build api
docker compose -f compose.local.yaml -f compose.gpu.yaml build worker
docker compose -f compose.local.yaml -f compose.qwen.yaml pull db qwen
docker compose -f compose.local.yaml run --rm -T --no-deps --pull never verify-models
ref=$(docker compose -f compose.local.yaml -f compose.qwen.yaml config --images qwen)
docker image inspect "$ref" --format '{{.Id}}'
docker image tag "$ref" docintel-qwen:bb30a85b3f19
docker image save -o ../docintel-gpu.tar docintel-local:cpu docintel-local:gpu postgres:16 docintel-qwen:bb30a85b3f19
tar -cf ../docintel-models.tar models/paddleocr/official_models/PP-OCRv5_mobile_det models/paddleocr/official_models/latin_PP-OCRv5_mobile_rec models/paddleocr/official_models/PP-LCNet_x1_0_textline_ori models/qwen3-vl-4b
cd ..
sha256sum docintel-local.zip docintel-gpu.tar docintel-models.tar > docintel-gpu.sha256
```

Gunakan [docker image save](https://docs.docker.com/reference/cli/docker/image/save/) dan [docker image load](https://docs.docker.com/reference/cli/docker/image/load/) untuk membawa image beserta tag lokal. Tag lokal tetap bisa digunakan jika penyimpanan Docker tujuan kehilangan digest saat impor. Pindahkan tiga arsip dan manifes melalui media yang disetujui. Pastikan folder model hanya memuat artefak rilis.
**B. Mesin tujuan.** Verifikasi checksum berdasarkan manifes yang diterima dari pengelola melalui jalur tepercaya. Gunakan folder baru. Pastikan driver, Docker, Compose dan dukungan GPU sudah terpasang lebih dulu. Jangan memindahkan data, kunci atau volume dari mesin persiapan. Langkah `docker image load` memuat nama image yang tercantum dalam arsip. Periksa konflik dengan layanan yang ada terlebih dahulu.

Ubuntu dari direktori berisi tiga arsip dan manifes.

```sh
sha256sum -c docintel-gpu.sha256
```

Pastikan ketiga arsip berstatus `OK` sebelum melanjutkan.

```sh
unzip docintel-local.zip
docker image load -i docintel-gpu.tar
cd docintel-local
tar -xf ../docintel-models.tar
echo 'DOCINTEL_QWEN_IMAGE=docintel-qwen:bb30a85b3f19' > .env
sh ./setup-gpu.sh --offline
```

Windows PowerShell dari direktori berisi tiga arsip dan manifes.

```powershell
Get-FileHash .\docintel-local.zip, .\docintel-gpu.tar, .\docintel-models.tar -Algorithm SHA256 | Format-List
Get-Content .\docintel-gpu.sha256
```

Bandingkan setiap SHA-256. Jika semua cocok, lanjutkan.

```powershell
Expand-Archive -LiteralPath .\docintel-local.zip -DestinationPath .
docker image load -i .\docintel-gpu.tar
Set-Location .\docintel-local
tar -xf ..\docintel-models.tar
Set-Content -Encoding ascii -Path .env -Value 'DOCINTEL_QWEN_IMAGE=docintel-qwen:bb30a85b3f19'
.\setup-gpu.cmd --offline
```

Baris `.env` di atas khusus instalasi baru. Jika file sudah ada, gabungkan pengaturan lewat editor dan jangan menimpa pengaturan lain. Simpan pengaturan ini selama menggunakan salinan image luring. Untuk rilis lain, sesuaikan tag dengan digest rilis. Gunakan selalu `--offline` saat tag lokal aktif agar Docker tidak mencoba mengambilnya dari registry. Skrip memverifikasi SHA-256 enam berkas OCR dan dua berkas Qwen sebelum menjalankan aplikasi. Ulangi bagian 5.

## 7. Operasi dan pemulihan

| Kebutuhan | Ubuntu | Windows PowerShell |
| --- | --- | --- |
| Setelah reboot, wajib GPU | `sh ./start.sh gpu --offline` | `.\start.cmd gpu --offline` |
| Otomatis, boleh beralih ke CPU | `sh ./start.sh auto --offline` | `.\start.cmd auto --offline` |
| CPU sementara | `sh ./start.sh cpu --offline` | `.\start.cmd cpu --offline` |

Untuk mengharuskan Qwen saat memulai ulang, tetapkan `export DOCINTEL_QWEN=1` di terminal Linux atau `$env:DOCINTEL_QWEN='1'` di PowerShell sebelum menjalankan `start`. Mode bawaan mendeteksi kedua bobot. Jalankan `setup-gpu` dengan `--check` setelah mulai. Konfigurasi standar tidak menjadwalkan mulai ulang otomatis setelah reboot.

Untuk berhenti, hentikan unggahan dan tunggu antrean kosong, lalu jalankan perintah berikut.

```sh
docker compose -f compose.local.yaml -f compose.qwen.yaml -f compose.gpu.yaml stop
```

**Cadangan.** Sebelum pembaruan, simpan versi aplikasi, konfigurasi, model dan cadangan konsisten saat layanan berhenti. Lindungi volume `pg_data`, `pg_key` serta `app_data` sebagai satu set terenkripsi dengan akses terbatas. `app_data` mencakup kunci aplikasi dan dokumen. Uji pemulihan terpisah. Jangan gunakan `down -v` atau pembersihan volume. Migrasi database berjalan maju. Untuk memulihkan versi lama, kembalikan juga cadangan yang sesuai.

| Gejala | Langkah pemeriksaan |
| --- | --- |
| Docker tidak tersambung | Nyalakan Docker Desktop atau cek `sudo systemctl status docker`. Pastikan klien memakai daemon lokal dan berizin |
| `gpu_unavailable` | Bandingkan `nvidia-smi` di host dan kontainer. Periksa WSL 2 atau NVIDIA Container Toolkit. Dalam mode luring, pastikan image CPU tersedia untuk pemeriksaan |
| `gpu_start_failed` | Cek `docker image ls`, ruang disk, kecocokan driver CUDA 12 dan memori GPU. Jalankan `start` dengan `gpu --offline` untuk melihat kegagalan tanpa perpindahan otomatis |
| `device=cpu` atau `worker_status=unavailable` | Tunggu hingga worker sehat. Mode GPU wajib tidak lulus pada CPU. Setelah memperbaiki penyebabnya, jalankan kembali peluncur. Bila GPU wajib gagal, API dan DB mungkin masih aktif |
| `gpu_fallback_pages` naik | Beberapa halaman diulang pada CPU karena memori GPU. Periksa pemakaian GPU lain dan ukur pada dokumen uji. Batas bawaan `DOCINTEL_GPU_MEMORY_MB=3072` berlaku per sesi ONNX |
| Qwen lambat atau gagal | Periksa RAM, ruang disk, dua berkas GGUF dan kesehatan `qwen`. Tunggu pemuatan awal di disk lambat. Periksa `/ready` dan `--check` kembali. Anggaran Qwen bawaan 90 detik untuk maksimal tiga halaman awal per dokumen |
| Checksum salah | Hentikan proses, simpan berkas bermasalah untuk pemeriksaan, siapkan kembali salinan terverifikasi dari sumber resmi |
| Port 8787 sibuk | Atur `DOCINTEL_PORT=18787` di `.env` pada folder proyek, mulai lagi dan sesuaikan kedua port SSH serta URL browser |
| HTTP 403 saat membuka dashboard | Gunakan `http://127.0.0.1:8787/#/alur` sesuai port yang dipilih. Periksa terowongan dan asal permintaan |

Catat versi rilis, hasil pemeriksaan, durasi dan jumlah halaman yang dialihkan ke CPU. Hindari menyimpan teks dokumen, gambar, nomor identitas, token atau isi berkas konfigurasi di tiket dukungan.
