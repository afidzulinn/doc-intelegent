# ADR 0004: Penyimpanan berkas terenkripsi lokal di balik antarmuka

Status: diterima, 27 November 2026.

## Konteks

Prompt induk meminta penyimpanan objek yang kompatibel dengan S3. Repo menyimpan berkas asli, cache OCR per halaman, dan potongan bukti di `EncryptedFileStore` (Fernet, kunci dari lingkungan) di disk lokal. Gambar asli tidak pernah ditimpa.

## Keputusan

Pertahankan `EncryptedFileStore` sebagai implementasi bawaan dan jadikan antarmukanya (`write_bytes`, `read_bytes`, `delete_prefix`) kontrak penyimpanan objek. Adaptor S3 (MinIO di lokasi bank) ditambahkan sebagai implementasi kedua bila penerapan butuh lebih dari satu server. Enkripsi di sisi aplikasi tetap dipakai juga di atas S3, sehingga isi tidak terbaca walau bucket bocor.

Lapisan data:

- Bronze: `<tenant>/<dokumen>/v<n>/original.enc` (tidak pernah diubah), metadata di `documents` dan `document_versions`.
- Silver: cache OCR per halaman, gambar yang sudah diproses, representasi kanonik, hasil tabel, nilai kandidat.
- Gold: nilai dan tabel yang sudah disetujui, siap diekspor.
