# ADR 0002: Antrean pekerjaan tetap di PostgreSQL

Status: diterima, 27 November 2026.

## Konteks

Prompt induk menyebut RabbitMQ dan Celery sebagai kandidat awal, tetapi juga meminta menghindari layanan yang tidak perlu dan menyesuaikan dengan repo. Repo sudah punya antrean di tabel `ingest_jobs` dengan `SELECT ... FOR UPDATE SKIP LOCKED`, retry terbatas, checkpoint per halaman, dan pengaman memori. Penerapan acuan adalah satu server luring.

## Keputusan

Antrean tetap di PostgreSQL. Kekurangan yang diminta prompt induk ditambahkan di tabel yang sama:

- backoff eksponensial (`not_before`);
- pengambilan ulang pekerjaan macet (pekerjaan `processing` yang `locked_at`-nya melewati batas dan tidak punya detak jantung);
- `cancel` dan `retry` lewat API;
- status akhir `dead_letter` setelah percobaan habis, dengan alasan dan kelas kesalahan (bisa diulang / permanen);
- prioritas dan antrean terpisah untuk pekerjaan CPU dan GPU (kolom `queue`).

Alasannya: status pekerjaan dan status dokumen berubah dalam satu transaksi yang sama, sehingga tidak perlu outbox untuk konsistensi; tidak ada layanan tambahan yang harus dijaga di jaringan bank; jumlah pekerjaan per detik jauh di bawah batas PostgreSQL.

## Kapan ditinjau ulang

Pindah ke RabbitMQ + Celery (atau sejenisnya) bila salah satu terjadi: lebih dari sekitar 50 worker menarik pekerjaan bersamaan, pekerjaan harus dibagi ke banyak server di luar satu basis data, atau tim operasi bank mewajibkan broker pesan. Antarmuka `JobQueue` di kode dibuat agar penggantian tidak menyentuh logika pemrosesan.
