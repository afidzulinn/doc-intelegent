# Panduan demo untuk Indonesia Eximbank

Dokumen ini untuk orang yang akan membawakan demo. Isinya: apa yang ditunjukkan, dalam urutan apa, kalimat apa yang perlu diucapkan, dan apa yang sebaiknya tidak ditunjukkan. Lama demo sekitar 15 menit.

Pesan yang ingin sampai ke Eximbank ada tiga:

1. Dokumen hasil pindai, terstruktur maupun tidak, dibaca dan datanya diambil tanpa keluar dari jaringan internal.
2. Sistem tahu kapan ia tidak yakin, lalu menyerahkannya ke petugas. Ia tidak menebak.
3. Setiap nilai yang diambil bisa ditunjukkan letaknya di gambar asli.

## Persiapan, 10 menit sebelum mulai

```powershell
# 1. Buat berkas contoh (sekali saja)
.\.venv\Scripts\python.exe -m scripts.prepare_demo_files

# 2. Nyalakan sistem dan tunggu baris [3/3]
.\.venv\Scripts\python.exe -m scripts.run_demo --ocr-device gpu   # tanpa kartu grafis: --ocr-device cpu
```

Lalu lakukan pemanasan supaya penonton tidak melihat jeda pertama:

1. Buka `http://127.0.0.1:8000`, masuk dengan akun `admin` (sudah terisi di halaman masuk).
2. Di halaman **Dokumen**, unggah `03-sertifikat-halal-pindaian.jpg` sekali dan tunggu sampai selesai dibaca. Pembacaan gambar pertama lambat karena model OCR baru dimuat. Hapus berkas itu lagi sesudahnya.
3. Tutup aplikasi lain yang berat. Saat prosesor sibuk, pembacaan pindaian bisa dua kali lebih lama.

Berkas contoh ada di `dataset/demo_eximbank/`. Semua isinya buatan.

## Urutan demo

### Babak 1: unggah dan lihat data yang terambil (4 menit)

Halaman: **Dokumen**.

| Langkah | Yang dilakukan | Yang terlihat |
| --- | --- | --- |
| 1 | Unggah `01-polis-penjaminan-lpei.pdf` | Status "Selesai dibaca" dalam sekitar satu detik, jenis sertifikat dikenali, akses rahasia |
| 2 | Buka berkas itu | Daftar nilai: nomor polis, tertanggung, nilai pertanggungan, masa berlaku; tiap nilai punya status dan tingkat keyakinan |
| 3 | Klik satu nilai untuk melihat buktinya | Potongan gambar asli tempat nilai itu dibaca |
| 4 | Unggah `07-notulen-rapat-logistik.docx` | Dokumen yang tidak cocok dengan jenis mana pun tetap dibaca teksnya dan ditandai sebagai dokumen umum |

Kalimat kunci: "Setiap nilai punya bukti. Petugas tidak perlu percaya begitu saja; ia bisa melihat dari mana nilai itu dibaca."

### Babak 2: pindaian (3 menit)

| Langkah | Yang dilakukan | Yang terlihat |
| --- | --- | --- |
| 1 | Unggah `03-sertifikat-halal-pindaian.jpg` | Halaman pindaian dibaca dalam beberapa detik |
| 2 | Buka berkas itu | Nomor, pemegang, produk, berlaku sampai |
| 3 | Pindah ke **Alur Dokumen**, pilih berkas itu | Langkah yang dilalui berkas: terima, baca teks, baca gambar, kenali jenis, ambil nilai, periksa, simpan, beserta lamanya tiap langkah |

Kalimat kunci: "Tiap jenis sertifikat punya daftar data sendiri. Ada 14 jenis: dari SKA dan COA sampai SHM dan polis penjaminan."

### Babak 3: sistem tahu kapan harus bertanya ke petugas (4 menit)

Ini babak terpenting. Halaman: **Dokumen**.

| Langkah | Yang dilakukan | Yang terlihat |
| --- | --- | --- |
| 1 | Unggah `05-polis-tanggal-terbalik.pdf` | Status "Perlu dicek". Dua nilai tanggal ditandai karena masa berlaku berakhir sebelum mulai |
| 2 | Unggah `06-coa-label-tidak-dikenal.pdf` | Status "Perlu dicek". Nomor sertifikat kosong, bukan terisi dengan nilai yang salah |
| 3 | Buka salah satu berkas itu, klik **Periksa** pada nilai yang ditandai | Lihat potongan gambar sumber, isi nilai yang benar, simpan |
| 4 | Simpan satu koreksi, lalu klik **Seberapa tepat?** | Kalimat ringkasan berubah, misalnya "Dari 1 nilai yang sudah dicek petugas, 0 benar dan 1 harus diperbaiki" |

Kalimat kunci: "Kesalahan yang berbahaya adalah nilai salah yang diterima diam-diam. Sistem ini dirancang supaya nilai yang meragukan berhenti di meja pemeriksa."

### Babak 4: tunjukkan sekali, sistem mengingat (3 menit)

Halaman: **Dokumen**.

| Langkah | Yang dilakukan | Yang terlihat |
| --- | --- | --- |
| 1 | Unggah `08-polis-pelabuhan-a.pdf` dan buka | Polis terbaca, tetapi baris "Pelabuhan Muat" tidak ada di daftar nilai, karena sistem belum mengenal data itu |
| 2 | Klik **Tambah data dari gambar**, tarik kotak mengelilingi "Tanjung Priok" | Kotak nilai terisi "Tanjung Priok" |
| 3 | Isi nama data "Pelabuhan muat", klik **Simpan dan ingat letaknya** | Baris baru muncul di daftar nilai. Di atas daftar berkas, **Yang sudah diajarkan** bertambah satu |
| 4 | Unggah `09-polis-pelabuhan-b.pdf` dan buka | "Pelabuhan muat: Belawan" sudah terisi sendiri, berstatus "Terbaca" |
| 5 | Buka **Yang sudah diajarkan**, tunjuk tombol **Lupakan** | Setiap pelajaran bisa dilihat dan dihapus |

Kalimat kunci: "Sistem tidak dilatih ulang diam-diam. Ia mengingat petunjuk yang Anda berikan, dan setiap petunjuk bisa Anda lihat dan cabut."

Bila ditanya batasnya: petunjuk berlaku untuk jenis dokumen yang sama. Kalau tata letak halamannya berbeda, nilainya tetap diisi tetapi ditahan untuk dicek, tidak diterima begitu saja.

### Babak 5: kecepatan dan ketepatan (1 menit, hanya bila penontonnya tim TI)

Tunjukkan [buku benchmark baca](report/buku-benchmark-baca.pdf): berapa lama membaca 3, 5, 10, sampai 60 dokumen untuk tiap model, dan berapa data yang terbaca benar. Di laptop uji, PP-OCRv5 di kartu grafis membaca 60 dokumen dalam 26 detik.

## Yang sebaiknya tidak ditunjukkan

- **Berkas di `dataset/raw_google` dan `dataset/raw_data_sample_1`.** Isinya data pribadi orang sungguhan. Jangan dibuka di depan klien, termasuk versi buku benchmark yang memuat data asli.
- **Pindaian KK padat sebagai unggahan langsung di CPU.** Butuh 10 sampai 40 detik per halaman. Kalau ingin menunjukkan KK, pakai `KK-Debitur-Demo.pdf` yang sudah ada.
- **Dokumen asli Eximbank yang belum pernah dicoba.** Kalau klien meminta, lakukan, tetapi katakan lebih dulu bahwa hasilnya belum pernah diukur dan berkas yang meragukan akan masuk review.

## Pertanyaan yang kemungkinan muncul

| Pertanyaan | Jawaban jujur |
| --- | --- |
| Seberapa akurat pada dokumen kami? | Belum diukur. Angka yang ada berasal dari data buatan dan 5 pindaian contoh tanpa kunci jawaban. Kami butuh 20 sampai 30 contoh per jenis dengan nilai yang benar untuk mengukurnya. |
| Kalau susunan kata sertifikatnya berbeda? | Nilai itu kosong dan berkas masuk review. Daftar susunan kata bisa ditambah tanpa mengubah program. |
| Apakah sistem memeriksa keaslian sertifikat? | Tidak. Sistem membaca isi; ia tidak memeriksa stempel, tanda tangan, kode QR, atau status di lembaga penerbit. |
| Berapa lama memproses 1.000 dokumen? | Di laptop uji dengan kartu grafis, sekitar 0,4 detik per dokumen untuk membaca saja, atau 0,5 detik termasuk mengambil dan memeriksa nilainya, pada dokumen satu halaman. Server pilot belum diukur. |
| Bisakah datanya dipakai sistem lain? | Bisa lewat API. Unduhan JSON dan Excel/CSV sedang dikerjakan. |
| Apakah data keluar dari jaringan? | Tidak. Sistem menolak koneksi ke luar mesin saat berjalan. |

## Bahan yang dibagikan setelah demo

- [Buku benchmark baca](report/buku-benchmark-baca.pdf): model yang diuji, waktu dan ketepatan membaca per jumlah dokumen, contoh dokumen dan hasil bacanya.
- [Laporan uji](report/laporan-uji-eximbank.pdf): dokumen yang diproses, hasil pengukuran, perangkat keras, dan batasan.
