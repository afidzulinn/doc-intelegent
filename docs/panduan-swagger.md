# Panduan API dan Swagger

Swagger UI tersedia di `http://127.0.0.1:8000/docs`. Masuk dengan akun lokal yang sudah diberi izin dokumentasi. Skema OpenAPI memuat 15 operasi aplikasi, termasuk contoh request dan respons, status HTTP, serta izin setiap operasi.

## 1. Siapkan aplikasi

Jalankan perintah ini dari root repositori pada Windows PowerShell. Pemasangan dependensi dan pengunduhan bobot memerlukan jaringan. Swagger melayani aset JavaScript dan CSS dari instalasi lokal setelah itu. [Panduan aset lokal FastAPI](https://fastapi.tiangolo.com/how-to/custom-docs-ui-assets/)

```powershell
python -m venv .venv
$python = '.\.venv\Scripts\python.exe'
& $python -m pip install -e '.[dev]'
npm ci --prefix swagger_portal --ignore-scripts
& $python -m scripts.prepare_models
if (-not (Test-Path -LiteralPath .env)) {
    Copy-Item .env.example .env
}
```

Gunakan PostgreSQL 16. Server perlu memiliki ekstensi pgvector hanya karena migrasi lama `0001` masih membuatnya pada basis data baru; migrasi `0009` menghapusnya lagi. Pilih salah satu cara berikut.

**Docker Compose** menjalankan layanan PostgreSQL dari berkas proyek.

```powershell
docker compose up -d postgres
```

Atur `DATABASE_OWNER_URL` di `.env` sesuai kredensial PostgreSQL. Untuk kredensial contoh di `docker-compose.yml`, nilainya `postgresql+psycopg://postgres:postgres_owner_password@127.0.0.1:5432/docintel`.

**PostgreSQL lokal melalui pgserver** berjalan di terminal tersendiri.

```powershell
@'
import threading
import pgserver
from app.config import settings

server = pgserver.get_server(str(settings.embedded_postgres_dir))
try:
    print(server.get_uri().replace("postgresql://", "postgresql+psycopg://", 1), flush=True)
    threading.Event().wait()
finally:
    server.cleanup()
'@ | .\.venv\Scripts\python.exe -u -
```

Salin URL yang dicetak ke `DATABASE_OWNER_URL` di `.env`. Biarkan terminal database aktif. Untuk instalasi bersama, gunakan nilai kunci JWT, kunci penyimpanan, dan password database milik instalasi tersebut.

## 2. Buat akun dan beri akses

Worker menyiapkan skema dan role database. Jalankan sekali untuk bootstrap, lalu buat akun yang dibutuhkan. CLI meminta password lewat prompt.

```powershell
$python = '.\.venv\Scripts\python.exe'
& $python -m app.worker_main --once
& $python -m scripts.manage_users create viewer-demo --tenant demo --docs-access viewer
& $python -m scripts.manage_users create editor-demo --tenant demo --docs-access editor --permission doc:upload --permission doc:read --permission doc:review --permission search:query
```

| Akses | Yang tersedia di Swagger |
| --- | --- |
| `docs:view` | Buka Swagger UI dan skema OpenAPI untuk membaca dokumentasi. |
| `docs:edit` | Buka Swagger UI dengan **Try it out** serta Swagger Editor untuk menyunting dan mengekspor draf. |

Untuk demo evaluasi dan kurasi dataset, tambahkan akun analis dengan izin `eval:run` dan `dataset:export`:

```powershell
& $python -m scripts.manage_users create analis-demo --tenant demo --docs-access editor --permission doc:read --permission search:query --permission confidential:read --permission eval:run --permission dataset:export
```

Hak API ditetapkan terpisah. Akun contoh editor dapat mengunggah, membaca, meninjau, dan melakukan query pada dokumen yang diizinkan di workspace `demo`. Penghapusan dan pencabutan akses membutuhkan izin `doc:delete` yang diberikan secara eksplisit. Data sensitif dan rahasia mengikuti izin tambahan dalam referensi endpoint.

Untuk akun yang sudah ada, gunakan `python -m scripts.manage_users grant-docs USERNAME viewer` atau `python -m scripts.manage_users grant-docs USERNAME editor` dari virtualenv proyek. Masuk ulang untuk memuat izin baru. CLI menampilkan ID akun yang dipakai saat pencabutan akses.

## 3. Jalankan layanan

Buka terminal terpisah untuk FastAPI dan worker. Gunakan direktori repositori yang sama.

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.api:create_app --factory --host 127.0.0.1 --port 8000
```

```powershell
.\.venv\Scripts\python.exe -m app.worker_main
```

Worker membaca halaman pindaian di CPU secara bawaan. Untuk membaca di kartu grafis, set `OCR_DEVICE=gpu` di `.env` (butuh `onnxruntime-gpu`, lihat README).

## 4. Gunakan Swagger UI dan Editor

1. Buka `http://127.0.0.1:8000/docs` dan masuk. Viewer dapat membuka operasi, contoh, dan skema tanpa formulir eksekusi di Swagger UI.
2. Sebagai editor, buka **Autentikasi → POST /api/v1/auth/login → Try it out**. Isi username dan password akun. Jalankan, lalu salin nilai `access_token`.
3. Klik **Authorize** dan tempel nilai token. Setiap eksekusi endpoint memakai izin API akun itu. Sesi login portal dan token API memiliki cakupan terpisah.
4. Untuk menyunting definisi, klik **Swagger Editor** di bagian atas portal. Editor memuat skema aktif sebagai draf. Gunakan menu **File** untuk mengekspor YAML atau JSON. Terapkan perubahan kontrak pada kode FastAPI melalui proses review repositori.
5. Gunakan **Keluar** untuk menghapus sesi portal. **Logout** di menu **Authorize** menghapus token dari Swagger UI.

### Rute portal

| Method dan path | Akses dan hasil |
| --- | --- |
| `GET /docs` | Viewer dan editor membuka Swagger UI. Pengunjung tanpa sesi diarahkan ke halaman masuk. |
| `GET /docs/login` | Menampilkan formulir masuk. |
| `POST /docs/login` | Menerima `username` dan `password` dari formulir, lalu membuka sesi bagi akun yang memiliki izin dokumentasi. |
| `POST /docs/logout` | Menghapus cookie sesi portal dan mengarahkan browser ke halaman masuk. |
| `GET /docs/editor` | Membuka editor draf bagi pemegang `docs:edit`. |
| `GET /openapi.json` | Mengembalikan skema aktif bagi sesi portal yang sah atau token Bearer dengan izin dokumentasi. |
| `GET /docs/assets/{asset}` | Memuat aset lokal Swagger UI bagi viewer dan editor. |
| `GET /docs/editor/assets/{asset}` | Memuat aset lokal Swagger Editor bagi pemegang `docs:edit`. |

## 5. Alur kerja pertama

Jika perlu PDF sintetis untuk percobaan, buat satu melalui generator repositori.

```powershell
.\.venv\Scripts\python.exe -c "from pathlib import Path; from app.synthetic import generate_digital_certificate_pdf; Path('storage').mkdir(exist_ok=True); Path('storage/sertifikat-demo.pdf').write_bytes(generate_digital_certificate_pdf()[0])"
```

1. Buka **Dokumen → POST /api/v1/documents/batch**, pilih PDF atau foto, lalu jalankan. Simpan `document_id` dari respons `202`. File sudah berada dalam antrean.
2. Buka **GET /api/v1/documents/{document_id}** dengan ID tersebut. `queued` dan `processing` menunjukkan proses masih berjalan. `ready` berarti dokumen siap. Untuk `needs_review`, lihat `fields`, `kk_members`, dan bukti sumber. `failed` menandai kegagalan pemrosesan.
3. Untuk review field, salin ID dari array `fields`. Jika tersedia, buka bukti melalui **GET /api/v1/documents/{document_id}/evidence/{target_id}**. Kirim nilai yang sudah diverifikasi dan alasannya melalui **PATCH /api/v1/documents/{document_id}/review**.
4. Buka **GET /api/v1/documents/{document_id}/flow** untuk melihat langkah yang dilalui dokumen dan lamanya.
5. Buka **Katalog → GET /api/v1/certificate-schemas** untuk melihat field yang dibaca dari tiap jenis sertifikat.

### Ringkasan endpoint

| Method dan path | Izin API | Hasil dan cara pakai |
| --- | --- | --- |
| `GET /health` | Publik | `200` dan status proses API serta mode offline. |
| `POST /api/v1/auth/login` | Kredensial akun | `200` berisi `access_token`. Kredensial salah menghasilkan `401`. |
| `POST /api/v1/documents/batch` | `doc:upload` | `202` dengan job dan ID dokumen. Isi multipart `files` untuk setiap file. |
| `POST /api/v1/documents/{document_id}/versions` | `doc:upload` | `202` dengan ID dan nomor versi baru. Isi multipart `file` untuk satu file pengganti. |
| `GET /api/v1/documents` | `doc:read` | `200` berisi daftar dokumen yang terlihat oleh akun. |
| `GET /api/v1/documents/{document_id}` | `doc:read` | `200` berisi status, halaman, field, dan anggota KK. |
| `GET /api/v1/documents/{document_id}/evidence/{target_id}` | `doc:read` | `200` berisi field atau baris KK dan potongan gambar sumber bila tersedia. |
| `GET /api/v1/documents/{document_id}/file` | `doc:read` dan izin tambahan untuk PII | `200` berisi file biner versi aktif yang sudah dipublikasikan. |
| `PATCH /api/v1/documents/{document_id}/review` | `doc:review` | `200` setelah mengubah nilai field, memvalidasi baris KK, atau mengubah klasifikasi dokumen. |
| `DELETE /api/v1/documents/{document_id}` | `doc:delete` | `200` setelah menghapus data dan blob dokumen tersebut secara permanen. |
| `POST /api/v1/admin/revoke-access` | `doc:delete` | `200` setelah mencabut akun atau izin tertentu dalam workspace yang sama. Kirim `{"user_id":"ID_AKUN","revoked_permissions":["docs:edit"]}` untuk mencabut editor. Akun tetap bisa membuka viewer jika juga memiliki `docs:view`. |

Respons `401` berarti kredensial atau token tidak sah. `403` berarti akses ditolak. `404` juga dapat berarti resource berada di luar cakupan akun. `422` berarti format input atau file gagal validasi.

Akses dokumen PII memerlukan `pii:read_sensitive`. NIK penuh serta unduhan asli KTP/KK memerlukan `pii:read_unmasked`. Dokumen rahasia memerlukan `confidential:read`. Semua izin tetap dibatasi workspace.

Implementasi memakai Swagger UI dan Swagger Editor dengan aset lokal. [Konfigurasi Swagger UI](https://swagger.io/docs/open-source-tools/swagger-ui/usage/configuration/) · [Swagger Editor](https://github.com/swagger-api/swagger-editor)
