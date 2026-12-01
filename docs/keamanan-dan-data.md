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

Demo memakai satu akun, `admin` (sandi `EximDemo2026!`, hanya untuk demo), yang memegang semua izin di ruang kerja `exim-demo`: unggah, baca, membuka gambar asli KTP/KK, mengecek dan membetulkan nilai, menandai letak nilai di gambar, dan hapus dokumen.

Akun `klien-demo`, `reviewer-demo`, `evaluator-admin`, dan `tamu-cabang` dari versi sebelumnya dihapus saat server menyala; dokumen miliknya dialihkan ke `admin`.

Pemisahan izin tidak dihapus dari server. Setiap permintaan tetap dicek terhadap izin akun (`doc:read`, `doc:review`, `pii:read_unmasked`, dan seterusnya) dan terhadap ruang kerjanya, dan uji otomatis tetap membuktikan bahwa akun tanpa izin ditolak. Untuk pemakaian nyata dengan banyak orang, akun yang lebih sempit tinggal dibuat; satu akun bersama membuat jejak audit tidak bisa membedakan siapa yang mengubah apa.

## Hal yang masih terbuka

- Dokumen lama tidak diklasifikasi ulang saat aturan berubah. Aturan baru berlaku untuk unggahan baru.
- Berkas DOCX dan XLSX asli tidak disimpan; yang disimpan PDF hasil konversinya.

## Tujuan pemrosesan dan retensi

Tujuan pemrosesan adalah mengekstrak field yang diperlukan dari dokumen yang dipindai atau diunggah (KTP, KK, sertifikat, dan dokumen lain) beserta bukti letaknya, untuk dicek petugas dan dipakai sistem lain. Tidak ada tanya jawab atau pencarian isi dokumen. NIK mengikuti izin dan masking. Simpan dokumen, OCR, dan crop pada penyimpanan privat terenkripsi. Log dan audit mencatat kejadian dan ID dengan redaksi field sensitif. Jalur penghapusan menghapus field, halaman, serta blob lokal terkait.

Pemilik sistem atau pengendali data perlu menetapkan dasar dan tujuan pemrosesan setiap jenis dokumen, daftar field wajib termasuk kebutuhan NIK penuh, peran yang boleh melihat atau mengunduh sumber asli, masa simpan per jenis data, prosedur penghapusan di cadangan, serta proses permintaan subjek data. Nilai 30 hari di konfigurasi adalah usulan retensi cadangan. Verifikasi penghapusan salinan cadangan memerlukan job retensi yang ditetapkan oleh pemilik sistem.
