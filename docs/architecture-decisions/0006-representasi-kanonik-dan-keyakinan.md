# ADR 0006: Representasi dokumen kanonik dan kebijakan keyakinan

Status: diterima, 27 November 2026.

## Representasi kanonik

Semua mesin baca (lapisan teks PDF, PP-OCR, PaddleOCR-VL, Docling) diubah ke satu bentuk yang tidak bergantung vendor, didefinisikan dengan Pydantic di `app/canonical/` dengan versi skema `canon-1`:

- dokumen: ID, versi, halaman, segmen (dokumen di dalam satu berkas), asal-usul;
- halaman: nomor, ukuran, cara dibaca (`digital_text`, `ocr`, `vlm`), mesin dan versinya, metrik kualitas, transformasi yang diterapkan;
- blok teks, baris, kata dengan kotak dalam koordinat halaman asli;
- tabel: baris, kolom, sel (dengan rentang baris/kolom untuk sel gabungan), teks dan kotak tiap sel;
- nilai yang diambil: nama, nilai mentah, nilai ternormalisasi, tipe data, status, bukti (halaman, teks sumber, kotak atau penanda "koordinat tidak tersedia"), metode, model, status verifikasi.

Teks tidak dirata-ratakan menjadi satu string sebelum ekstraksi. Keluaran asli tiap mesin disimpan terenkripsi agar bisa diproses ulang.

## Status nilai

`extracted`, `not_present`, `unreadable`, `ambiguous`, `conflicting`, `requires_review`, `verified`, `rejected`. Nilai yang tidak ada tidak diisi dengan tempat penampung (nol, tanggal sembarang, teks buatan); nilainya `null` dengan status yang menjelaskan.

## Keyakinan

- Yang disimpan hanya keyakinan asli dari model yang memang mengeluarkannya (skor pengenalan PP-OCR per baris).
- Skor dari LLM tidak dipakai sebagai peluang.
- Keputusan otomatis ("diterima tanpa dicek") tidak diambil dari skor, tetapi dari aturan yang bisa diperiksa: format valid, cocok dengan pembaca kedua, kecocokan antar-nilai (NIK dan tanggal lahir), posisi sesuai skema. Ketepatan aturan itu diukur dari koreksi petugas (`app/field_quality.py`, batas bawah 95% Beta).
