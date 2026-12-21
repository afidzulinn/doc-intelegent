# Ekstraksi terstruktur dengan Qwen3-VL lokal

21 Desember 2026 · DocIntel · Kontrak `structured-1`

DocIntel dapat memakai **Qwen3-VL-4B-Instruct** untuk mengusulkan isian dari teks dan gambar. Aplikasi menetapkan nama kolom terlebih dahulu. Petugas memeriksa bukti sebelum versi tersebut tersedia bagi sistem penerima. Unduh [kamus 64 kolom](kolom-dokumen.csv) untuk menelusuri sumber setiap nilai. Alur verifikasi wajib juga dapat memakai [aturan dokumen umum dan pembacaan ulang selektif](agentic-ocr/alur-dokumen-umum.md) tanpa Qwen.

## Mulai dengan Docker

Di PC baru, kode proyek dan model harus tersedia di mesin yang menjalankan Docker. Git dan ZIP hanya membawa kode serta dokumentasi. Dari folder proyek, pilih perintah sesuai sistem operasi. Pada instalasi aktif, tunggu antrean kosong sebelum mengganti image.

| Lingkungan | Persiapan dengan internet | Pemakaian luring dengan image dan model yang sudah siap |
| --- | --- | --- |
| Windows PowerShell | `.\start.cmd auto --setup-qwen` | `.\start.cmd auto --offline` |
| Linux x86-64 | `sh ./start.sh auto --setup-qwen` | `sh ./start.sh auto --offline` |
| macOS atau Linux ARM64 | `sh ./start.sh cpu --setup-qwen` | `sh ./start.sh cpu --offline` |

Opsi `--setup-qwen` menyiapkan PP-OCRv5 Mobile, bobot Qwen dan proyektor visual. Pengunduh memeriksa SHA-256, memakai kembali berkas yang cocok dan dapat meneruskan unduhan parsial yang terputus. Dua berkas di `models/qwen3-vl-4b/` berukuran total sekitar 2,95 GB. Jika pemeriksaan integritas gagal, periksa berkas yang disebutkan dan simpan terpisah sebelum mengulangi pemasangan. Jangan ganti bobot ketika aplikasi sedang memproses dokumen.

Untuk mesin tanpa internet, ikuti [panduan luring](instalasi-luring.md) agar image dan model tersedia sebelum mulai. Jangan gabungkan `--setup-qwen` dan `--offline`. Keduanya menangani tahap yang berbeda. Peluncur biasa mendeteksi kedua berkas Qwen secara otomatis. Mode `auto` mencoba NVIDIA untuk OCR dan memakai CPU jika perlu. Qwen pada konfigurasi ini selalu memakai CPU.

## Periksa kesiapan

Buka [status Docker](http://127.0.0.1:8787/ready). `status=ok` mengonfirmasi API dan basis data. Periksa juga `worker_status=ready`, `ocr_files=present`, `device` dan objek `qwen`. Di Windows gunakan `(Invoke-RestMethod http://127.0.0.1:8787/ready).qwen`. Di Linux atau macOS gunakan `curl -fsS http://127.0.0.1:8787/ready`.

| Nilai `qwen.status` | Arti dan tindakan |
| --- | --- |
| `ready` | Worker mengenali Qwen3-VL-4B-Instruct dengan dukungan gambar. Periksa jejak dokumen untuk memastikan pemakaian pada halaman tertentu. |
| `missing_files` | `weights` dan `projector` menunjukkan ketersediaan masing-masing berkas. Jika salah satunya `false`, siapkan ulang dari folder proyek yang dipakai Docker. |
| `disabled` | Berkas ada, tetapi layanan dinonaktifkan. Periksa `DOCINTEL_QWEN` dan jalankan ulang peluncur. |
| `worker_unavailable` atau `unverified` | Tunggu worker selesai memulai. Jika tetap muncul, pastikan API dan worker berasal dari versi kode yang sama. |
| `unavailable`, `wrong_model` atau `vision_unavailable` | Periksa layanan Qwen, nama model dan proyektor pada `compose.qwen.yaml`. Pastikan worker dan Qwen berjalan bersama. |

Worker memeriksa identitas dan kemampuan model melalui loopback tanpa mengirim dokumen. Laporan diperbarui setiap sekitar 15 detik saat menganggur dan setelah pekerjaan selesai. Laporan yang berumur lebih dari 240 detik diabaikan. Pemeriksaan rutin hanya melihat keberadaan berkas dan respons layanan. Pemeriksaan SHA-256 dilakukan saat persiapan.

## Periksa hasil dokumen

1. Buka [Proses dokumen](http://127.0.0.1:8787/#/alur), lalu **Pilih berkas**. Gunakan satu identitas atau satu keluarga per berkas. Batasi akses ke komputer tepercaya karena sesi operator lokal digunakan bersama.
2. Di hasil dokumen baru, perhatikan jumlah halaman yang selesai dibaca Qwen dan jumlah isian yang ditambahkan untuk diperiksa. Angka nol dapat terjadi ketika aturan lokal sudah mengisi semua nilai atau bukti usulan kurang kuat. Isian tambahan ini dihitung sebelum koreksi petugas.
3. Buka **Studio alur** dari hasil. Di **Dokumen → Ekstraksi terstruktur**, periksa masukan dan status per halaman. Di **Aturan**, lihat status model saat panel dibuka, pilih jenis dokumen dan buka **Kolom basis data**. Cocokkan dengan [kamus kolom](kolom-dokumen.csv).
4. Bandingkan setiap isian dengan gambar sumber. Gunakan **Sesuai dengan sumber** atau **Simpan koreksi**. Melalui **Detail lengkap**, periksa baris anggota KK dan tandai nilai yang terlewat. Negara tujuan pengiriman dan tujuan pembiayaan memerlukan bukti masing-masing. Hal serupa berlaku untuk tanggal dokumen dan jatuh tempo.
5. Centang konfirmasi setelah seluruh hasil diperiksa, lalu pilih **Setujui dan teruskan**. Pilih **Unduh hasil** atau gunakan **Unduh hasil per kolom (JSON)** di Studio. Koreksi atau penggantian versi menahan keluaran sampai disetujui kembali. Dokumen lama perlu diproses sebagai versi baru agar jejaknya menggunakan model dan aturan terbaru.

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

### Uji integrasi pada 21 Desember 2026

Di Docker CPU, pembaca gambar menyelesaikan satu formulir sintetis dengan tujuh isian acuan. Pada percobaan pertama, Qwen menempatkan negara tujuan pada dua kolom dan melewatkan batas akhir pembayaran. Enam nilai cocok. Setelah perbaikan aturan, tujuh nilai cocok pada JSON yang disetujui. Empat diisi aturan lokal dan tiga ditambahkan Qwen. Semua memiliki lokasi sumber. Sistem menahan ekspor sebelum persetujuan petugas.

Angka tersebut berasal dari pengujian ulang satu contoh yang dipakai memperbaiki aturan. Pengukuran akurasi memerlukan dokumen lain dengan label independen. Pengujian ini menggunakan CPU untuk OCR dan Qwen karena Docker di WSL tidak mendeteksi adaptor NVIDIA.

## Operasi dan batas penggunaan

- Profil Docker memeriksa maksimal tiga halaman yang memenuhi syarat dengan anggaran Qwen 90 detik per dokumen. Pembaca dasar tetap mengolah semua halaman. Saat model gagal, waktu habis, atau bukti tidak tersedia, periksa jejak halaman. Sistem tetap menahan versi untuk tinjauan.
- Profil CPU Qwen menggunakan empat thread, satu slot, konteks 4.096 token dan maksimal 1.024 token keluaran. Input teks model dibatasi 3.800 karakter per halaman. Formulir panjang memerlukan uji kelengkapan khusus.
- Gunakan `DOCINTEL_QWEN=0` di lingkungan terminal untuk memulai tanpa Qwen, atau `DOCINTEL_QWEN=1` untuk mewajibkan layanan. Peluncur membaca variabel ini dari terminal. `DOCINTEL_REQUIRE_REVIEW=true` adalah setelan bawaan Docker. Aktifnya Qwen selalu mengunci persetujuan manual.
- Untuk memeriksa atau menghentikan layanan dengan Qwen, jalankan `docker compose -f compose.local.yaml -f compose.qwen.yaml ps` atau ganti `ps` dengan `stop` dalam proyek yang sama. Pertahankan volume dan kunci penyimpanan.
- Jenis dokumen baru memerlukan skema versi baru, contoh berlabel, aturan validasi, migrasi view, dan tes persetujuan. Faktur serta rekening koran belum memiliki kolom khusus.
