# Desain Arsitektur Terisolasi untuk Dokumen Scan Skala Besar & Dinamis, serta Penjelasan PII

Dokumen ini menjelaskan bagaimana arsitektur DocIntel Lokal dirancang untuk beroperasi **100% terisolasi (tanpa internet)** ketika volume dokumen **besar, terus bertambah, dan dinamis** (berupa PDF hasil pindaian, foto, bundel pengajuan kredit, serta revisi berkala), sekaligus menjelaskan arti dan perlindungan **PII (*Personally Identifiable Information*)** di lingkungan perbankan.

![Arsitektur Skala Produksi Terisolasi untuk Dokumen Scan Dinamis](arsitektur-skala-dinamis-terisolasi.png)

---

## Bagian 1: Apa Itu PII (*Personally Identifiable Information*)?

**PII** (dalam regulasi Indonesia diatur melalui **UU No. 27 Tahun 2022 tentang Pelindungan Data Pribadi / UU PDP**) adalah **segala informasi yang dapat mengidentifikasi seorang individu secara langsung maupun tidak langsung**.

Di dalam berkas pembiayaan ekspor, KYC, dan agunan Indonesia Eximbank, dokumen nasabah hampir selalu merupakan campuran antara data bisnis dan data pribadi pengurus/pemilik jaminan:

| Kategori Data | Contoh pada Dokumen Eximbank | Tingkat Akses di Sistem | Perlakuan Sistem |
| :--- | :--- | :--- | :--- |
| **Data Pribadi Spesifik (PII Ketat)** | **NIK KTP** (16 digit), **Nomor KK & tabel anggota keluarga**, **NPWP pribadi/pengurus**, nomor rekening pribadi, tempat & tanggal lahir, foto wajah/tanda tangan pada pindaian KTP. | `sensitive_pii` | Disamarkan otomatis (`************0007`) untuk petugas biasa; pembukaan gambar halaman asli atau *crop* dikunci hanya bagi pemilik izin `pii:read_unmasked` (misalnya pemeriksa KYC/kepatuhan); dilarang masuk ke log dan dibuang dari ekspor data latih AI. |
| **Data Rahasia Kredit & Agunan** | Nama pemegang hak tanah perorangan pada **SHM/SHGB** (`pemegang_hak`), nama tertanggung & nilai penjaminan pada **Polis Penjaminan / Asuransi Kargo**, plafon fasilitas debitur, SOP internal. | `confidential` | Hanya dapat diakses dan dicari oleh akun unit kerja pada `tenant_id` yang sama yang memegang izin `confidential:read`; gambar *crop* field sensitif tetap dikunci tanpa `pii:read_unmasked`. |
| **Data Operasional Umum** | Kode HS komoditas, negara tujuan pada SKA, standar mutu SNI/ISO publik. | `general` | Dapat diakses oleh staf berizin `doc:read` pada workspace/tenant terkait. |

### Mengapa PII Berbahaya pada Sistem Scan & Chat AI bila Tidak Dijaga?
Dalam praktik perbankan, nasabah sering mengirim **satu berkas PDF pindaian gabungan 80 halaman** yang berisi surat permohonan, NIB, laporan keuangan, SHGB, sekaligus **fotokopi KTP dan NPWP direksi** di halaman belakang. Tanpa pemisahan PII:
1. Petugas yang hanya berwenang memeriksa komoditas ekspor dapat melihat atau mengunduh pindaian KTP direksi.
2. Seseorang dapat mengetik *"Berapa NIK direktur PT X?"* di kolom chat dan model bahasa memunculkannya mentah-mentah.
3. Nomor NIK atau gambar KTP dapat bocor ke berkas log server atau terserap ke dalam dataset pelatihan ulang model.

Karena itu, sistem ini memeriksa **setiap halaman secara mandiri**: begitu satu halaman saja terdeteksi sebagai KTP/KK atau memuat NIK/NPWP, seluruh bundel langsung dinaikkan pengamanannya ke `sensitive_pii` dan dikenakan penyamaran berlapis.

---

## Bagian 2: Desain Arsitektur untuk Dokumen Scan yang Banyak, Dinamis, dan Terisolasi

Ketika sistem dipakai nyata di jaringan terisolasi dengan ribuan berkas scan PDF dan gambar yang masuk serta berubah setiap hari, terdapat **5 pilar desain arsitektur** yang wajib dipisahkan:

### 1. Pemisahan Jalur Antrean: Transaksi Aktif vs Tumpukan Arsip (*Priority Queueing*)
Hasil pindaian gambar jauh lebih berat daripada PDF digital biasa (di mesin uji CPU 8-thread, 1 halaman pindaian membutuhkan ~6,15 detik di `PP-OCRv5`, sedangkan 1 halaman PDF teks asli hanya ~5 milidetik).
- **Masalah**: Bila cabang mengunggah 5.000 halaman arsip lama pada pukul 09.00, lalu pada pukul 09.05 analis memasukkan berkas pemeriksaan L/C yang memiliki SLA 4 jam, antrean tunggal akan membuat berkas L/C menunggu berjam-jam.
- **Desain**: Pisahkan menjadi **Antrean Prioritas Tinggi (P1)** untuk dokumen transaksi harian/interaktif dan **Antrean Massal (P2)** untuk *backfill* arsip, ditambah **Dead-Letter Queue (DLQ)** untuk pindaian rusak/buram total agar tidak menyumbat worker.

### 2. Pemisahan Fisik Pool Worker OCR (CPU) dari Server GPU Chat (LLM)
- **Masalah**: Apabila proses pembacaan gambar scan (OCR + pembuatan vektor embedding) berbagi sumber daya langsung dengan model penjawab chat, lonjakan unggahan berkas scan akan membuat waktu tunggu chat (*latency* p95) melonjak tajam.
- **Desain**:
  - **Jalur Baca Scan (Pool Worker CPU / OCR Terpisah)**: Diskalakan secara horizontal (misalnya 32-64 vCPU) hanya untuk prapemrosesan gambar (rotasi 90/180 derajat, pelurusan kemiringan *skew*, reduksi silau), `PP-OCRv5`, dan embedding `multilingual-e5-small`. Setiap halaman menyimpan *checkpoint* terenkripsi (`.ocr.enc`) sehingga jika halaman ke-72 gagal, halaman 1-71 tidak perlu di-OCR ulang.
  - **Jalur Tanya Jawab (Server GPU Dedikasi L40S 48 GB / H100)**: Kartu GPU dikhususkan murni untuk melayani inferensi chat paralel menggunakan runtime `vLLM` (*PagedAttention* + *prefix caching*). Banjir ribuan berkas scan di belakang layar sama sekali tidak memperlambat respons chat analis.

### 3. Pengelolaan Dokumen Dinamis: Siklus Versi Atomik (`v1 -> v2 -> superseded`)
Dokumen pembiayaan ekspor tidak statis: polis diperpanjang, sertifikat Halal/SNI habis masa berlakunya lalu diganti baru, L/C mengalami adendum nilai/tanggal kapal, dan SOP direvisi tiap tahun.
- **Sidik Jari SHA-256**: Mencegah berkas scan yang sama persis diproses dua kali ketika dikirim ulang dari email/scanner.
- **Pergantian Versi Tanpa Jeda (*Atomic Superseding*)**: Saat dokumen pengganti (`v2`) diunggah untuk suatu `document_id`, `v1` tetap bisa ditanya selama `v2` masih di-OCR di latar belakang. Begitu `v2` selesai, satu transaksi database mengaktifkan field dan potongan teks `v2` sekaligus menandai `v1` sebagai `superseded` (`is_active = false`).
- **Dampak bagi Pengguna**: Chat otomatis hanya mengutip ketentuan/plafon terbaru yang masih berlaku (`is_active = true`), sementara versi lama tetap utuh untuk keperluan audit kepatuhan dan perbandingan antar-edisi.

### 4. Penyimpanan Skala Besar: Pemisahan Objek Biner dari Indeks Parsial PostgreSQL
Berkas PDF scan berwarna 100 halaman bisa berukuran 15-40 MB per berkas (mencapai ratusan GB hingga beberapa TB per tahun).
- **Penyimpanan Objek Terenkripsi Lokal (SAN / MinIO On-Premise)**: Menyimpan seluruh berkas PDF asli, gambar scan, dan potongan *crop* bukti dalam keadaan terenkripsi (`AES/Fernet`) dengan kunci di KMS/HSM internal bank. Database tidak dibebani biner gambar sehingga pencadangan (*backup*) PostgreSQL tetap cepat.
- **Indeks Vektor & Kata Kunci Parsial (`WHERE is_active = true`)**: Pada PostgreSQL 16 (`pgvector >= 0.8.0`), indeks `HNSW` untuk vektor dan indeks `GIN` untuk kata kunci dipasang secara **parsial hanya pada baris aktif (`WHERE is_active = true`)**, dikombinasikan dengan *iterative index scan* dan partisi per unit/tenant. Hasilnya, meskipun riwayat versi lama menumpuk jutaan baris dari tahun ke tahun, kecepatan pencarian dokumen aktif tetap stabil di bawah `< 50 ms` dengan isolasi izin `NOBYPASSRLS` yang utuh.

### 5. Operasional Jangka Panjang di Ruang Terisolasi (*Air-Gap Lifecycle*)
Karena jaringan tertutup rapat dari internet:
- Semua bobot model (`Qwen3`, `PP-OCRv5`, `multilingual-e5-small`), kontainer layanan, dan migrasi aturan skema dibawa masuk melalui paket rilis internal yang diverifikasi tanda tangan kriptografis dan hash SHA-256 di lingkungan *staging* sebelum dipasang ke produksi.
- Setiap nilai ekstraksi dan potongan dokumen menyimpan garis silsilah versinya (`schema_version`, `ocr_engine`, `embedding_model`), sehingga tim TI dan risiko dapat membandingkan akurasi antar-pembaruan secara objektif menggunakan sampel audit acak dan batas bawah kredibel 95% Beta tanpa membocorkan isi dokumen nasabah.
