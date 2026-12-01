# Panduan demo untuk Indonesia Eximbank

Dokumen ini untuk orang yang akan membawakan demo. Isinya: apa yang ditunjukkan, dalam urutan apa, kalimat apa yang perlu diucapkan, dan apa yang sebaiknya tidak ditunjukkan. Lama demo sekitar 15 menit.

Pesan yang ingin sampai ke Eximbank ada tiga:

1. Dokumen apa pun bisa diunggah dan langsung ditanya, tanpa keluar dari jaringan internal.
2. Sistem tahu kapan ia tidak yakin, lalu menyerahkannya ke manusia. Ia tidak menebak.
3. Setiap angka kecepatan terlihat di layar, bukan hanya di slide.

## Persiapan, 10 menit sebelum mulai

```powershell
# 1. Buat berkas contoh (sekali saja)
.\.venv\Scripts\python.exe -m scripts.prepare_demo_files

# 2. Nyalakan sistem dan tunggu baris [4/4]
.\.venv\Scripts\python.exe -m scripts.run_demo
```

Lalu lakukan pemanasan supaya penonton tidak melihat jeda pertama:

1. Buka `http://127.0.0.1:8000`, masuk dengan akun `admin` (satu-satunya akun, sudah terisi di halaman masuk).
2. Di halaman **Tanya Dokumen**, klik satu contoh pertanyaan dan tunggu jawabannya. Pertanyaan pertama setelah server menyala butuh 15 sampai 31 detik.
3. Unggah `03-sertifikat-halal-pindaian.jpg` sekali, tunggu sampai siap, lalu klik **Percakapan Baru**. Pembacaan gambar pertama juga lambat karena model OCR baru dimuat.
4. Tutup aplikasi lain yang berat. Saat prosesor sibuk, pembacaan pindaian bisa dua kali lebih lama.

Berkas contoh ada di `dataset/demo_eximbank/`. Semua isinya buatan.

## Urutan demo

### Babak 1: unggah dan tanya (4 menit)

Halaman: **Tanya Dokumen**.

| Langkah | Yang dilakukan | Yang terlihat |
| --- | --- | --- |
| 1 | Klik **+**, unggah `01-polis-penjaminan-lpei.pdf` | Kartu berkas berubah menjadi "Siap ditanya" dalam sekitar satu detik, jenis Sertifikat, akses rahasia |
| 2 | Tanya: "Berapa nilai pertanggungan polis ini?" | Jawaban `USD 2000000.00` dengan sumber, diambil dari field yang sudah dibaca |
| 3 | Unggah `07-notulen-rapat-logistik.docx` | Dokumen yang tidak cocok dengan jenis mana pun tetap siap ditanya |
| 4 | Tanya: "Berapa biaya angkut per kontainer?" | Jawaban muncul kata demi kata, dengan sumber |
| 5 | Tanya: "Berapa harga emas hari ini?" | "Bukti tidak cukup": sistem menolak menebak |
| 6 | Tunjuk kalimat "Dijawab dalam ... detik" di bawah jawaban, lalu buka **Rincian teknis** | Waktu jawab dalam bahasa biasa; angka teknis hanya muncul bila diminta |

Kalimat kunci: "Jawaban hanya diambil dari dokumen yang boleh dilihat akun ini. Kalau dokumennya tidak memuat jawabannya, sistem bilang tidak tahu."

### Babak 2: sertifikat hasil pindai (3 menit)

Masih di halaman chat.

| Langkah | Yang dilakukan | Yang terlihat |
| --- | --- | --- |
| 1 | Unggah `03-sertifikat-halal-pindaian.jpg` | Halaman pindaian 1, waktu membaca beberapa detik |
| 2 | Klik **Tanya dokumen ini saja**, tanya: "Sampai kapan sertifikat halal ini berlaku?" | Tanggal berlaku dari field yang dibaca |
| 3 | Pindah ke **Dokumen**, buka berkas itu | Daftar field: nomor, pemegang, produk, berlaku sampai, tiap field punya status dan tingkat keyakinan |

Kalimat kunci: "Tiap jenis sertifikat punya daftar field sendiri. Ada 14 jenis: dari SKA dan COA sampai SHM dan polis penjaminan."

### Babak 3: sistem tahu kapan harus bertanya ke manusia (4 menit)

Ini babak terpenting. Halaman: **Dokumen**.

| Langkah | Yang dilakukan | Yang terlihat |
| --- | --- | --- |
| 1 | Unggah `05-polis-tanggal-terbalik.pdf` | Status "Perlu dicek". Dua field tanggal ditandai karena masa berlaku berakhir sebelum mulai |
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

### Babak 5: kapasitas (2 menit, hanya bila penontonnya tim TI)

- **Uji Model**: jalankan perbandingan Qwen3-1.7B dan Qwen3-4B pada soal yang sama.
- **Kebutuhan Server**: tunjukkan kalkulator kebutuhan server. Katakan dengan jelas bahwa baris kartu grafis server berlabel "BELUM DIUJI".
- Di halaman chat, ganti **Model** dari 4B ke 1.7B dan kirim satu pertanyaan untuk menunjukkan model bisa diganti tanpa mematikan sistem.

## Yang sebaiknya tidak ditunjukkan

- **Berkas di `dataset/raw_google`.** Isinya data pribadi orang sungguhan. Jangan dibuka di depan klien.
- **Pindaian KK padat sebagai unggahan langsung.** Butuh 10 sampai 40 detik per halaman. Kalau ingin menunjukkan KK, pakai `KK-Debitur-Demo.pdf` yang sudah ada.
- **Pertanyaan yang merujuk pertanyaan sebelumnya**, misalnya "lalu bagaimana dengan yang tadi?". Chat tidak mengingat percakapan.
- **Pertanyaan yang membandingkan banyak dokumen panjang.** Model 4B belum diuji untuk itu.
- **Dokumen asli Eximbank yang belum pernah dicoba.** Kalau klien meminta, lakukan, tetapi katakan lebih dulu bahwa hasilnya belum pernah diukur dan berkas yang meragukan akan masuk review.

## Pertanyaan yang kemungkinan muncul

| Pertanyaan | Jawaban jujur |
| --- | --- |
| Seberapa akurat pada dokumen kami? | Belum diukur. Angka yang ada berasal dari data buatan. Kami butuh 20 sampai 30 contoh per jenis dengan nilai yang benar untuk mengukurnya. |
| Kalau susunan kata sertifikatnya berbeda? | Field itu kosong dan berkas masuk review. Daftar susunan kata bisa ditambah tanpa mengubah program. |
| Apakah sistem memeriksa keaslian sertifikat? | Tidak. Sistem membaca isi; ia tidak memeriksa stempel, tanda tangan, kode QR, atau status di lembaga penerbit. |
| Berapa lama memproses 1.000 dokumen? | Di laptop uji, sekitar 27 halaman per menit bila seperempatnya pindaian. Server pilot belum diukur. |
| Butuh server apa? | Laporan sizing memberi perkiraan memori. Angka kecepatannya baru bisa diisi setelah diukur di perangkat pilot. |
| Apakah data keluar dari jaringan? | Tidak. Sistem menolak koneksi ke luar mesin saat berjalan. |

## Bahan yang dibagikan setelah demo

- [Laporan uji](report/laporan-uji-eximbank.pdf): dokumen yang diproses, hasil pengukuran, perangkat keras, dan batasan.
- [Laporan sizing](report/laporan-sizing-dan-scaleup.pdf): perhitungan kapasitas server.
