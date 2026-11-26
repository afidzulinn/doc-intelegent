# Arsitektur

Dokumen ini untuk engineer yang akan membaca atau mengubah kode. Untuk menjalankan dan mencoba sistem, mulai dari [README](../README.md).

Ringkasnya: berkas yang diunggah dibaca per halaman, teksnya diambil langsung atau lewat OCR, lalu disimpan di PostgreSQL bersama aturan akses. Pertanyaan dijawab hanya dari potongan teks yang boleh dilihat akun penanya, dan jawaban tanpa bukti ditolak.

## Empat bagian sistem

| Bidang | Komponen | Perangkat |
| --- | --- | --- |
| 1. Ingest & ekstraksi | PyMuPDF untuk PDF digital, PP-OCRv5 untuk scan dan foto KTP, parser grid KK, ekstraktor field sertifikat | CPU |
| 2. Penyimpanan & akses | PostgreSQL 16 + pgvector, `FORCE ROW LEVEL SECURITY`, role `NOBYPASSRLS`, blob terenkripsi Fernet | CPU / disk |
| 3. Tanya jawab | Lookup SQL untuk data terstruktur; hybrid retrieval (tsvector + cosine pgvector) dan Qwen3 lokal untuk dokumen naratif | E5 di CPU, Qwen3 di GPU |
| 4. Evaluasi & retraining | Feedback → ekspor dataset → Ragas lokal → fine-tuning E5 → re-index vektor | Ragas judge di GPU, fine-tuning E5 di CPU |

VRAM RTX 3050 4 GB dicadangkan untuk satu slot `llama-server` (`--parallel 1`). OCR, embedding, dan fine-tuning E5 sengaja dijalankan di CPU agar tidak berebut VRAM dengan LLM.

## Peta kode

| Alur | Titik masuk dan tanggung jawab |
| --- | --- |
| HTTP | [app/api.py](../app/api.py) merakit aplikasi dan mendaftarkan [router](../app/routes). Router menangani autentikasi, dokumen, review, dan query. |
| Swagger | [app/api_reference.py](../app/api_reference.py) mendefinisikan metadata OpenAPI dan contoh respons. [Router Swagger](../app/routes/swagger.py) memeriksa izin, dan [swagger_portal](../swagger_portal) memuat viewer serta editor lokal. |
| Ingest | [app/ingest.py](../app/ingest.py) menyimpan upload dan membuat job. [app/ingest_worker.py](../app/ingest_worker.py) mengambil job serta melanjutkan dari checkpoint. [app/ingest_pipeline.py](../app/ingest_pipeline.py) mengekstrak field, menyiapkan embedding dengan [chunking per bagian](../app/chunking.py), dan memublikasikan versi dalam satu transaksi. |
| Query | [app/rag.py](../app/rag.py) merangkai lookup dan QA naratif. [app/retrieval.py](../app/retrieval.py) berisi query RLS, pencarian keyword dan vektor, serta penggabungan peringkat. [app/evidence.py](../app/evidence.py) memilih konteks dan memeriksa dukungan bukti. |
| Model lokal | [app/embeddings.py](../app/embeddings.py) memuat E5 untuk ingest dan pencarian. [app/inference.py](../app/inference.py) menyusun prompt dan memeriksa format jawaban. [app/langchain_llm.py](../app/langchain_llm.py) memanggil llama.cpp melalui LangChain `ChatOpenAI` yang dikunci ke loopback. |
| Evaluasi & retraining | [app/training_export.py](../app/training_export.py) menyimpan feedback jawaban dan mengekspor dataset kurasi. [app/evaluation.py](../app/evaluation.py) menjalankan Ragas lokal. [scripts/finetune_embeddings.py](../scripts/finetune_embeddings.py) dan [scripts/reindex_embeddings.py](../scripts/reindex_embeddings.py) melatih ulang E5 dan memperbarui vektor. |
| Benchmark kapasitas | [app/eximbank_cases.py](../app/eximbank_cases.py) membangun korpus sintetis Eximbank untuk suite `scale` di [scripts/benchmark.py](../scripts/benchmark.py). |

## Alur ingest dan tanya jawab

```mermaid
flowchart TD
    subgraph Ingest["Ingest dan review"]
        Upload["Upload batch PDF dan foto"] --> Queue["Simpan privat terenkripsi dan antrekan job"]
        Queue --> Page{"Teks digital layak?"}
        Page -->|Ya| Digital["Ambil teks dan koordinat"]
        Page -->|Scan, foto, atau teks buruk| OCR["Preprocessing dan PP-OCRv5"]
        Digital --> Checkpoint["Checkpoint teks dan posisi per halaman"]
        OCR --> Checkpoint
        Checkpoint --> Extract["Klasifikasi dan ekstraksi field"]
        Extract --> Review{"Field perlu verifikasi?"}
        Review -->|Ya| Pending["Simpan dengan status needs_review"]
        Pending --> DB
        Pending --> Manual["Review dengan bukti sumber dan crop jika tersedia"]
        Review -->|Tidak| DB[(PostgreSQL dengan RLS)]
        Manual --> DB
        Extract -->|Bagian naratif yang layak diindeks| Split["LangChain Text Splitters per halaman dan bagian"]
        Split --> Embed["Embedding E5 lokal"]
        Embed --> DB
    end

    subgraph Query["Tanya jawab"]
        Question["Pertanyaan pengguna"] --> Permission{"Izin query tersedia?"}
        Permission -->|Tidak| Denied["403 Akses ditolak"]
        Permission -->|Ya| Intent{"Jenis pertanyaan"}
        Intent -->|Field terstruktur| Lookup["Lookup field terverifikasi melalui RLS"]
        Intent -->|Naratif| Retrieval["Retrieval indeks yang sudah tersedia melalui RLS"]
        Retrieval --> Relevant{"Konteks relevan?"}
        Relevant -->|Tidak| Insufficient["bukti_tidak_cukup"]
        Relevant -->|Ya| Generate["LangChain ChatOpenAI ke llama.cpp loopback"]
        Generate --> Evidence{"Jawaban didukung bukti yang dikutip?"}
        Evidence -->|Tidak| Insufficient
        Evidence -->|Ya| Recheck["Periksa ulang izin"]
        Lookup --> Recheck
        Insufficient --> Recheck
        Recheck -->|Izin berubah| Denied
        Recheck -->|Izin berlaku| Response["Jawaban dan bukti sumber, pilihan dokumen, atau status bukti"]
    end

    DB -.-> Lookup
    DB -.-> Retrieval
```

Worker membuat indeks saat ingest. Retrieval membaca chunk dari dokumen berstatus `ready` sesuai izin akun. Lookup otomatis mencakup NIK dan metadata sertifikat berupa nomor, jenis, penerbit, serta tanggal terbit. Nama anggota KK tersedia dalam detail dokumen sesuai izin.

LangChain memecah narasi di dalam satu halaman dan bagian dengan batas maksimum 384 token E5 untuk badan chunk dan target overlap hingga 48 token. Tiap chunk mempertahankan nomor halaman, judul bagian asli, dan bounding box bagian jika tersedia. Versi yang sudah terindeks tetap bisa dibaca. Unggah versi baru melalui endpoint versi dokumen untuk menerapkan chunking baru pada dokumen lama. [LangChain Recursive Text Splitter](https://docs.langchain.com/oss/python/integrations/splitters/recursive_text_splitter)

Generasi berjalan di dalam proses Python melalui LangChain `ChatOpenAI` yang diarahkan ke `llama-server` OpenAI-compatible. Klien HTTP memakai `trust_env=False` sehingga proxy sistem diabaikan, dan URL selain `127.0.0.1`, `::1`, atau `localhost` ditolak sebelum socket dibuka saat `OFFLINE_MODE=true`. FastAPI tetap memvalidasi jawaban dan kutipan. Jalur backup eksplisit tersedia melalui `LLM_TRANSPORT=httpx`; nilai lama `ai_sdk` dipetakan ke `langchain`. Tracing Langfuse opsional (`LANGFUSE_ENABLED=true`) hanya menerima host loopback dan menyamarkan NIK sebelum span dicatat.

## Dokumen yang tidak dikenali

Pengguna boleh mengunggah dokumen apa saja. Berkas yang tidak cocok dengan KTP, KK, sertifikat, atau dokumen kebijakan tetap diindeks sebagai `dokumen_umum` selama memuat minimal 8 kata yang terbaca (`GENERIC_DOCUMENT_MIN_WORDS` di [app/ingest_pipeline.py](../app/ingest_pipeline.py)). Sensitivitasnya `confidential` kecuali ada penanda publik, dan naik ke `sensitive_pii` bila memuat NIK, NPWP, atau nomor rekening. Berkas yang hampir kosong atau tidak terbaca tetap `unrecognized`, berstatus `needs_review`, dan tidak diindeks.

## Jawaban yang mengalir per token

`LlamaCppServerClient.iter_grounded` di [app/inference.py](../app/inference.py) membaca stream dari `llama-server` dan meneruskan isi field `answer` saat model menulisnya. Rute `/api/v1/query/stream` mengirimnya sebagai event `delta`. Teks itu bersifat sementara: setelah model selesai, kutipan dan dukungan bukti diperiksa. Bila gagal, server mengirim event `reset` dan hasil akhirnya `bukti_tidak_cukup`.

Izin dibaca ulang sebelum token pertama, kira-kira tiap detik selama model menulis, dan sebelum hasil akhir.

Blok bukti di prompt diberi label pendek `B1..Bn`. Kutipan model dipetakan kembali ke ID asli oleh `resolve_evidence_ids`. Label pendek dipakai karena model kecil sering salah menyalin UUID 36 karakter, sehingga jawaban yang benar ikut ditolak.

Hasil akhir memuat jumlah token dan kecepatan (`tokens_per_second`) yang dilaporkan `llama-server`. Bila server tidak melaporkannya, `token_count_source` bernilai `estimate` dan jumlah token adalah perkiraan dari panjang teks.

## Versi dokumen dan volume besar

Ketika volume dokumen bertumbuh ribuan berkas per hari dan kebijakan terus diperbarui:
- **Pembaruan versi atomik (`is_active`)**: Mengunggah revisi baru melalui `POST /api/v1/documents/{id}/versions` memproses ekstraksi dan embedding di latar belakang tanpa mengganggu pembacaan versi lama. Saat transaksi publikasi selesai, chunk versi lama ditandai `is_active = false` dan versi baru menjadi aktif seketika tanpa *reindex* ulang seluruh korpus.
- **Pemisahan jalur beban**: Antrean ingest dan PP-OCRv5 berjalan terpisah pada worker CPU, pencarian hybrid memakai indeks PostgreSQL (`pgvector` + `tsvector`) yang difilter langsung oleh `FORCE ROW LEVEL SECURITY` per tenant dan tingkat sensitivitas, sedangkan GPU didedikasikan untuk inferensi LLM (`llama.cpp` pada dev 4 GB, atau `vLLM` *continuous batching* pada L40/H100).

## Siklus evaluasi dan retraining

1. **Feedback**: `POST /api/v1/feedback` (izin `search:query`) menyimpan verdict `approved`/`corrected`/`rejected` beserta chunk bukti yang benar dan pengecoh. Snapshot teks chunk disimpan agar tetap valid saat dokumen naik versi. Sensitivitas feedback mengikuti dokumen sumber tertinggi dan dilindungi RLS; menghapus dokumen sumber otomatis menghapus feedback terkait (hak penghapusan UU PDP).
2. **Ekspor dataset**: `POST /api/v1/datasets/export` (izin `dataset:export`, tercatat di audit) mengembalikan `ragas_eval`, `embedding_triplets`, `sft_qwen` (format ChatML untuk LoRA Qwen3), atau `ocr_crops` langsung di respons tanpa menulis file ke disk server. NIK disamarkan secara default; crop PII dikecualikan dari `ocr_crops` agar label tersamar tidak dipasangkan dengan piksel asli. `redact_pii=false` memerlukan `pii:read_sensitive` dan `pii:read_unmasked`.
3. **Evaluasi Ragas**: `POST /api/v1/eval/ragas` (izin `eval:run`, maksimal 10 sampel) atau CLI `scripts.benchmark ragas` untuk batch besar. Juri Ragas memakai Qwen3 di loopback dan E5 di CPU; `judge_mode` mencatat jujur apakah skor berasal dari `ragas_local_llm` atau `deterministic_offline`. `citation_accuracy` dan `abstention_accuracy` selalu dihitung deterministik.
4. **Fine-tuning dan re-index E5**:

```powershell
& $python -m scripts.finetune_embeddings triplets.json --output models/multilingual-e5-small-finetuned
& $python -m scripts.reindex_embeddings --model models/multilingual-e5-small-finetuned
# lalu set EMBEDDING_MODEL_PATH ke folder yang sama dan restart API + worker
```

`reindex_embeddings` menghitung ulang seluruh vektor dalam satu transaksi yang mengunci penulisan chunk, sehingga indeks tidak pernah mencampur dua ruang vektor. Checkpoint yang rusak gagal sebelum lock diambil dan vektor lama tetap utuh.

## Rujukan penelitian dan penerapannya

| Referensi | Adaptasi dan implementasi | Eksperimen, metrik, dan status |
| --- | --- | --- |
| Rawat dan Kumar, SSRN 7355983, abstrak | Ingest per halaman dengan checkpoint, ID halaman, embedding dan inferensi lokal. PyMuPDF, PostgreSQL, E5 small dan Qwen3 menggantikan komponen yang dicontohkan pada abstrak. [SSRN](https://doi.org/10.2139/ssrn.7355983) | Diterapkan di [ingest](../app/ingest.py) dan [RAG](../app/rag.py). Uji **RAG** mengunggah PDF tanpa lapisan teks, menjalankan PP-OCRv5, mengindeksnya, dan menguji jawaban beserta halaman. Python menolak koneksi keluar selama pengujian. |
| PaddleOCR 3.0, arXiv 2507.05595 v1 dan dokumentasi v3.6.0 | Detektor mobile, pengenal Latin yang mendukung Indonesia, dan klasifikasi orientasi baris. OpenCV melakukan deskew dan koreksi pencahayaan. OCR ulang pada crop NIK atau nomor sertifikat memakai skor kandidat yang benar-benar dipilih. Jalankan di CPU agar VRAM tersedia untuk Qwen. [Laporan](https://arxiv.org/abs/2507.05595) · [Bahasa](https://www.paddleocr.ai/v3.6.0/en/version3.x/algorithm/PP-OCRv5/PP-OCRv5_multi_languages.html) | Diterapkan di [OCR](../app/ocr.py) dan [ekstraktor](../app/extractors.py). Uji **OCR** mengukur exact match, akurasi field yang diterima otomatis, dan porsi dokumen menuju review per kondisi. |
| Docling, arXiv 2408.09869 v5 | Pelihara relasi sel nama–NIK dalam satu baris. Parser grid lokal memakai kolom dan anchor NIK. Pembanding Docling memakai TableFormer di CPU, artefak pra-unduh, dan `enable_remote_services=False`. [Laporan](https://arxiv.org/abs/2408.09869v5) · [Opsi pipeline](https://docling-project.github.io/docling/reference/pipeline_options/) | Grid diterapkan di [ekstraktor](../app/extractors.py). Uji **KK** menghitung asosiasi salah, nama terpotong, baris hilang, dan p95 pada KK satu halaman serta KK dengan tabel berlanjut. |
| Lewis dkk., arXiv 2005.11401 v4 | Retrieval lalu generasi untuk pertanyaan naratif. Nomor sertifikat dan NIK memakai lookup PostgreSQL. Jawaban naratif mengikat kutipan ke ID bukti yang masuk ke konteks dan memeriksa angka pada bukti. [Paper](https://arxiv.org/abs/2005.11401v4) | Diterapkan di [RAG](../app/rag.py). Uji **RAG** mengukur retrieval secara terpisah dari akurasi jawaban, kutipan, dan abstensi. |
| Multilingual E5, arXiv 2402.05672 v1, model card, dan pgvector | Prefix E5 `query:` dan `passage:`, 384 dimensi, normalisasi di CPU. FTS `simple` untuk istilah Indonesia dan cosine exact dengan RLS. Hybrid menggabungkan peringkat kedua jalur. [Laporan](https://arxiv.org/abs/2402.05672) · [Model card](https://huggingface.co/intfloat/multilingual-e5-small) · [pgvector](https://github.com/pgvector/pgvector) | Keyword, dense, dan hybrid diuji sebagai pembanding di [RAG](../app/rag.py). HNSW ditunda hingga exact melampaui usulan p95 pada ukuran korpus yang relevan. Jika dievaluasi, ukur kembali Recall@k dan p95 dengan RLS dan pertanyaan yang sama. |
| MobileRAG arXiv 2507.01079 v1, Qwen3 arXiv 2505.09388 v1, llama.cpp | Uji konteks penuh, tiga blok tersaring, dan dua blok dengan maksimal dua kalimat per blok. Metadata dokumen, halaman, dan ID bukti tetap ikut. Qwen3 1.7B dan 4B Q4_K_M diuji dengan slot tunggal dan jendela yang sama. [MobileRAG](https://arxiv.org/abs/2507.01079) · [Qwen3](https://arxiv.org/abs/2505.09388) · [llama-server](https://github.com/ggml-org/llama.cpp/tree/master/tools/server) | Pengurangan konteks diterapkan sebagai opsi [RAG](../app/rag.py). Uji **GPU** mengukur kualitas, startup, p95 hangat dan bersama OCR, peak RSS, peak VRAM, dan jumlah lapisan yang di-offload. |
| ColPali dan ViDoRe, arXiv 2407.01449 v6 | Buat subset Indonesia yang bergantung pada kotak dua kolom dan tabel di halaman berikutnya. [Paper](https://arxiv.org/abs/2407.01449v6) | Subset [sintetis](../app/synthetic.py) diterapkan. Perbandingan visual retrieval ditunda karena retrieval teks menemukan kedua halaman bukti pada fixture ini. Ukur waktu indeks, p95 pencarian, dan vRAM jika loss halaman bukti muncul pada korpus layout yang lebih besar. |
| SecureRAG IEEE 11708816, abstrak, The Good and The Bad ACL 2024, PostgreSQL RLS 18 dan 16 | Tenant dan izin menentukan himpunan yang dapat dicari. NIK ditampilkan tersamar per izin. File asli KTP/KK dan crop sensitif memerlukan izin membuka NIK lengkap. Pencabutan izin tersimpan di PostgreSQL dan diperiksa kembali sebelum jawaban dikirim. [IEEE](https://ieeexplore.ieee.org/abstract/document/11708816) · [ACL](https://aclanthology.org/2024.findings-acl.267/) · [RLS 18](https://www.postgresql.org/docs/18/ddl-rowsecurity.html) · [RLS 16](https://www.postgresql.org/docs/16/ddl-rowsecurity.html) | Diterapkan di [migrasi](../migrations/versions) dan [API](../app/api.py). Uji **Akses** gagal jika lookup, retrieval, jawaban, kutipan, preview, atau unduhan mengembalikan data yang tidak diizinkan. |
| EnronQA, arXiv 2505.00263 v1 | Pertanyaan berlabel akun, tenant, jawaban yang diharapkan, dokumen dan halaman bukti atau abstensi. Ruang kerja menyimpan dokumen berjudul sama dengan marker dan jawaban berbeda. [Paper](https://arxiv.org/abs/2505.00263) | Diterapkan di [benchmark](../scripts/benchmark.py) dan [uji akses](../tests/test_rag_search_and_rbac_api.py) dengan fixture Indonesia sintetis. |
| UU No. 27 Tahun 2022 tentang Pelindungan Data Pribadi | Tujuan pemrosesan, pembatasan field, kontrol akses, dan retensi dicatat di bawah. [JDIH BPK](https://peraturan.bpk.go.id/Details/229798/uu-no-27-tahun-2022) | Diterapkan sebagai acuan tata kelola. Enkripsi, masking, audit, dan penghapusan aktif diuji. Jadwal retensi dan dasar pemrosesan menunggu keputusan pengendali data. |
