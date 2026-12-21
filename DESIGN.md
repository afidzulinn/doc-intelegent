# Sistem Desain DocIntel Lokal

Dokumen ini menjadi acuan visual dan bahasa antarmuka DocIntel Lokal untuk Indonesia Eximbank, supaya seluruh halaman konsisten, ramah bagi petugas bank, dan tetap terukur bagi tim teknis.

Dial: ENERGY 1 / RHYTHM 2 / MOTION 1

## Untuk siapa tampilan ini

Pemakai utamanya adalah petugas operasional bank yang mengunggah dokumen, mengekspor hasil baca, dan memeriksa nilai yang meragukan terhadap gambar aslinya. Tim teknis dan manajemen operasional memakai halaman Ringkasan, AutoML & Model, dan Alur Dokumen untuk memantau antrean, tingkat tinjauan petugas, uji data, serta rilis pembaruan model secara aman.

## Keputusan visual utama

Acuan visual sejak 21 Desember 2026: referensi Aksara (layar verifikasi KK dan halaman Benchmark).

- **Meja abu-abu kehijauan, kartu putih.** Latar `--desk` (`#f5f7f8` terang, `#0e1a1f` gelap), kartu `--sheet` (`#ffffff` terang, `#15242a` gelap), garis `--line` (`#dae2e5` terang, `#2a3e46` gelap). Kartu memakai radius 14 px dan bayangan tipis `--shadow-card`.
- **Satu warna aksen: teal (`--brand`).** Terang `#00786d` (hover `#005e55`), gelap `#2dd4bf`. Dipakai pada tombol utama, tab aktif, dan batang metrik. Semua pasangan teks lolos WCAG AA (minimal 4,5:1) pada permukaannya.
- **Hijau, kuning, dan merah khusus untuk status nyata.** `--ok`, `--warn`, `--bad`, selalu dengan kata. Pill status: `.pill`, `.pill-warn`, `.pill-bad`, `.pill-quiet`.
- **Header putih 72 px, bukan rel samping.** Merek di kiri, tab bergaris bawah 3 px di tengah, lalu bahasa, mode gelap, peran, dan avatar di kanan. Pemisah tipis memisahkan kelompok Operasional dan Lanjutan. Di bawah 1600 px pill peran disembunyikan, di bawah 1500 px ikon tab disembunyikan, dan di bawah 960 px tab pindah ke baris kedua yang bisa digeser. Tinggi header ada di `--header-h`, dipakai oleh elemen yang menempel.
- **Layar verifikasi dua kolom (1,58 : 1).** Kiri: kartu Dokumen sumber dengan stage bertitik, zoom 75 sampai 300%, legend, dan Riwayat agen dari data run. Kanan: kartu Hasil ekstraksi dengan tab anggota KK. Baris anggota terpilih ditandai teal (`--mark-row`) dan isian aktif ditandai emas (`--mark-cell`) di gambar halaman.
- **Benchmark hanya angka terukur.** Halaman Benchmark membaca run evaluasi terbaru lewat `GET /api/v1/quality/evaluation`. Tanpa run, halaman menampilkan "Belum ada hasil evaluasi". Data sintetis selalu diberi peringatan.
- **Terjemahan browser dimatikan.** `index.html` memakai `translate="no"`, karena terjemahan otomatis mengubah nilai hasil baca (misalnya nama kota). Bahasa antarmuka diatur oleh pengalih EN/ID.
- **Huruf sistem tanpa unduhan.** Arial dengan cadangan Helvetica dan `system-ui`, karena aplikasi berjalan offline. Angka memakai `tabular-nums`. Monospace hanya untuk rincian teknis.
- **Gerak minimal (MOTION 1).** Hanya transisi warna 120 ms, berhenti saat `prefers-reduced-motion: reduce`.

## Bahasa di layar

Aturan utama: tulis dalam bahasa Indonesia yang lugas dari sisi petugas bank, bukan istilah mesin. Tidak ada em dash di teks antarmuka maupun dokumentasi.

| Hindari | Pakai |
| --- | --- |
| 300 ms per dokumen (tanpa konteks) | 0,30 detik per dokumen |
| `perlu_verifikasi`, `needs_review` | Perlu dicek |
| `ready` | Siap dipakai |
| Keyakinan 99% | Yakin, Cukup yakin, Ragu (meter tiga tingkat) |
| Batas bawah 95% Beta(...) di baris utama | Bisa diandalkan, Perlu lebih banyak pengecekan (angka teknis dilipat di bawah Rincian teknis) |
| Proyeksi ditulis seperti angka uji langsung | Label tegas **Estimasi** vs **Terukur** |

## Susunan berkas gaya

Semua berada di `web/src/styles/` dan diimpor melalui `app.css`.

| Berkas | Isi |
| --- | --- |
| `tokens.css` | Token warna tema terang dan gelap (terverifikasi WCAG AA), huruf, dan radius |
| `base.css` | Reset, kursor pointer dasar, tombol, kolom isian, tab, tanda status, tabel, modal |
| `shell.css` | Header atas dengan tab, pill status, avatar, dan judul halaman |
| `dashboard.css` | Halaman Ringkasan, Tinjauan & Audit, AutoML & Model, dan Benchmark |
| `documents.css` | Zona unggah Tunggal/Batch, daftar berkas, panel inspeksi, dan panel ketepatan |
| `flow.css` | Halaman Alur Dokumen (kanvas jalur 10 langkah dan hasil baca) |
| `teach.css` | Jendela Tandai di gambar dan daftar Yang sudah diajarkan |
| `workspace.css` | Proses dokumen dan layar verifikasi (diimpor oleh `ClientWorkspace.tsx`) |

Komponen selalu memakai variabel token CSS dan tidak memakai warna langsung, sehingga mode terang dan mode gelap sama-sama konsisten.
