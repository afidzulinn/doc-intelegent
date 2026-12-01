# Benchmark baca per jumlah sampel

Diukur 27 November 2026. Pertanyaan yang dijawab: kalau ada n dokumen hasil pindai, berapa lama membacanya, dengan model apa, dan seberapa tepat hasilnya.

## Ringkasan

- **Model yang disarankan: PP-OCRv5 di kartu grafis.** Lewat aplikasi utuh, 60 dokumen selesai dalam 30 detik (0,5 detik per dokumen). Dari 422 nilai, 404 benar dan diterima otomatis, 18 ditahan untuk dicek orang, dan tidak ada nilai salah yang lolos.
- **Kartu grafis mempercepat 3 sampai 9 kali** dibanding prosesor, dengan hasil baca yang sama persis.
- **PP-OCRv6 medium paling teliti membaca huruf** (399 dari 400 nilai terbaca), tetapi belum cocok dengan aturan pengambil nilai yang ada dan paling berat.
- **PP-OCRv6 small meloloskan 3 nilai KTP yang salah** tanpa dicek. Karena itu belum dijadikan bawaan.
- **PaddleOCR-VL-1.5 sebagai pembaca halaman penuh belum bisa diandalkan untuk halaman padat** seperti KK: 9 dari 60 dokumen membuatnya berulang-ulang. Untuk KTP dan sertifikat hasilnya baik. Model ini diuji tanpa pemotong tata letak resminya (PP-DocLayoutV3); uji dengan pemotong itu dan dengan versi 1.6 adalah langkah berikutnya.
- **Pada pindaian asli (5 berkas, 15 halaman)** satu halaman butuh 1,7 detik di kartu grafis dan 3,6 sampai 9,5 detik di prosesor. Tidak ada kunci jawaban, jadi ketepatannya belum bisa dinyatakan.

## Cara mengukur

- **Mesin:** laptop HP Victus, Intel i5-12500H (16 thread), RAM 16 GB, NVIDIA RTX 3050 4 GB. Tanpa internet.
- **Dokumen berkunci jawaban (60 berkas, 400 nilai tercetak):** 30 foto KTP dummy yang sengaja dirusak (miring, buram, silau, terpotong, resolusi rendah, perspektif), 10 pindaian Kartu Keluarga berisi keluarga fiktif, 20 sertifikat yang dicetak lalu dibuat seperti fotokopi. Semua data buatan. Urutannya tetap dan campur, jadi n dokumen pertama selalu berisi ketiga jenis.
- **Waktu untuk n dokumen** adalah waktu n dokumen pertama dibaca berurutan, satu per satu. Waktu memuat model (sekali saat mulai, 8 sampai 28 detik) tidak dihitung.
- **Dua ukuran ketepatan:**
  - *Terbaca*: huruf dan angka nilai itu muncul di teks yang dihasilkan pembaca (spasi dan tanda baca diabaikan). Ukuran ini bisa dipakai untuk semua model.
  - *Lewat aplikasi*: nilai masuk ke kolom yang benar. Hasilnya dibagi empat: benar dan diterima otomatis, benar tetapi ditahan untuk dicek, salah atau kosong tetapi ditahan, dan **salah tetapi lolos** (yang berbahaya).

## Waktu membaca n dokumen (detik)

| n dokumen | PP-OCRv5, CPU | PP-OCRv5, GPU | PP-OCRv6 small, CPU | PP-OCRv6 small, GPU | PP-OCRv6 medium, CPU | PP-OCRv6 medium, GPU | PaddleOCR-VL-1.5, GPU |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 3 | 10,5 | 0,9 | 3,2 | 1,2 | 10,7 | 2,0 | 5,6 |
| 5 | 20,9 | 2,2 | 6,0 | 2,4 | 61,4 | 4,3 | 11,1 |
| 7 | 29,4 | 2,9 | 8,0 | 4,4 | 106,5 | 6,8 | 14,7 |
| 10 | 38,6 | 4,4 | 12,1 | 6,0 | 130,5 | 9,8 | 22,6 |
| 15 | 44,0 | 6,0 | 17,1 | 7,7 | 224,5 | 14,2 | 31,2 |
| 20 | 51,2 | 8,2 | 23,9 | 10,1 | 315,0 | 18,5 | 58,9 |
| 30 | 64,1 | 12,5 | 37,3 | 14,5 | 444,8 | 26,6 | 114,7 |
| 40 | 77,1 | 17,0 | 58,1 | 20,3 | 635,1 | 35,0 | 170,7 |
| 50 | 89,5 | 21,1 | 71,2 | 24,5 | 766,8 | 42,8 | 208,4 |
| 60 | 117,2 | 26,1 | 87,0 | 30,7 | 908,4 | 52,1 | 265,0 |
| Rata-rata per dokumen | 1.953 ms | 434 ms | 1.451 ms | 512 ms | 15.139 ms | 868 ms | 4.417 ms |

Di kartu grafis waktunya naik lurus dengan jumlah dokumen (sekitar 0,36 detik per dokumen pada nilai tengah untuk PP-OCRv5). Di prosesor waktunya tidak stabil: PP-OCRv5 pada dokumen yang sama terukur 1,4 sampai 4,4 detik per dokumen antar-percobaan, bergantung beban dan suhu laptop. PP-OCRv6 medium di prosesor terukur 9 detik per dokumen pada percobaan pertama (30 dokumen) dan 15 detik pada percobaan kedua (60 dokumen, yang ditampilkan di tabel).

## Ketepatan membaca (nilai terbaca dari yang tercetak)

| n dokumen | Jumlah nilai | PP-OCRv5 | PP-OCRv6 small | PP-OCRv6 medium | PaddleOCR-VL-1.5 |
| --- | --- | --- | --- | --- | --- |
| 3 | 16 | 16 | 16 | 16 | 16 |
| 5 | 25 | 25 | 25 | 25 | 25 |
| 7 | 37 | 37 | 37 | 37 | 37 |
| 10 | 58 | 58 | 58 | 58 | 56 |
| 15 | 84 | 81 | 83 | 84 | 82 |
| 20 | 117 | 113 | 115 | 116 | 111 |
| 30 | 177 | 171 | 175 | 176 | 161 |
| 40 | 244 | 237 | 241 | 243 | 205 |
| 50 | 314 | 306 | 311 | 313 | 269 |
| 60 | 400 | 390 (97,5%) | 397 (99,3%) | 399 (99,8%) | 339 (84,8%) |

Hasil di prosesor dan di kartu grafis sama persis untuk tiap model.

Per jenis dokumen pada 60 berkas:

| Jenis | Jumlah nilai | PP-OCRv5 | PP-OCRv6 small | PP-OCRv6 medium | PaddleOCR-VL-1.5 |
| --- | --- | --- | --- | --- | --- |
| KTP yang dirusak (30) | 90 | 81 | 88 | 90 | 86 |
| Kartu Keluarga (10) | 150 | 150 | 150 | 150 | 93 |
| Sertifikat (20) | 160 | 159 | 159 | 159 | 160 |

Yang sulit bagi PP-OCRv5 adalah KTP beresolusi rendah dan buram. Yang sulit bagi PaddleOCR-VL-1.5 adalah tabel padat KK: pada 9 dokumen keluarannya berulang-ulang sampai batas panjang, dan pada 8 di antaranya terpotong.

## Hasil lewat aplikasi utuh (unggah sampai nilai tersimpan)

Aplikasi = pembaca + pengenal jenis dokumen + aturan pengambil nilai + pemeriksaan format. Total 422 nilai (termasuk jenis sertifikat yang tidak tercetak sebagai teks).

| n dokumen | PP-OCRv5 GPU: detik | Benar otomatis | Benar, dicek | Ditahan | Salah lolos | PP-OCRv6 small GPU: detik | Benar otomatis | Benar, dicek | Ditahan | Salah lolos |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 3 | 1,2 | 17 | 0 | 0 | 0 | 1,3 | 16 | 0 | 1 | 0 |
| 5 | 2,6 | 26 | 0 | 0 | 0 | 2,7 | 24 | 0 | 2 | 0 |
| 7 | 3,5 | 39 | 0 | 0 | 0 | 3,5 | 36 | 0 | 2 | 1 |
| 10 | 5,2 | 61 | 0 | 0 | 0 | 5,2 | 58 | 0 | 2 | 1 |
| 15 | 7,1 | 84 | 1 | 4 | 0 | 7,1 | 81 | 2 | 4 | 2 |
| 20 | 9,7 | 119 | 1 | 4 | 0 | 9,7 | 115 | 2 | 5 | 2 |
| 30 | 14,7 | 180 | 2 | 6 | 0 | 14,8 | 176 | 5 | 5 | 2 |
| 40 | 19,9 | 248 | 4 | 7 | 0 | 20,0 | 241 | 8 | 8 | 2 |
| 50 | 24,7 | 319 | 6 | 8 | 0 | 24,9 | 311 | 10 | 10 | 2 |
| 60 | 30,3 | 404 | 7 | 11 | 0 | 30,6 | 394 | 13 | 12 | 3 |

Dengan PP-OCRv5: 50 dari 60 dokumen langsung siap, 10 menunggu dicek petugas (semuanya KTP rusak). Di prosesor hasilnya sama, hanya lebih lambat: 60 dokumen butuh 150 sampai 280 detik.

## Contoh hasil bacaan

Dari dokumen buatan. Nomor identitas tetap disamarkan di berkas hasil.

**KTP foto perspektif, PP-OCRv5 lewat aplikasi, 0,35 detik: semua benar**

| Data | Seharusnya | Terbaca | Hasil |
| --- | --- | --- | --- |
| NIK | 110513******6794 | 110513******6794 | Benar, diterima otomatis |
| Nama | LIMAR HARJASA HIDAYAT | LIMAR HARJASA HIDAYAT | Benar, diterima otomatis |
| Tanggal lahir | 1967-10-24 | 1967-10-24 | Benar, diterima otomatis |

**KTP resolusi rendah, PP-OCRv5 lewat aplikasi, 0,32 detik: salah, tetapi tertangkap**

| Data | Seharusnya | Terbaca | Hasil |
| --- | --- | --- | --- |
| NIK | 740111******0835 | 740111******0835 | Benar, tetap dikirim untuk dicek |
| Nama | DEWI MELANI | DEWI MELAN | Salah, ditahan untuk dicek |
| Tanggal lahir | 1981-11-03 | (terbaca baris lain) | Salah, ditahan untuk dicek |

**KTP miring, PP-OCRv6 small lewat aplikasi: spasi nama hilang**

| Data | Seharusnya | Terbaca | Hasil |
| --- | --- | --- | --- |
| Nama | HARDI WIBOWO | HARDIWIBOWO | Salah, ditahan untuk dicek |

Kesalahan ini tertangkap, tetapi pada 60 dokumen ada 3 nilai KTP salah yang lolos tanpa dicek. Itu sebabnya PP-OCRv6 small belum dijadikan bawaan.

**Sertifikat SKA, PP-OCRv5 lewat aplikasi, 0,51 detik: semua benar**

| Data | Seharusnya | Terbaca |
| --- | --- | --- |
| Nomor sertifikat | E-2026/ID/004417 | E-2026/ID/004417 |
| Tanggal terbit | 2026-03-14 | 2026-03-14 |
| Penerbit | Kementerian Perdagangan Republik Indonesia | Kementerian Perdagangan Republik Indonesia |
| Eksportir | PT Nusantara Kopi Ekspor | PT Nusantara Kopi Ekspor |
| Negara tujuan | Jerman | Jerman |

**Kartu Keluarga 3 anggota, PaddleOCR-VL-1.5 halaman penuh, 4,5 detik: baris tertukar**

| Data | Seharusnya | Terbaca | Hasil |
| --- | --- | --- | --- |
| Baris 1, NIK | 321101******0020 | (hanya NIK baris 3 yang muncul) | Tidak terbaca |
| Baris 1, nama | ANAK AGUNG GEDE SURYA PRATAMA KUSUMA | ANAK AGUNG GEDE SURYA PRATAMA KUSUMA | Terbaca |
| Baris 2, NIK | 321101******0021 | 321101******0021 | Terbaca |

## Pindaian asli: folder `raw_data_sample_1`

5 berkas (4 PDF dan 1 gambar), 15 halaman, 14 di antaranya pindaian. Berkas ini diperlakukan sebagai data pribadi: yang disimpan hanya hitungan dan waktu. **Tidak ada kunci jawaban, jadi ketepatan tidak bisa dihitung.** Yang bisa dilaporkan: waktu, seberapa banyak dua pembaca sepakat, dan apa yang dilakukan aplikasi.

Waktu membaca n berkas (detik):

| n berkas | Halaman | PP-OCRv5, CPU | PP-OCRv5, GPU | PP-OCRv6 small, CPU | PP-OCRv6 small, GPU | PaddleOCR-VL-1.5, GPU |
| --- | --- | --- | --- | --- | --- | --- |
| 5 (semua) | 15 | 53,5 | 25,9 | 45,2 | 28,2 | 131,8 |
| Per halaman | | 3,6 | 1,7 | 3,0 | 1,9 | 8,8 |

Rincian n = 1 sampai 5 ada di `benchmarks/results/reading-raw_data_sample_1.json`. PP-OCRv6 medium butuh 15,7 detik per halaman di prosesor pada folder ini; di kartu grafis 8 pembacaan tidak muat di memori 4 GB dan otomatis dibaca ulang di prosesor, sehingga tidak lebih cepat (12,6 detik per halaman).

Kesepakatan dengan PP-OCRv5 (dari 1.528 kata yang dibaca PP-OCRv5 di prosesor):

| Pembaca | Kata yang sama | Catatan |
| --- | --- | --- |
| PP-OCRv5 di kartu grafis | 1.473 (96%) | Mesin yang sama; selisih kecil karena hitungan di kartu grafis tidak identik bit demi bit |
| PP-OCRv6 small | 1.161 (76%) | Membaca 1.483 kata |
| PP-OCRv6 medium | 1.183 (77%) | Membaca 1.502 kata |
| PaddleOCR-VL-1.5 halaman penuh | 751 (49%) | 3 berkas berulang-ulang, 5 halaman terpotong di batas panjang |

Kesepakatan bukan ketepatan. Dua pembaca yang sepakat kemungkinan besar benar; yang tidak sepakat adalah tempat orang perlu melihat.

Yang dilakukan aplikasi (PP-OCRv5, hasil sama di prosesor dan kartu grafis): 5 berkas selesai tanpa gagal dalam 25 detik di kartu grafis (142 detik di prosesor); 1 langsung siap dan 4 dikirim untuk dicek; 20 nilai terisi (19 diterima otomatis), 17 baris anggota KK, 20 NIK ditemukan dan 18 di antaranya berformat sah.

## Batasan

- Dokumen berkunci jawaban adalah data buatan. Angka ketepatannya menunjukkan perbandingan antar-model, bukan ketepatan pada dokumen nasabah.
- Ukuran "terbaca" longgar: nilai pendek seperti "Indonesia" bisa terhitung terbaca karena muncul di bagian lain halaman. Kelonggaran ini sama untuk semua model.
- Pindaian asli hanya 15 halaman dan tanpa kunci jawaban. Untuk mengukur ketepatannya, taruh `kunci-jawaban.csv` (kolom `berkas,nama_data,nilai`) di folder itu, atau cek nilainya di aplikasi; koreksi petugas otomatis menjadi angka ketepatan.
- Waktu di prosesor berubah 2 sampai 3 kali lipat antar-percobaan. Waktu di kartu grafis stabil.
- Semua angka dari satu laptop. Server belum diukur.
- PaddleOCR-VL diuji sebagai pembaca halaman penuh tanpa pemotong tata letak. Itu bukan cara pakai yang dianjurkan pembuatnya.

## Cara mengulang

```powershell
.\.venv\Scripts\python.exe -m scripts.benchmark_reading                                  # 60 dokumen berkunci jawaban
.\.venv\Scripts\python.exe -m scripts.benchmark_reading --dir dataset/raw_data_sample_1  # folder pindaian asli
```

Tambahkan `@gpu` pada nama model untuk membaca di kartu grafis, misalnya `--runs teks:ppocrv5_mobile@gpu aplikasi:ppocrv5_mobile@gpu`. Hasil lengkap: `benchmarks/results/reading-by-sample-size.json` dan `benchmarks/results/reading-raw_data_sample_1.json`.
