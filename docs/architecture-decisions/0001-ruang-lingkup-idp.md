# ADR 0001: Ruang lingkup hanya Intelligent Document Processing

Status: diterima, 27 November 2026.

## Konteks

Repo dimulai sebagai demo "RAG lokal": dokumen dipecah, di-embed dengan multilingual-e5-small, disimpan di pgvector, lalu ditanya lewat Qwen3 di llama.cpp. Klien menegaskan bahwa proyek ini hanya mengambil data dari dokumen fisik hasil pindai. Prompt induk melarang chatbot, RAG, pipeline embedding, basis data vektor, dan pencarian semantik.

## Keputusan

Semua kode, tabel, dependensi, halaman web, tes, skrip, dan dokumen yang hanya melayani tanya jawab dihapus:

- modul `app/rag.py`, `retrieval.py`, `embeddings.py`, `chunking.py`, `evidence.py`, `inference.py`, `langchain_llm.py`, `llama_manager.py`, `model_switch.py`, `query_stream.py`, `evaluation.py`, `training_export.py`, `sizing.py`;
- rute `search`, `eval_and_training`, `benchmarks`;
- tabel `document_chunks`, `rag_feedback`, `rag_feedback_documents`, `eval_runs`, dan ekstensi `vector` (migrasi `0009`, maju, bukan mengubah migrasi lama);
- dependensi `pgvector`, `sentence-transformers`, `langchain-*`, `ragas`;
- halaman Tanya Jawab, Evaluasi, Sizing;
- model `multilingual-e5-small` dan GGUF penjawab tidak lagi dibutuhkan (berkas model tidak dihapus dari disk, hanya tidak dipakai).

LLM dan VLM lokal tetap boleh, hanya untuk klasifikasi, pemahaman visual, ekstraksi, normalisasi, dan bantuan validasi. `llama-server` tetap dipakai sebagai server inferensi untuk PaddleOCR-VL dan, nanti, Qwen3-VL atau Qwen3-4B-Instruct.

Pencarian biasa (filter SQL, metadata, full-text PostgreSQL) boleh ditambahkan bila berguna.

## Akibat

- Ingest lebih cepat dan lebih ringan: tidak ada langkah embedding, dan worker tidak lagi memuat model E5 saat dibuat.
- Dokumen umum tidak lagi menghasilkan potongan teks untuk dicari; sebagai gantinya mendapat ekstraksi generik (pasangan label-nilai, tabel).
- Berkas yang dihapus dicadangkan ke `storage/backup-sebelum-rombak-2026-11-27/` (tidak masuk git) karena banyak perubahan belum di-commit.
