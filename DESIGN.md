# Sistem desain DocIntel

Dokumen ini untuk siapa pun yang mengubah tampilan. Isinya keputusan visual dan alasannya, supaya perubahan berikutnya tetap satu bahasa.

## Untuk siapa tampilan ini

Pemakai utamanya petugas bank yang mengunggah dokumen dan menanyakan isinya, lalu pemeriksa yang mencocokkan hasil baca dengan gambar asli. Mereka bukan orang teknis. Tim teknis memakai dua halaman tambahan (Uji Model dan Kebutuhan Server).

Tampilan sebelumnya memakai latar krem, judul berhuruf serif, garis-garis tipis, dan angka monospace di mana-mana. Kombinasi itu terasa seperti templat buatan mesin dan menyulitkan pemakai awam, jadi diganti seluruhnya.

## Keputusan utama

- **Meja abu-abu dingin, lembar putih.** Latar halaman `--desk`, isi di atas lembar `--sheet`. Tidak ada krem dan tidak ada gradien.
- **Satu warna tinta: nila stempel (`--brand`).** Dipakai hanya untuk hal yang bisa ditekan. Asalnya dari tinta stempel pada dokumen resmi.
- **Hijau, kuning, merah khusus untuk keadaan dokumen.** Siap, perlu dicek, gagal. Ketiganya tidak pernah dipakai sebagai hiasan.
- **Rel navigasi gelap di kiri.** Navigasi, nama akun, dan janji privasi ada di rel; meja kerja bebas dari bilah atas. Di layar sempit rel menjadi bilah atas dengan menu lipat.
- **Satu keluarga huruf.** Huruf sistem (`Segoe UI Variable` dengan cadangan `system-ui`), karena aplikasi berjalan tanpa internet dan tidak boleh mengunduh huruf. Judul dibedakan dengan bobot dan ukuran, bukan dengan serif. Monospace hanya untuk rincian teknis.
- **Tanda status berupa titik berwarna dan satu kata.** Bukan label huruf besar.
- **Sudut membulat menurut peran.** Lembar 10 px, kontrol 8 px, tanda status membulat penuh.
- **Gerak minimal.** Hanya perubahan warna saat disentuh (120 ms). Semua berhenti bila `prefers-reduced-motion` aktif.

## Bahasa di layar

Aturan paling penting: tulis dari sisi pemakai, bukan dari sisi mesin.

| Jangan | Pakai |
| --- | --- |
| 4417 ms per dokumen | 4,4 detik per dokumen |
| Median (p50), Ekor (p95) | Biasanya selesai dalam ..., paling lama ... |
| Keyakinan 99% | Yakin, Cukup yakin, Ragu (dengan meter tiga langkah) |
| `perlu_verifikasi`, needs_review | Perlu dicek |
| Batas bawah 95% Beta(...) | Bisa diandalkan, Perlu lebih banyak pengecekan |

Angka teknis tidak dibuang. Angka itu dilipat di bawah **Rincian teknis** atau **Rincian untuk tim teknis**, supaya tetap ada bagi yang memerlukan.

## Susunan berkas gaya

Semua di [web/src/styles/](web/src/styles/), diimpor oleh `app.css`.

| Berkas | Isi |
| --- | --- |
| `tokens.css` | Warna, huruf, dan radius untuk tema terang dan gelap |
| `base.css` | Tombol, kolom isian, tanda status, lembar, tabel, modal |
| `shell.css` | Rel navigasi dan halaman masuk |
| `documents.css` | Daftar berkas, lembar dokumen, panel ketepatan |
| `flow.css` | Halaman Alur Dokumen: kanvas, simpul langkah, hasil baca |
| `teach.css` | Jendela Tandai di gambar (gambar halaman, kotak, isian) dan daftar Yang sudah diajarkan |

Komponen memakai token, tidak pernah warna langsung. Tema gelap hanya mendefinisikan ulang token.

## Yang sudah diperiksa

Pada 26 November 2026, setiap halaman dipotret di Chrome pada lebar 1440 px (terang dan gelap) dan 390 px. Pemeriksaan otomatis pada tiap halaman: tidak ada teks berkontras di bawah 4,5:1, tidak ada gulir mendatar, tidak ada kontrol lebih kecil dari 40 px, kecuali kolom berkas tersembunyi yang memang tidak terlihat.

Halaman Alur Dokumen diperiksa dengan cara yang sama pada 27 November 2026. Keadaan tiap simpul (selesai, dilewati, perlu perhatian, berjalan) selalu ditulis dengan kata, tidak hanya warna.

Yang belum: uji dengan pembaca layar, dan uji dengan pemakai sungguhan.
