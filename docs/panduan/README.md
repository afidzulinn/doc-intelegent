# Panduan DocIntel

| Pilih sistem operasi | Baca petunjuk lengkap | Cetak dua halaman | Sunting sumber |
| --- | --- | --- | --- |
| Windows 11 | [PowerShell dan WSL 2](../instalasi-windows.md) | [PDF](instalasi-windows.pdf) | [LaTeX](instalasi-windows.tex) |
| Linux | [Docker Engine dan SSH](../instalasi-linux.md) | [PDF](instalasi-linux.pdf) | [LaTeX](instalasi-linux.tex) |
| macOS | [Apple silicon dan Intel](../instalasi-macos.md) | [PDF](instalasi-macos.pdf) | [LaTeX](instalasi-macos.tex) |

Gunakan [panduan CPU luring](../instalasi-luring.md) untuk mesin tanpa internet. Untuk menyusun ulang ringkasan per sistem, simpan [templat bersama](instalasi-os.tex) di folder yang sama. Jalankan dua perintah pdfLaTeX di bawah dengan nama berkas sistem operasi yang dipilih. Kompilasi berkas seperti `instalasi-macos.tex` secara langsung.

Untuk tim instalasi, buka [Panduan Docker dan GPU NVIDIA](instalasi-gpu.pdf). Berkas [LaTeX](instalasi-gpu.tex) dapat dikompilasi sendiri. Gunakan dua perintah pdfLaTeX di bawah dengan nama berkas `instalasi-gpu.tex`.

Halaman 15 dan 16 membahas ekstraksi dengan Qwen3-VL dan daftar kolom PostgreSQL. Di repositori lengkap, baca `docs/qwen-vl.md` dan buka `docs/kolom-dokumen.csv` untuk menelusuri pemetaan sumber. Di ZIP LaTeX, kedua berkas tersebut berada di folder utama.

[Buka panduan PDF](panduan-docintel.pdf) atau [unduh contoh latihan](latihan-docintel.pdf). Gunakan halaman 14 untuk membuat ruang latihan terpisah, kemudian ikuti halaman 5 sampai 8. Port layanan utama adalah 8787. Contoh latihan memakai 18973.

## Menyunting dan membangun ulang

Sunting [panduan-docintel.tex](panduan-docintel.tex) dan pertahankan folder `gambar/` di sebelahnya. Gunakan pdfLaTeX dengan paket Latin Modern, TeX Gyre, TikZ, geometry, graphicx, xcolor, microtype dan hyperref. Jalankan kedua perintah dari folder ini agar posisi diagram dan tautan antarhalaman tersusun dengan benar.

```sh
pdflatex -no-shell-escape -halt-on-error -interaction=nonstopmode panduan-docintel.tex
pdflatex -no-shell-escape -halt-on-error -interaction=nonstopmode panduan-docintel.tex
```

Setiap halaman menggunakan koordinat milimeter pada A4. Periksa batas paragraf, gambar, penunjuk halaman, URL dan perintah setelah mengganti teks. Semua gambar antarmuka berasal dari instalasi terpisah yang hanya memproses data sintetis.

## Berkas latihan

PDF latihan sudah siap pakai. Untuk membuat ulang contoh dari sumber sintetis, gunakan Python dengan PyMuPDF 1.28.2 dan jalankan `python buat_latihan.py`. Halaman pertama memuat teks PDF. Halaman kedua memuat bentuk huruf vektor tanpa lapisan teks sehingga harus dibaca melalui OCR.

Pemeriksaan contoh mencakup jalur baca kedua halaman, kewajiban tinjauan, persetujuan, antrean tujuan dan isi ekspor JSON serta CSV. Gunakan data acuan independen untuk menilai mutu operasional.
