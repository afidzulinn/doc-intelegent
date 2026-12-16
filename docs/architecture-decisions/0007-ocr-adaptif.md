# ADR 0007. OCR adaptif dalam worker yang ada

Tanggal keputusan 16 Desember 2026. Status diterapkan dalam kode, dinonaktifkan secara bawaan.

## Masalah

Sebuah halaman dapat memerlukan pembacaan ulang meski skor OCR tinggi. Pengulangan seluruh berkas menambah biaya, dapat merusak nilai yang benar, serta memperumit pembatalan dan audit. Data tidak boleh meninggalkan mesin.

## Keputusan

PostgreSQL tetap mengelola pekerjaan dan versi. LangGraph mengelola pilihan pembacaan tambahan dalam satu eksekusi worker. Langkah pertama memakai keluaran pembaca, ekstraktor dan validasi lama. Keputusan akhir melalui publikasi lama dalam satu transaksi. Gunakan aturan deterministik, daftar tindakan tertutup, anggaran terbatas dan konfirmasi manusia untuk identitas.

Simpan metadata terstruktur satu kali per versi dengan RLS. Simpan kandidat hanya dalam bentuk terenkripsi dan hanya pada mode pendamping atau aktif. Jangan simpan checkpoint LangGraph. Gunakan checkpoint halaman terenkripsi yang sudah tersedia untuk melanjutkan pekerjaan.

## Alternatif dan dampak

- Antrean kedua akan menggandakan penentuan pemilik pekerjaan, batas percobaan, dan penanganan kegagalan. Penguncian dan versi yang ada sudah mencukupi untuk satu mesin.
- Perulangan VLM pada setiap halaman menambah kebutuhan memori dan membawa risiko pembentukan digit yang tidak didukung bukti. Pembacaan visual dibatasi ke pemeriksaan lokal opsional.
- Satu ringkasan JSONB menjaga transaksi sederhana dan membatasi pertumbuhan baris. Analitik berskala besar mungkin memerlukan agregat terjadwal.
- Menonaktifkan fitur mengembalikan jalur pemrosesan awal. Versi terdahulu tetap tercatat. Langkah adaptif dapat terulang ketika worker berhenti sebelum transaksi berhasil.

Lihat [desain](../agentic-ocr/design.md) dan [laporan pengukuran](../agentic-ocr/testing-report.md).
