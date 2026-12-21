# Baca ulang visual untuk NIK pada KTP

Profil opsional ini menambahkan [PaddleOCR-VL-1.6](https://huggingface.co/PaddlePaddle/PaddleOCR-VL-1.6-GGUF/tree/511b09642bb324401f15f97cc23bc67e8f0a291d) di CPU. Qwen tetap membaca halaman melalui port internal 18086. PaddleOCR-VL memeriksa potongan gambar melalui port internal 18087. Kedua model berbagi loopback terisolasi dengan worker. Tidak ada port model yang dipublikasikan.

## Aktifkan di Windows PowerShell

Langkah ini untuk instalasi [DocIntel dengan Qwen](../qwen-vl.md) yang sudah berjalan di CPU. Buka PowerShell di folder proyek. Persiapan pertama membutuhkan internet untuk mengambil dua berkas sekitar 1,82 GB. Pengunduh memeriksa SHA-256 dan memakai ulang berkas yang cocok. Sediakan juga RAM untuk kedua model. Pada mesin luring, siapkan berkas di mesin lain dan salin folder `models/vlm/PaddleOCR-VL-1.6/` yang sudah diverifikasi.

```powershell
$vlm = @('-f','compose.local.yaml','-f','compose.qwen.yaml','-f','compose.vlm.yaml')
docker compose @vlm run --rm -T --no-deps vlm-models
```

Lanjutkan hanya setelah kedua berkas lolos pemeriksaan. Tunggu antrean kosong karena Compose akan membuat ulang API dan worker. Pada host yang sudah memakai worker GPU, tambahkan `$vlm += @('-f','compose.gpu.yaml')` sebelum menjalankan perintah berikut. Profil ini mempertahankan pilihan perangkat yang disebutkan dalam berkas Compose. Deteksi otomatis hanya dilakukan oleh peluncur utama.

```powershell
docker compose @vlm up -d --no-build --pull never --wait --wait-timeout 300 worker
docker compose @vlm ps
```

Pastikan `paddle-vl`, `qwen`, `api`, `db` dan `worker` sehat. Gunakan kembali perintah `up` dengan daftar berkas yang sama setelah memulai ulang. Jika membuka terminal baru, tetapkan lagi `$vlm`. Peluncur biasa tidak menyertakan profil tambahan ini.

## Periksa pemakaian

Perintah berikut memeriksa konfigurasi worker, berkas, nama model dan dukungan gambar tanpa mengirim dokumen.

```powershell
@'
import http.client, json
from app.config import settings
from app.agentic.tools import capabilities
assert settings.agent_mode != "off" and settings.agent_local_vlm_port == 18087
assert any(c.action == "local_visual" and c.available for c in capabilities(settings))
conn = http.client.HTTPConnection("127.0.0.1", 18087, timeout=5)
conn.request("GET", "/v1/models")
info = json.load(conn.getresponse())
assert [m["id"] for m in info["data"]] == ["PaddleOCR-VL-1.6"]
assert any("multimodal" in m.get("capabilities", []) for m in info["models"])
print("PaddleOCR-VL siap")
'@ | docker compose @vlm exec -T worker python -
```

Untuk memeriksa pemakaian aktual, proses versi baru KTP sintetis yang dipindai. Pada **Detail lengkap**, buka riwayat OCR adaptif dan cari **Check with vision model** dalam bahasa Inggris. `/ready` hanya melaporkan kesiapan Qwen dan pembaca dasar.

- Agen mempertimbangkan pemeriksaan visual jika NIK tidak valid atau tanggal lahir tidak cocok dan area NIK dapat dipotong dengan aman. Agen melewati PDF teks digital, area yang tidak layak, atau kasus yang sudah terselesaikan. Bidang jenis kelamin dan golongan darah tidak memakai jalur ini.
- Profil menaikkan batas putaran dan batas percobaan tanpa perbaikan menjadi empat untuk seluruh worker. Ini memberi kesempatan bagi tahap visual setelah dua percobaan pada potongan dan satu OCR alternatif. Batas waktu, konflik atau anggaran lain tetap bisa menghentikan proses lebih awal. Pemrosesan dapat memakan waktu lebih lama.
- Keluaran VLM untuk NIK hanya menjadi bahan pemeriksaan. Sistem tidak menyimpan atau menyarankan angka hasil generasi sebagai NIK. Persetujuan petugas tetap wajib.

## Nonaktifkan kembali

Saat antrean kosong, gunakan peluncur semula dan hentikan layanan tambahan. Pertahankan volume serta bobot.

```powershell
.\start.cmd auto --offline
if ($LASTEXITCODE -eq 0) { docker compose @vlm stop paddle-vl }
```
