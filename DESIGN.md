# Sistem Desain DocIntel Lokal

Dokumen ini menjadi acuan visual dan bahasa antarmuka DocIntel Lokal untuk Indonesia Eximbank, supaya seluruh halaman konsisten, ramah bagi petugas bank, dan tetap terukur bagi tim teknis.

Dial: ENERGY 1 / RHYTHM 2 / MOTION 1

## Untuk siapa tampilan ini

Pemakai utamanya adalah petugas operasional bank yang mengunggah dokumen, mengekspor hasil baca, dan memeriksa nilai yang meragukan terhadap gambar aslinya. Tim teknis dan manajemen operasional memakai halaman Ringkasan, AutoML & Model, dan Alur Dokumen untuk memantau antrean, tingkat tinjauan petugas, uji data, serta rilis pembaruan model secara aman.

## Keputusan visual utama

- **Meja abu-abu dingin, lembar putih bersih.** Latar kerja memakai `--desk` (`#f4f6f9` terang, `#0b1120` gelap) dengan lembar dokumen `--sheet` (`#ffffff` terang, `#111827` gelap) dan garis tipis `--line` (`#e2e8f0` terang, `#273449` gelap). Tanpa krem dan tanpa gradien dekoratif.
- **Motif identitas: garis atas tegas pada angka eksekutif.** Kartu angka utama di halaman Ringkasan dan hasil simulasi memakai garis atas `2.5px solid var(--rule-strong)` yang tegas seperti lembar laporan eksekutif bank, dipadukan dengan tanda sudut dokumen pada logo `DocIntel`.
- **Satu warna aksen: biru kobalt (`--brand`).** Terang `#1d4ed8` (`--brand-soft: #eef2ff`), gelap `#60a5fa` (`--brand-soft: #1e293b`). Dipakai hanya pada tombol aksi utama, tab aktif, penanda halaman aktif di rel navigasi, dan angka terukur utama.
- **Hijau, kuning, dan merah khusus untuk status nyata.** Siap dipakai (`--ok`), perlu dicek atau waspada (`--warn`), dan gagal atau tertahan (`--bad`). Ketiganya tidak pernah dipakai sebagai hiasan dan selalu didampingi kata.
- **Rel navigasi gelap yang terkelompok dan bisa diciutkan.** Navigasi dibagi menjadi dua kelompok: **Operasional** (Ringkasan, Dokumen, Tinjauan & Audit) dan **Kualitas & Model** (AutoML & Model, Alur Dokumen). Pada desktop (`>= 1100px`) dan tablet (`700-1099px`), rel dapat diciutkan menjadi ikon sambil mempertahankan penanda halaman aktif. Pada ponsel (`< 700px`), rel berubah menjadi bilah atas ringkas dengan laci menu berlabel **Menu** yang dapat ditutup dengan tombol `Escape`.
- **Satu keluarga huruf sistem tanpa unduhan internet.** `Segoe UI Variable` dengan cadangan `system-ui` karena aplikasi berjalan penuh dalam mode offline. Angka memakai `tabular-nums`; huruf monospace (`Cascadia Mono`, `Consolas`) hanya untuk rincian teknis, JSON, versi model, dan teks mentah OCR.
- **Tiga titik potong responsif.** Desktop (`>= 1100px`), tablet (`700-1099px`), dan ponsel (`< 700px`), tanpa gulir mendatar dan dengan sasaran sentuh minimal 44 px pada tombol dan tab.
- **Gerak minimal (MOTION 1).** Hanya transisi warna halus saat disentuh (120 ms), tanpa animasi berulang tak berujung, dan berhenti penuh saat `prefers-reduced-motion: reduce` aktif.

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
| `shell.css` | Rel navigasi terkelompok dengan tombol ciut, laci ponsel, dan halaman masuk |
| `dashboard.css` | Halaman Ringkasan (KPI, alur 3 bagian, grid waffle, grafik kecepatan & VRAM, simulator), Tinjauan & Audit, dan AutoML & Model |
| `documents.css` | Zona unggah Tunggal/Batch, daftar berkas, panel inspeksi, dan panel ketepatan |
| `flow.css` | Halaman Alur Dokumen (kanvas jalur 10 langkah dan hasil baca) |
| `teach.css` | Jendela Tandai di gambar dan daftar Yang sudah diajarkan |

Komponen selalu memakai variabel token CSS dan tidak memakai warna langsung, sehingga mode terang dan mode gelap sama-sama konsisten.
