# Pilihan Jenis Dokumen dan Berkas Campuran: Rencana Implementasi

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Petugas memilih jenis dokumen yang ingin diekstrak. Sistem memecah berkas campuran per dokumen dan menerapkan pembaca yang sesuai untuk setiap jenis.

**Architecture:** Katalog jenis dokumen (`app/doc_catalog.py`) menjadi satu sumber untuk jenis, sensitivitas, aturan halaman, dan penanda. Setelah OCR, worker menetapkan jenis per halaman dengan batas pilihan petugas. Jika PDF memuat lebih dari satu dokumen, worker memecah PDF dan membuat dokumen anak. Setiap anak melalui alur yang sudah ada (tinjauan, ekspor, view) tanpa perubahan. Akta lahir dan invoice kesehatan mendapat pembaca baru.

**Keputusan:** Fase 5 di `docs/implementation-plan.md` menyebut tabel `document_segments`. Rencana ini memakai dokumen anak (`documents.parent_id`). Alasannya: semua kueri tinjauan, ekspor, alur kerja, dan view memakai kunci `(document_id, version_id)`. Tabel segmen akan mengubah sekitar 30 kueri. Dokumen anak tidak mengubahnya. Biayanya: anak membaca ulang OCR halamannya. Jalur peningkatan: salin checkpoint OCR terenkripsi induk ke halaman anak.

**Tech Stack:** Python 3.12, FastAPI, PostgreSQL (Alembic, forward-only), PyMuPDF, React 19 + TypeScript.

**Spec:** percakapan 21 Desember 2026. Petugas memilih satu atau beberapa jenis. Sistem menerapkan aturan jenis itu secara otomatis. Berkas campuran adalah kasus normal.

## Global Constraints

- Data pribadi: jangan mencetak, mencatat, atau menyimpan teks dan gambar dari `dataset/raw_*`. Test memakai data sintetis.
- Tanpa RAG, embedding, atau API AI eksternal. Qwen lokal hanya membantu ekstraksi.
- Jangan mengarang nilai. Nilai yang tidak ada menjadi `null` dengan status eksplisit.
- Tanpa em dash di UI, dokumen, dan laporan.
- Migrasi forward-only. Jangan mengubah migrasi yang sudah diterapkan. `app/structured/v1.py` tetap beku.
- Jangan commit kecuali diminta.
- Data kesehatan termasuk data pribadi spesifik. `invoice_kesehatan` dan `akta_lahir` memakai sensitivitas `sensitive_pii`.
- Venv saat ini tidak memiliki `onnxruntime`. Test baru memakai PDF digital (lapisan teks), bukan OCR pindaian.

## Review Focus

1. Dua KTP di dua halaman berbeda harus menjadi dua dokumen anak, bukan satu dokumen dengan isian yang saling menimpa.
2. Halaman yang jenisnya tidak dipilih ditandai `dilewati` dan tidak diekstrak.
3. Worker yang gagal di tengah pemecahan lalu diulang tidak boleh membuat dokumen anak ganda.
4. Jumlah rincian invoice yang tidak sama dengan total menahan isian `total` di `perlu_verifikasi`.
5. Unggahan tanpa pilihan jenis harus tetap berperilaku seperti sebelumnya.

---

### Task 1: Katalog jenis dan kontrak structured-2

**Files:**
- Create: `app/doc_catalog.py`, `app/structured/v2.py`, `migrations/versions/0014_document_selection.py`
- Test: `tests/test_document_selection.py`

**Interfaces:**
- Produces: `DocType` (frozen dataclass: `key, title, group, sensitivity, single_page, markers, fields`), `CATALOG: dict[str, DocType]`, `parse_selection(raw: list[str] | None) -> tuple[str, ...]` (ValueError untuk kunci tak dikenal), `marker_score(kind: str, text: str) -> float`, `catalog_payload() -> list[dict]`.
- Produces: `v2.COLUMNS`, `v2.REQUIRED`, `ALL_COLUMNS`, `ALL_REQUIRED`, `mapping(kind) -> dict | None`.
- Migrasi 0014: `documents.requested_types JSONB NULL`, `documents.parent_id TEXT NULL REFERENCES documents(id) ON DELETE CASCADE`, `documents.parent_version_id TEXT NULL`, `documents.source_pages INTEGER[] NULL`, view `hasil_akta_lahir` dan `hasil_invoice_kesehatan` dengan bentuk yang sama seperti 0013.

- [ ] Test: `parse_selection(["KTP", "kk", "ktp"]) == ("ktp", "kk")`, `parse_selection(["x"])` raise ValueError, `parse_selection(None) == ()`.
- [ ] Test: setiap kunci di `ALL_COLUMNS` ada di `CATALOG`, dan `CATALOG["invoice_kesehatan"].sensitivity == "sensitive_pii"`.
- [ ] Implementasi, lalu jalankan test migrasi yang ada (`tests/test_db_rls_and_migrations.py`).

### Task 2: Jenis per halaman dan segmentasi

**Files:**
- Create: `app/bundle.py`
- Modify: `app/ingest_pipeline.py` (`extract_version(..., requested_types=())`), `app/workflow/manager.py`
- Test: `tests/test_document_selection.py`

**Interfaces:**
- Produces: `assign_page_types(pages, requested: tuple[str, ...]) -> dict[int, str]`, `Segment(kind: str, pages: tuple[int, ...])`, `plan_segments(pages, page_types) -> list[Segment]`.
- Aturan: tanpa pilihan, perilaku lama. Jenis halaman di luar pilihan menjadi `dilewati`. Halaman `unrecognized` atau `dokumen_umum` memilih jenis terpilih dengan skor penanda tertinggi di atas 0. Jika hanya satu jenis terpilih, halaman bertulisan menjadi jenis itu. Halaman tanpa kata tetap `unrecognized`.
- Segmentasi: jenis `single_page` menjadi satu dokumen per halaman. Invoice ditutup pada halaman yang memuat baris total. Jenis lain menggabungkan halaman berurutan yang sejenis. `unrecognized` dan `dilewati` tidak membuat segmen.

- [ ] Test: dua halaman KTP menghasilkan dua segmen. KTP lalu KK dengan pilihan `("ktp",)` menghasilkan satu segmen dan halaman KK `dilewati`. Tanpa pilihan, `extract_version` mengembalikan jenis halaman yang sama seperti sebelumnya.

### Task 3: Pembaca akta lahir

**Files:**
- Create: `app/readers/__init__.py`, `app/readers/number_words.py`, `app/readers/akta_lahir.py`
- Modify: `app/ingest_pipeline.py`, `app/extractors.py` (klasifikasi `AKTA KELAHIRAN`)
- Test: `tests/test_document_readers.py`

**Interfaces:**
- Produces: `words_to_int(text: str) -> int | None`, `words_date_iso(text: str) -> str | None`, `extract_akta_lahir_fields(page, review_threshold) -> list[ExtractedFieldCandidate]`.

- [ ] Test: `words_to_int("dua ribu lima belas") == 2015`, `words_to_int("seribu sembilan ratus sembilan puluh delapan") == 1998`, `words_date_iso("dua belas januari dua ribu lima belas") == "2015-01-12"`.
- [ ] Test: halaman sintetis format kutipan akta modern menghasilkan nomor, nama, tempat dan tanggal lahir, anak ke, jenis kelamin, ayah, ibu, tempat dan tanggal terbit.

### Task 4: Pembaca invoice kesehatan dinamis

**Files:**
- Create: `app/readers/invoice.py`
- Modify: `app/ingest_pipeline.py`, `app/extractors.py`
- Test: `tests/test_document_readers.py`

**Interfaces:**
- Produces: `has_total_line(page) -> bool`, `extract_invoice_fields(page, review_threshold) -> list[ExtractedFieldCandidate]`.
- Isian inti: `penyedia, nomor_invoice, tanggal_invoice, nama_pasien, total, mata_uang, jumlah_rincian`. Rincian: `rincian.{n}.{kolom}` dengan kolom kanonik `tanggal, kode, uraian, jumlah, nominal`, atau nama kolom dokumen bila tidak dikenal. Ringkasan: `ringkasan.{label}`. Isian lain: `lain.{label}`.
- Pemeriksaan: jumlah `nominal` sama dengan `total`. Jika ada baris tagihan akhir, total ditambah baris di antaranya sama dengan tagihan akhir.

- [ ] Test: halaman sintetis bergaya nota optik (diskon dalam kurung) memberi total 2182500.00 dengan status `ditemukan`. Rincian yang tidak cocok membuat `total` berstatus `perlu_verifikasi`.

### Task 5: Pemecahan berkas di worker dan API unggah

**Files:**
- Modify: `app/ingest.py`, `app/ingest_worker.py`, `app/routes/documents.py`, `app/routes/catalog.py`
- Test: `tests/test_document_selection.py`

**Interfaces:**
- Produces: `POST /api/v1/documents/batch` menerima `doc_types` (form, boleh berulang atau dipisah koma). `GET /api/v1/catalog/document-types`. Detail dokumen memuat `requested_types`, `parent`, `children`.
- Induk yang dipecah: `status = 'split'`, `doc_type = 'campuran'`, tanpa isian. ID anak deterministik (`uuid5(parent_version_id, index)`), jadi pengulangan tidak membuat anak ganda. Anak tidak pernah dipecah lagi.

- [ ] Test: PDF digital dua halaman KTP sintetis dengan pilihan `ktp` menghasilkan induk `split` dan dua anak dengan `source_pages` `[1]` dan `[2]`. Memproses ulang versi induk tidak menambah anak.

### Task 6: Jenis baru di seluruh lapisan dan UI

**Files:**
- Modify: `app/workflow/policy.py`, `app/agentic/contracts.py`, `app/routes/review.py`, `app/workflow/actions.py`, `app/structured/planner.py`, `app/structured/qwen.py`, `app/routes/workflow.py`, `app/document_flow.py`, `web/src/labels.ts`, `web/src/api/client.ts`, `web/src/workspace/ClientWorkspace.tsx`, `web/src/workspace/DocumentReview.tsx`, `docs/kolom-dokumen.csv`, `docs/implementation-plan.md`
- Test: full suite, `npm --prefix web run build`

- [ ] Pilihan jenis di area unggah (kotak centang per kelompok, kosong berarti otomatis).
- [ ] Induk menampilkan daftar dokumen anak. Anak menampilkan asal berkas dan halaman.
