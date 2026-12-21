# Pembacaan dinamis dengan cakupan baca

**Tujuan:** agen membaca halaman sampai habis. Jenis yang dikenal terisi lengkap (KK: 17 kolom anggota). Jenis baru dibaca apa adanya, dengan label dan tabel dari dokumen itu sendiri. Setiap nilai punya bukti di halaman. Tidak ada nilai karangan.

**Disetujui pengguna, 21 Desember 2026:** pendekatan gabungan. Pembaca berbasis aturan berjalan dulu. Agen mengukur cakupan. Qwen hanya membaca baris yang belum masuk isian, dan setiap usulannya harus ditemukan lagi di teks OCR. Dokumen ini melanjutkan [pilihan jenis dokumen](2026-12-21-pilihan-jenis-dokumen.md).

## Pendekatan yang dipertimbangkan

| Pendekatan | Kelebihan | Kekurangan |
|---|---|---|
| Aturan tata letak saja | Cepat di CPU, bukti tepat, tidak mengarang | Gagal pada tata letak yang tidak terduga |
| Qwen membaca bebas | Paling luwes | Model 4B belum terukur, lambat tanpa GPU, bisa mengarang |
| **Gabungan dengan agen (dipilih)** | Aturan menangani yang pasti, Qwen hanya mengisi sisa, semua nilai dibuktikan | Ambang cakupan perlu dikalibrasi pada sampel berlabel |

## Desain

1. **Tabel KK bernomor.** `app/readers/kk_table.py` mencari baris penomoran kolom `(1)`..`(17)`. Kata di baris data masuk ke kolom yang paling bertumpang tindih secara horizontal. Kolom n menjadi `MEMBER_COLUMNS[n-1]`. Tabel pertama dan kedua disambung lewat kolom "No". Nilai hanya mengisi kolom yang masih kosong. Baris tabel yang terbaca dicatat sebagai `ExtractedVersion.consumed`.
2. **Cakupan baca.** `app/readers/dynamic.py` mengelompokkan kata menjadi baris. Sebuah baris dianggap tercakup jika ada kata di dalam kotak bukti isian, baris anggota, atau baris yang sudah dibaca. Rasio = baris tercakup / baris berisi huruf atau angka.
3. **Isian tambahan berbasis aturan.** Pasangan "Label: nilai" pada baris yang belum tercakup menjadi `lain.{label}`. Untuk `dokumen_umum` dan `unrecognized`, tabel dengan baris judul menjadi `tabel.{t}.{baris}.{kolom}`.
4. **Agen dan Qwen.** Jika rasio < `reading_coverage_target` (bawaan 0,85) dan Qwen aktif, Qwen membaca hanya baris yang belum tercakup. Usulan diterima jika `locate()` menemukannya di baris tersebut. Statusnya selalu `perlu_verifikasi`. Usulan lain dibuang dan dihitung.
5. **Laporan.** `summary["coverage"]` per halaman memuat rasio sebelum dan sesudah, jumlah isian dari aturan dan model, usulan yang ditolak, serta kotak baris yang belum tercakup. UI menampilkan rasio dan menandai baris itu di gambar halaman.

## Batas yang diketahui

- Bukti tabel kedua KK disimpan per baris dalam `consumed`, belum per sel di basis data. Kotak baris anggota tetap menunjuk tabel pertama.
- Cakupan dihitung per baris, bukan per kata. Judul dan tanda tangan selalu dihitung belum tercakup.
- Cakupan belum dipakai sebagai syarat tinjauan. Ambang 0,85 hanya memicu Qwen dan perlu dikalibrasi.

## Pengujian

- Tabel KK bernomor sintetis: kolom 7, 9, 10–17 terisi dan disambung lewat "No". Kolom yang sudah terisi tidak ditimpa.
- Cakupan: rasio dan baris yang belum tercakup benar.
- Dokumen umum: pasangan label dan tabel menjadi isian dinamis dengan kotak bukti.
- Qwen palsu: usulan yang ada di baris belum tercakup diterima. Usulan karangan dan usulan di baris yang sudah tercakup ditolak.
- End-to-end: PDF KK digital melewati worker dan menyimpan ke-17 kolom.
