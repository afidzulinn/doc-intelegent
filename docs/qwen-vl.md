# Ekstraksi terstruktur dengan Qwen3-VL lokal

18 Desember 2026 · DocIntel · Kontrak `structured-1`

DocIntel dapat memakai **Qwen3-VL-4B-Instruct** untuk mengusulkan isian dari teks dan gambar. Aplikasi menetapkan nama kolom terlebih dahulu. Petugas memeriksa bukti sebelum versi tersebut tersedia bagi sistem penerima. Unduh [kamus 64 kolom](kolom-dokumen.csv) untuk menelusuri sumber setiap nilai. Alur verifikasi wajib juga dapat memakai [aturan dokumen umum dan pembacaan ulang selektif](agentic-ocr/alur-dokumen-umum.md) tanpa Qwen.

## Mulai dengan Docker

Untuk komputer baru yang diizinkan mengunduh model, jalankan dari folder proyek. Langkah ini memerlukan internet saat persiapan. Aplikasi memproses dokumen secara lokal.

```sh
docker compose -f compose.local.yaml run --rm --no-deps models
docker compose -f compose.local.yaml run --rm --no-deps qwen-models
```

Pengunduh Qwen memeriksa SHA-256 bobot dan proyektor. Kedua berkas berjumlah 2.951.255.968 byte. Sisakan ruang tambahan untuk image Docker dan memori inferensi. Berkas yang sudah cocok dapat dipakai ulang. Lokasi model adalah `models/qwen3-vl-4b/`. Bobot tidak ikut dalam ZIP sumber.

| Lingkungan | Jalankan | Jika seluruh image dan model sudah tersedia |
| --- | --- | --- |
| Windows PowerShell | `.\start.cmd` | `.\start.cmd auto --offline` |
| Linux atau macOS | `sh ./start.sh` | `sh ./start.sh auto --offline` |

Gunakan peluncur agar kedua berkas Qwen terdeteksi. Peluncur menambahkan `compose.qwen.yaml` jika keduanya tersedia. Untuk instalasi luring, siapkan juga image llama.cpp yang tercantum pada file tersebut. Mode CPU untuk Qwen menjaga ruang VRAM bagi PaddleOCR. Peluncur menguji NVIDIA untuk worker OCR saat memilih perangkat otomatis. Memilih GPU untuk OCR tidak memindahkan Qwen ke GPU.

Buka [Agentic OCR](http://127.0.0.1:8787/#/alur) di komputer tepercaya. Pilih **ID** untuk mengikuti istilah di bawah. Untuk layanan dengan port khusus, buka port layanan tersebut. Instans lokal menggunakan sesi operator bersama. Batasi akses jaringan. Untuk audit per petugas gunakan identitas operator terpisah pada lingkungan operasional.

1. Di **Proses berkas → Aturan**, pilih jenis dokumen dan buka **Kolom basis data**. Cocokkan nama tampilan dan kolom dengan [kamus CSV](kolom-dokumen.csv). Nama kolom berlaku tetap untuk versi skema ini.
2. Di **Dokumen**, pilih **Unggah dan proses**. Gunakan satu identitas atau satu keluarga per berkas. Tinjau jenis, halaman, dan bagian **Ekstraksi terstruktur**. Entri gambar dan teks menunjukkan jalur model. Isian yang disisihkan tidak langsung digunakan.
3. Pilih **Periksa jejak dan bukti**, kemudian **Lihat bukti di Dokumen**. Cocokkan isian dengan pratinjau halaman. Nilai tanpa bukti yang memadai boleh tetap kosong. Untuk KK, buka **Isian anggota** pada baris yang benar, simpan koreksi lalu verifikasi kembali baris tersebut. Gunakan kontrol NIK khusus untuk nomor identitas.
4. Kembali ke **Agentic OCR**. Jika semua halangan selesai, tandai bahwa bukti sudah diperiksa dan pilih **Setujui dan teruskan**. Buka **Unduh hasil per kolom (JSON)** untuk hasil terstruktur. Koreksi atau penggantian versi membatalkan akses ke hasil sebelumnya. Sistem penerima bertanggung jawab memperbarui salinan yang sudah diambil.

## Dari halaman ke kolom

```mermaid
flowchart LR
    A[Dokumen] --> B{Per halaman}
    B --> C[Teks PDF]
    B --> D[PaddleOCR dan gambar]
    C --> E[Identifikasi jenis dan pilih skema]
    D --> E
    E --> G[Ekstraktor khusus dan aturan lokal]
    G --> F[Qwen lokal bila aktif]
    F --> H[Pencocokan bukti]
    G --> H
    H --> K[Periksa bukti dan baca ulang area bila perlu]
    K --> I[Validasi dan tinjauan]
    I -->|Disetujui| J[View PostgreSQL dan API]
    I -->|Koreksi| H
```

Orkestrator membaca halaman, menjalankan ekstraktor khusus, lalu memakai klasifikasi halaman untuk memilih usulan tambahan. Jika aktif, Qwen menerima teks digital atau gambar beserta teks OCR dan daftar isian yang diizinkan. Profil ini memakai keluaran JSON terkendali. Anggaran halaman menghitung panggilan model. Halaman kosong atau jenis halaman yang tidak cocok dilewati. LangGraph kemudian memeriksa kemungkinan pembacaan ulang pada area yang didukung. Aplikasi mengendalikan verifikasi dan penyerahan akhir.

Setiap usulan harus cocok dengan kata-kata sumber, berada pada satu baris dan mempunyai lokasi yang sah. Nama berulang dapat dipasangkan dengan label kepala keluarga bila lokasinya unik. Kolom anggota hanya bisa diisi untuk satu baris yang sudah ditemukan oleh pembaca KK. Usulan yang meragukan, berulang atau tanpa bukti disisihkan. Nilai yang sudah ada dipertahankan. Model tidak menerima wewenang menulis SQL, menghasilkan nomor identitas, atau menyetujui hasil. Skor berasal dari pembacaan sumber. Skor tersebut belum dikalibrasi sebagai probabilitas kebenaran.

## Kontrak PostgreSQL

Sumber data tetap `extracted_fields` untuk pasangan nama dan nilai, serta `kk_members` untuk baris anggota. Migrasi `0013_structured_output` menambah enam kolom anggota dan enam *view* PostgreSQL. View memproyeksikan nilai saat dibaca sehingga koreksi dapat menahan hasil lama tanpa menggandakan salinan identitas. Nama kolom dan tabel ditetapkan dalam kode.

| Jenis | View | Kolom bisnis | Contoh |
| --- | --- | ---: | --- |
| KTP | `hasil_ktp` | 19 | `nik`, `nama`, `tanggal_lahir`, `alamat`, `rt_rw`, `berlaku_hingga` |
| KK, satu keluarga | `hasil_kk` | 10 | `nomor_kk`, `nama_kepala_keluarga`, `desa_kelurahan`, `kode_pos` |
| KK, satu anggota | `hasil_kk_anggota` | 17 | `nama_lengkap`, `nik`, `status_hubungan`, `pendidikan`, `nama_ibu` |
| NPWP | `hasil_npwp` | 6 | `nomor_npwp`, `nama_wajib_pajak`, `kpp` |
| Sertifikat | `hasil_sertifikat` | 5 | `tipe_sertifikat`, `nomor_sertifikat`, `penerbit` |
| Umum | `hasil_dokumen_umum` | 7 | `nomor_dokumen`, `tanggal_dokumen`, `perihal`, `total`, `mata_uang` |

Gunakan gabungan `tenant_id`, `document_id`, dan `version_id`. Untuk anggota tambahkan `row_index`. Jangan menghubungkan anggota berdasarkan kemiripan nama. Seluruh kolom bisnis bertipe teks sehingga nol awal tetap utuh. Isian kosong menghasilkan `null` dan status `tidak_ditemukan` pada `field_status`. Field terverifikasi di luar daftar umum seperti atribut subtipe sertifikat masuk ke objek `tambahan`. Jenis yang belum dikenali memerlukan penanganan petugas dan tidak mempunyai view keluaran.

| API lokal | Peran |
| --- | --- |
| `GET /api/v1/workflow/rules/{kind}` | Baca `mapping`, `review_locked` dan konfigurasi model |
| `GET /api/v1/documents/{id}/workflow` | Lihat status, halangan, jumlah usulan dan waktu model pada `run.structured` |
| `PATCH /api/v1/documents/{id}/workflow/{version_id}/members/{member_id}` | Koreksi satu kolom anggota dengan parameter `column` dan `value`. NIK memakai jalur review identitas |
| `POST /api/v1/documents/{id}/workflow/{version_id}/approve` | Keputusan manusia atas versi yang telah diperiksa |
| `GET /api/v1/documents/{id}/structured/{version_id}` | Ambil `record` dan, pada KK, `members` berurutan. HTTP 409 menandakan hasil versi itu belum atau sudah tidak tersedia |

API hasil memerlukan izin `doc:read`, `pii:read_sensitive`, `pii:read_unmasked` dan `confidential:read`. Akses tetap dibatasi per tenant oleh PostgreSQL melalui [security_invoker](https://www.postgresql.org/docs/16/sql-createview.html). Untuk integrasi, gunakan API dengan token berizin. Hindari akses aplikasi melalui akun pemilik basis data.

## Riset dan pilihan model

| Kandidat | Alasan mempertimbangkan | Keputusan |
| --- | --- | --- |
| [Qwen3-VL-4B-Instruct](https://huggingface.co/Qwen/Qwen3-VL-4B-Instruct) | Masukan teks dan gambar, pembacaan dokumen multibahasa, serta [bobot GGUF resmi](https://huggingface.co/Qwen/Qwen3-VL-4B-Instruct-GGUF/tree/main) | Dipakai untuk uji CPU dengan Q4_K_M dan proyektor Q8_0 |
| [Qwen3.5-4B dan 9B](https://huggingface.co/Qwen/Qwen3.5-4B) | Pada tabel resmi, 4B dan 9B meraih 85,0 dan 89,2 di OCRBench serta 54,2 dan 57,7 di MMLongBench-Doc | Pembanding untuk dokumen panjang. Ukur kembali pada mesin tujuan dengan kuantisasi yang dipilih |
| [Qianfan-OCR](https://huggingface.co/baidu/Qianfan-OCR) | Baidu melaporkan rerata 87,9 untuk modelnya dan 83,5 untuk Qwen3-4B-VL pada lima pengujian ekstraksi isian | Pembanding spesialis bila tabel dan formulir beragam mendominasi pekerjaan |

Ketiga kelompok skor mengukur tugas berbeda. Hasil vendor tidak menunjukkan akurasi pada KTP dan KK Indonesia. Pemilihan awal Qwen mempertimbangkan preferensi pengguna, kebutuhan luring dan kapasitas mesin. Lakukan pengujian pembanding pada dokumen berlabel independen sebelum memilih model untuk operasi.

### Hasil uji sintetis pada Docker CPU

| Berkas uji | Jalur Qwen | Pemeriksaan terpilih | Waktu panggilan model |
| --- | --- | --- | ---: |
| Gambar formulir umum | Gambar dan OCR | 2 dari 2 nilai cocok. HTTP 409 sebelum persetujuan dan 200 sesudahnya | 42,604 detik |
| PDF KTP sintetis | Teks digital | 3 dari 3 nilai terpilih cocok | 40,293 detik |
| PDF KK sintetis | Teks digital | 2 dari 2 nilai keluarga terpilih cocok dan 2 anggota terpisah | 31,692 detik |

Satu pengamatan per berkas pada putaran integrasi awal. Hasil mencakup aturan dan pembaca khusus. Angka tersebut tidak mengukur akurasi Qwen secara terpisah, kualitas semua kolom, atau latensi p95. Dalam uji masukan teks terpisah, model juga mengusulkan satu nilai tambahan di luar dua isian acuan. Itulah alasan pemeriksaan bukti tetap wajib.

Pada putaran kedua, uji KTP dan KK mencakup persetujuan versi dan pembacaan ulang hasil dari API terstruktur. Ketiga isian acuan KTP serta ketiga isian acuan KK cocok. Dua baris anggota keluar dalam urutan yang sesuai. Uji unit terpisah mencakup nama kepala keluarga yang terulang pada tabel, lokasi baris ambigu, penggantian versi, pencabutan persetujuan setelah koreksi, dan pembatasan akses lintas tenant.

Untuk pengujian berikutnya, gunakan rancangan [ExtractBench](https://github.com/run-llama/ExtractBench) sebagai rujukan. Pisahkan KTP, KK, NPWP, sertifikat, formulir digital, foto miring dan pindai buram. Bandingkan jalur dasar dengan jalur Qwen pada berkas yang sama. Catat kecocokan persis tiap isian, kesalahan pasangan anggota, nilai tambahan tanpa bukti, tingkat koreksi, durasi review serta latensi p50/p95. Simpan hanya metrik agregat. Satu nomor identitas salah tidak boleh tersamarkan oleh banyak isian mudah.

## Operasi dan batas penggunaan

- Profil Docker memeriksa maksimal tiga halaman pertama dengan anggaran Qwen 90 detik per dokumen. Pembaca dasar tetap mengolah semua halaman. Saat model gagal, waktu habis, atau bukti tidak tersedia, periksa jejak halaman. Sistem tetap menahan versi untuk tinjauan.
- Profil CPU Qwen menggunakan empat thread, satu slot, konteks 4.096 token dan maksimal 1.024 token keluaran. Input teks model dibatasi 3.800 karakter per halaman. Formulir panjang memerlukan uji kelengkapan khusus.
- Gunakan `DOCINTEL_QWEN=0` di lingkungan terminal untuk memulai tanpa Qwen, atau `DOCINTEL_QWEN=1` untuk mewajibkan layanan. Peluncur membaca variabel ini dari terminal. `DOCINTEL_REQUIRE_REVIEW=true` adalah setelan bawaan Docker. Aktifnya Qwen selalu mengunci persetujuan manual.
- Untuk memeriksa atau menghentikan layanan dengan Qwen, jalankan `docker compose -f compose.local.yaml -f compose.qwen.yaml ps` atau ganti `ps` dengan `stop` dalam proyek yang sama. Pertahankan volume dan kunci penyimpanan.
- Jenis dokumen baru memerlukan skema versi baru, contoh berlabel, aturan validasi, migrasi view, dan tes persetujuan. Faktur serta rekening koran belum memiliki kolom khusus.
