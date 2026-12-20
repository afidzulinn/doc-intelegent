# Alur dokumen umum dan evaluasi pembacaan ulang

20 Desember 2026 · Kebijakan `rules-2` · Skema `structured-1`

## Cara memeriksa satu berkas

1. Buka [Proses dokumen](http://localhost:8787/#/alur). Pilih berkas atau cari dokumen yang sudah diunggah di **Dokumen terbaru**. Filter **Perlu diperiksa** menampilkan pekerjaan yang masih tertahan.
2. Cocokkan isian aktif dengan halaman sumber. Kotak biru menunjukkan lokasi bacaan jika posisi tersedia dan cocok dengan gambar. Di ponsel, pilih **Halaman penuh** untuk melihat konteks atau **Fokus ke isian** untuk melihat bagian yang ditandai. Jika tidak ada penanda, periksa halaman secara langsung.
3. Pilih **Sesuai dengan sumber** atau perbaiki nilai lalu **Simpan koreksi**. Untuk usulan opsional yang tidak ada di sumber, centang pilihan tersebut dan simpan. Jumlah sisa isian mengukur pekerjaan yang belum selesai. Nilai yang sudah diperiksa tetap bisa salah.
4. Periksa kembali semua hasil. Centang konfirmasi lalu pilih **Setujui dan teruskan** bila semua syarat terpenuhi. Pilih Excel, CSV atau JSON dan klik **Unduh hasil**. Gunakan **Detail lengkap** bila perlu memeriksa anggota KK, menandai isian baru atau mengganti versi.

## Menelusuri keputusan teknis

1. Pilih **Studio alur** dari hasil untuk membuka dokumen yang sama di [kanvas](http://localhost:8787/#/alur/studio). Panel **Simulasi** hanya menguji rancangan alur.
2. Saat mengantre, lihat jumlah halaman yang telah diproses. Setelah pembacaan, buka **Ekstraksi terstruktur** untuk jumlah usulan dari label dan kalimat. Buka **Hasil ekstraksi** untuk nilai, halaman dan statusnya. **Periksa jejak dan bukti** membuka sepuluh langkah pemrosesan.
3. Buka **Lihat bukti di Dokumen**. Bandingkan calon isian dengan sumber. Pada **Verifikasi**, buka riwayat OCR adaptif untuk melihat alasan percobaan, luas area, durasi, dan kandidat yang tersedia sesuai izin. Menyalin kandidat hanya mengisi draf. Periksa sebelum menyimpan.
4. Jika ada dua nominal yang berbeda, sistem menyimpan keduanya secara terenkripsi dan menahan kolom. Pilih salah satu bacaan yang didukung bukti atau gunakan **Tandai di halaman**. Jika sebuah usulan opsional ternyata tidak ada pada sumber, gunakan kotak centang yang menyatakan hal itu. Nilai tersimpan sebagai `null` dengan status `tidak_ditemukan`. Kolom yang tidak tercakup aturan dapat ditambahkan dengan menandai area dan memberi label baru.
5. Kembali ke **Proses berkas** dan cek apakah masih ada halangan. Setelah memeriksa bukti pilih **Setujui dan teruskan**. **Keluaran** menampilkan versi yang telah dilepas. Unduh JSON, CSV, XLSX atau hasil per kolom dalam JSON. Perubahan pada versi yang disetujui menahan kembali keluaran sampai disetujui ulang.

Versi lama tetap memiliki jejak saat versi tersebut diproses. Untuk menerapkan algoritme baru, unggah versi pengganti lewat **Ganti versi** di Dokumen. Proses ini membuat versi baru dan menahan ekspor selama pemrosesan.

## Yang dikerjakan secara lokal

PDF digital memakai lapisan teks yang memenuhi syarat. Pindaian melalui OCR lokal. Setelah klasifikasi per halaman dan ekstraktor khusus, aturan lokal mencari label Indonesia dan Inggris serta pola kalimat pembiayaan. Dalam alur dengan pemeriksaan wajib, aturan ini bekerja tanpa Qwen. Setiap usulan harus cocok dengan satu lokasi sumber yang valid. Area bukti dapat mencakup satu baris bila mesin mengembalikan seluruh baris sebagai satu kotak.

Tujuh kolom tetap mencakup nomor, tanggal, perihal, departemen, organisasi, total dan mata uang. Objek `record.tambahan` memuat nilai terverifikasi untuk `tenor`, `jatuh_tempo`, `tujuan`, `komoditas` dan `negara_tujuan` bila tersedia. Pencocokan kalimat terbatas pada pola yang didukung. Foto buram, gambar tabel, susunan baru atau nilai yang muncul berulang dapat memerlukan penandaan manual.

API `GET /api/v1/documents/{id}/workflow?progress=true` menyediakan hitungan halaman saat pekerjaan masih berlangsung. Tanpa parameter itu klien lama memperoleh bentuk respons semula. `GET /api/v1/documents/{id}/agent-runs` memberikan alasan, urutan, dan proporsi area percobaan. Usulan privat tersedia hanya untuk petugas berizin di endpoint kandidat. `GET /api/v1/documents/{id}/export?format=xlsx&version_id={versi}` memeriksa versi dan izin yang sama dengan ekspor lain. Isi sel disimpan sebagai teks, termasuk kode dengan nol awal.

## Hubungan dengan tiga penelitian

| Sumber primer | Adaptasi pada produk | Batas penerapan |
| --- | --- | --- |
| Wen dkk. (2026), [OCR-Agent, bagian III](https://arxiv.org/html/2602.21053v1) | `agentic/policy.py` dan `tools.py` menyaring alat menurut jenis isian, halaman, mesin, wilayah, memori dan anggaran. Riwayat per versi mencegah pengulangan yang gagal dan mendahulukan strategi daerah baru. Satu pengulangan identik boleh dilakukan setelah gangguan sementara. | Makalah memakai refleksi VLM pada OCRBench v2. Produk memakai keputusan deterministik yang dapat diaudit dan batas waktu lokal. |
| Amjad, Sthapit dan Syed (2025), [sistem ekstraksi formulir, bagian 4.3 sampai 4.6](https://arxiv.org/html/2505.13504v1) | `learning/retry_rewards.py` membandingkan strategi pembacaan pertama dengan hasil verifikasi. Konteksnya jenis dokumen, kolom, mesin dan kondisi kontras. Keputusan petugas menjadi sinyal untuk menentukan eksperimen berikutnya. | Metode makalah juga mencakup pengoptimalan prompt dan reinforcement learning. Di sini pembandingan dilakukan luring dengan umpan balik biner. Belum ada pelatihan atau aktivasi kebijakan RL. |
| Wang dkk. (2026), [AgenticOCR, bagian 3.1 dan 3.3](https://arxiv.org/html/2602.24134v1) | Pembacaan ulang diarahkan ke kotak isian bermasalah. Untuk nominal dengan digit rusak, sistem dapat mengambil lokasi dari label tanpa menebak digit. Jejak mencatat bagian halaman yang dibaca ulang. | Riset berfokus pada tanya jawab dokumen. Produk memakai skema dan bukti sebagai pemilih area. Pembacaan awal pindai tetap mencakup halaman penuh. Tidak ada RAG. |

Ketiga rujukan di atas adalah naskah arXiv. Hasil studi tersebut tidak mengukur akurasi sistem ini pada dokumen Indonesia.

## Batas dan evaluasi

Pembacaan ulang regional memeriksa NIK, tanggal tertentu, nomor dokumen, nomor sertifikat, NPWP, nominal dan tenor sesuai jenis dokumen. Angka `0,82` merupakan ambang heuristik untuk memilih bacaan yang memerlukan pemeriksaan. NIK tetap melalui validasi identitas tersendiri. Batas area 85% diadaptasi dari penalti area pada AgenticOCR dan dijadikan batas keras untuk pembacaan isian. Kotak di atas 2 juta piksel, sisi kurang dari 8 piksel, atau koordinat yang tidak sesuai ukuran gambar ditolak. Pembacaan halaman alternatif masih dimungkinkan untuk NIK dengan lokasi valid. Proporsi area di jejak tidak mengukur penghematan waktu atau VRAM.

Pada `GET /api/v1/learning/strategy-performance`, bagian `feedback` memakai percobaan regional pertama per isian. Kecocokan dengan verifikasi diberi nilai 1. Ketidakcocokan atau percobaan tanpa perbaikan dengan nilai akhir yang valid diberi 0. Gangguan alat, konflik, tinjauan berulang, data demo, kelompok uji tertahan, dan versi yang belum disetujui tidak dihitung. Perubahan tinjauan menarik kembali kontribusi lama. Catatan umpan balik hanya berisi pengenal label, kebijakan, alat, jenis kontras dan hasil perbandingan.

Untuk setiap tindakan, sistem menghitung batas bawah kredibel satu sisi 95% dengan prior Beta(1,1). Usulan uji muncul jika ada dua tindakan pada konteks yang sama dan batas bawah tindakan pertama melampaui batas atas tindakan kedua. Jika bukti belum cukup, statusnya `insufficient_data`. Usulan hanya berlaku untuk eksperimen luring. Data observasional dipengaruhi pemilihan tindakan dan petugas yang melihat usulan. Sebelum mengubah kebijakan, bandingkan kedua cara pada sumber independen berlabel yang sama dan pisahkan kelompok dokumen latih, validasi dan uji. Laporkan kecocokan per isian, kesalahan yang lolos, tingkat pemeriksaan manusia, luas area dan latensi p95 per perangkat.
