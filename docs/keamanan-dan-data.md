# Keamanan dan pengelolaan data

Dokumen ini untuk pemilik sistem dan tim kepatuhan. Isinya: siapa boleh melihat apa, bagaimana dokumen diberi tingkat akses, dan keputusan yang masih harus diambil pemilik data.

## Prinsip

- Semua berjalan di mesin lokal. Dengan `OFFLINE_MODE=true`, koneksi ke alamat selain `127.0.0.1`, `::1`, atau `localhost` ditolak sebelum socket dibuka.
- Berkas asli, hasil OCR, dan potongan gambar disimpan terenkripsi.
- NIK lengkap, teks OCR, dan isi prompt tidak ditulis ke log.
- Pembatasan akses dijalankan oleh PostgreSQL (Row-Level Security), bukan hanya oleh aplikasi.

## Tingkat akses dokumen

| Tingkat | Diberikan bila | Siapa yang bisa membaca |
| --- | --- | --- |
| `general` | Dokumen punya penanda publik, misalnya "Standar Pelayanan" | Semua akun di tenant yang sama |
| `confidential` | Bawaan untuk dokumen naratif atau tidak dikenal, walau tanpa cap RAHASIA | Akun dengan izin `confidential:read` |
| `sensitive_pii` | KTP, KK, atau dokumen yang memuat NIK valid, NPWP, atau nomor rekening berlabel | Akun dengan izin `pii:read_sensitive`; NIK lengkap dan gambar asli butuh `pii:read_unmasked` |

Satu halaman KTP atau KK di dalam bundel membuat seluruh berkas menjadi `sensitive_pii`.

## Akun demo

| Akun | Bisa | Tidak bisa |
| --- | --- | --- |
| `klien-demo` | Unggah, baca, dan tanya dokumen tenant `exim-demo`; NIK tampil tersamar | Membuka gambar asli KTP/KK, halaman Evaluasi dan Sizing |
| `reviewer-demo` | Semua milik `klien-demo`, ditambah membuka gambar asli dan memverifikasi field | Halaman Evaluasi dan Sizing |
| `evaluator-admin` | Semua halaman, perbandingan model, ekspor dataset, hapus dokumen | |

Sandi ketiganya `EximDemo2026!` dan hanya untuk demo.

## Hal yang masih terbuka

- Dokumen lama tidak diklasifikasi ulang saat aturan berubah. Aturan baru berlaku untuk unggahan baru.
- Jawaban chat tampil saat model menulis, sebelum pemeriksaan bukti selesai. Bila pemeriksaan gagal, teksnya ditarik. Bila izin dicabut di tengah jawaban, paling lama sekitar satu detik teks masih bisa tampil.
- Berkas DOCX dan XLSX asli tidak disimpan; yang disimpan PDF hasil konversinya.

## Tujuan pemrosesan dan retensi

Tujuan MVP adalah mengekstrak field yang diperlukan untuk verifikasi KTP/KK, menerbitkan lookup metadata sertifikat, serta menjawab pertanyaan berdasarkan bukti dokumen yang diizinkan. Pencarian naratif dibatasi pada bagian sertifikat dan dokumen umum yang disetujui oleh pipeline. NIK mengikuti izin dan masking. Simpan dokumen, OCR, dan crop pada penyimpanan privat terenkripsi. Log dan audit mencatat kejadian dan ID dengan redaksi field sensitif. Jalur penghapusan menghapus indeks aktif, field, halaman, serta blob lokal terkait.

Pemilik sistem atau pengendali data perlu menetapkan dasar dan tujuan pemrosesan setiap jenis dokumen, daftar field wajib termasuk kebutuhan NIK penuh, peran yang boleh melihat atau mengunduh sumber asli, masa simpan per jenis data, prosedur penghapusan di cadangan, serta proses permintaan subjek data. Nilai 30 hari di konfigurasi adalah usulan retensi cadangan. Verifikasi penghapusan salinan cadangan memerlukan job retensi yang ditetapkan oleh pemilik sistem.
