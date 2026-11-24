# Document Intelligence Lokal

Pipeline memproses KTP, KK, sertifikat, dan dokumen internal berbahasa Indonesia. Worker membaca PDF per halaman, memakai PP-OCRv5 untuk scan, dan menyimpan sumber serta hasil OCR secara terenkripsi. PostgreSQL melayani pencarian field terstruktur dan retrieval yang dibatasi oleh Row-Level Security (RLS). Embedding E5 berjalan pada CPU dan generasi naratif melalui llama.cpp pada loopback.

## Peta kode

| Alur | Titik masuk dan tanggung jawab |
| --- | --- |
| HTTP | [app/api.py](app/api.py) merakit aplikasi dan mendaftarkan [router](app/routes). Router menangani autentikasi, dokumen, review, dan query. |
| Ingest | [app/ingest.py](app/ingest.py) menyimpan upload dan membuat job. [app/ingest_worker.py](app/ingest_worker.py) mengambil job serta melanjutkan dari checkpoint. [app/ingest_pipeline.py](app/ingest_pipeline.py) mengekstrak field, menyiapkan embedding, dan memublikasikan versi dalam satu transaksi. |
| Query | [app/rag.py](app/rag.py) merangkai lookup dan QA naratif. [app/retrieval.py](app/retrieval.py) berisi query RLS, pencarian keyword dan vektor, serta penggabungan peringkat. [app/evidence.py](app/evidence.py) memilih konteks dan memeriksa dukungan bukti. |
| Model lokal | [app/embeddings.py](app/embeddings.py) memuat E5 untuk ingest dan pencarian. [app/inference.py](app/inference.py) menangani prompt, transport llama.cpp, dan parsing respons. |

## Matriks A.5 dan R.1

| Referensi | Adaptasi dan implementasi | Eksperimen, metrik, dan status |
| --- | --- | --- |
| Rawat dan Kumar, SSRN 7355983, abstrak | Ingest per halaman dengan checkpoint, ID halaman, embedding dan inferensi lokal. PyMuPDF, PostgreSQL, E5 small dan Qwen3 menggantikan komponen yang dicontohkan pada abstrak. [SSRN](https://doi.org/10.2139/ssrn.7355983) | Diterapkan di [ingest](app/ingest.py) dan [RAG](app/rag.py). Uji **RAG** mengunggah PDF tanpa lapisan teks, menjalankan PP-OCRv5, mengindeksnya, dan menguji jawaban beserta halaman. Python menolak koneksi keluar selama pengujian. |
| PaddleOCR 3.0, arXiv 2507.05595 v1 dan dokumentasi v3.6.0 | Detektor mobile, pengenal Latin yang mendukung Indonesia, dan klasifikasi orientasi baris. OpenCV melakukan deskew dan koreksi pencahayaan. OCR ulang pada crop NIK atau nomor sertifikat memakai skor kandidat yang benar-benar dipilih. Jalankan di CPU agar VRAM tersedia untuk Qwen. [Laporan](https://arxiv.org/abs/2507.05595) · [Bahasa](https://www.paddleocr.ai/v3.6.0/en/version3.x/algorithm/PP-OCRv5/PP-OCRv5_multi_languages.html) | Diterapkan di [OCR](app/ocr.py) dan [ekstraktor](app/extractors.py). Uji **OCR** mengukur exact match, akurasi field yang diterima otomatis, dan porsi dokumen menuju review per kondisi. |
| Docling, arXiv 2408.09869 v5 | Pelihara relasi sel nama–NIK dalam satu baris. Parser grid lokal memakai kolom dan anchor NIK. Pembanding Docling memakai TableFormer di CPU, artefak pra-unduh, dan `enable_remote_services=False`. [Laporan](https://arxiv.org/abs/2408.09869v5) · [Opsi pipeline](https://docling-project.github.io/docling/reference/pipeline_options/) | Grid diterapkan di [ekstraktor](app/extractors.py). Uji **KK** menghitung asosiasi salah, nama terpotong, baris hilang, dan p95 pada KK satu halaman serta KK dengan tabel berlanjut. |
| Lewis dkk., arXiv 2005.11401 v4 | Retrieval lalu generasi untuk pertanyaan naratif. Nomor sertifikat dan NIK memakai lookup PostgreSQL. Jawaban naratif mengikat kutipan ke ID bukti yang masuk ke konteks dan memeriksa angka pada bukti. [Paper](https://arxiv.org/abs/2005.11401v4) | Diterapkan di [RAG](app/rag.py). Uji **RAG** mengukur retrieval secara terpisah dari akurasi jawaban, kutipan, dan abstensi. |
| Multilingual E5, arXiv 2402.05672 v1, model card, dan pgvector | Prefix E5 `query:` dan `passage:`, 384 dimensi, normalisasi di CPU. FTS `simple` untuk istilah Indonesia dan cosine exact dengan RLS. Hybrid menggabungkan peringkat kedua jalur. [Laporan](https://arxiv.org/abs/2402.05672) · [Model card](https://huggingface.co/intfloat/multilingual-e5-small) · [pgvector](https://github.com/pgvector/pgvector) | Keyword, dense, dan hybrid diuji sebagai pembanding di [RAG](app/rag.py). HNSW ditunda hingga exact melampaui usulan p95 pada ukuran korpus yang relevan. Jika dievaluasi, ukur kembali Recall@k dan p95 dengan RLS dan pertanyaan yang sama. |
| MobileRAG arXiv 2507.01079 v1, Qwen3 arXiv 2505.09388 v1, llama.cpp | Uji konteks penuh, tiga blok tersaring, dan dua blok dengan maksimal dua kalimat per blok. Metadata dokumen, halaman, dan ID bukti tetap ikut. Qwen3 1.7B dan 4B Q4_K_M diuji dengan slot tunggal dan jendela yang sama. [MobileRAG](https://arxiv.org/abs/2507.01079) · [Qwen3](https://arxiv.org/abs/2505.09388) · [llama-server](https://github.com/ggml-org/llama.cpp/tree/master/tools/server) | Pengurangan konteks diterapkan sebagai opsi [RAG](app/rag.py). Uji **GPU** mengukur kualitas, startup, p95 hangat dan bersama OCR, peak RSS, peak VRAM, dan jumlah lapisan yang di-offload. |
| ColPali dan ViDoRe, arXiv 2407.01449 v6 | Buat subset Indonesia yang bergantung pada kotak dua kolom dan tabel di halaman berikutnya. [Paper](https://arxiv.org/abs/2407.01449v6) | Subset [sintetis](app/synthetic.py) diterapkan. Perbandingan visual retrieval ditunda karena retrieval teks menemukan kedua halaman bukti pada fixture ini. Ukur waktu indeks, p95 pencarian, dan vRAM jika loss halaman bukti muncul pada korpus layout yang lebih besar. |
| SecureRAG IEEE 11708816, abstrak, The Good and The Bad ACL 2024, PostgreSQL RLS 18 dan 16 | Tenant dan izin menentukan himpunan yang dapat dicari. NIK ditampilkan tersamar per izin. File asli KTP/KK dan crop sensitif memerlukan izin membuka NIK lengkap. Pencabutan izin tersimpan di PostgreSQL dan diperiksa kembali sebelum jawaban dikirim. [IEEE](https://ieeexplore.ieee.org/abstract/document/11708816) · [ACL](https://aclanthology.org/2024.findings-acl.267/) · [RLS 18](https://www.postgresql.org/docs/18/ddl-rowsecurity.html) · [RLS 16](https://www.postgresql.org/docs/16/ddl-rowsecurity.html) | Diterapkan di [migrasi](migrations/versions) dan [API](app/api.py). Uji **Akses** gagal jika lookup, retrieval, jawaban, kutipan, preview, atau unduhan mengembalikan data yang tidak diizinkan. |
| EnronQA, arXiv 2505.00263 v1 | Pertanyaan berlabel akun, tenant, jawaban yang diharapkan, dokumen dan halaman bukti atau abstensi. Ruang kerja menyimpan dokumen berjudul sama dengan marker dan jawaban berbeda. [Paper](https://arxiv.org/abs/2505.00263) | Diterapkan di [benchmark](scripts/benchmark.py) dan [uji akses](tests/test_rag_search_and_rbac_api.py) dengan fixture Indonesia sintetis. |
| UU No. 27 Tahun 2022 tentang Pelindungan Data Pribadi | Tujuan pemrosesan, pembatasan field, kontrol akses, dan retensi dicatat di bawah. [JDIH BPK](https://peraturan.bpk.go.id/Details/229798/uu-no-27-tahun-2022) | Diterapkan sebagai acuan tata kelola. Enkripsi, masking, audit, dan penghapusan aktif diuji. Jadwal retensi dan dasar pemrosesan menunggu keputusan pengendali data. |

## Menjalankan ulang

Siapkan dependensi dan artefak saat jaringan tersedia. Gunakan virtualenv Python 3.10 atau lebih baru. Perintah setup dasar pada Windows PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e '.[dev]'
.\.venv\Scripts\python.exe -m scripts.prepare_models
```

Untuk mereplikasi versi lokal yang memakai PyTorch 2.5.1, gunakan NumPy 1.26.4 dan OpenCV 4.10.0.84. `USE_TF=0` memilih backend PyTorch pada host yang juga memiliki TensorFlow. Perintah di bawah memakai bobot dan dependensi yang sudah tersedia. Untuk verifikasi egress tingkat OS, jalankan pada host uji dengan akses jaringan keluar diblokir dan loopback diizinkan. PostgreSQL benchmark start dan stop dengan `pgserver` di direktori sementara yang terpisah dari database aplikasi.

```powershell
$env:OFFLINE_MODE = 'true'
$env:USE_TF = '0'
$env:OMP_NUM_THREADS = '4'
$python = '.\.venv\Scripts\python.exe'
& $python -m scripts.benchmark ocr --split calibration --output benchmarks/results/ocr-calibration.json
& $python -m scripts.benchmark ocr --output benchmarks/results/ocr.json
& $python -m scripts.benchmark kk --output benchmarks/results/kk.json
& $python -m scripts.benchmark rag --split calibration --output benchmarks/results/rag-calibration.json
& $python -m scripts.benchmark rag --output benchmarks/results/rag.json
& $python -m scripts.benchmark gpu --repeats 1 --output benchmarks/results/gpu.json
& $python -m pytest -o addopts= -p no:dash
```

Pembanding Docling memakai ekstra `complex-tables` pada virtualenv terpisah atau pada instalasi yang kompatibel. Jalankan persiapan Docling saat jaringan tersedia, lalu jalankan pembanding secara lokal.

```powershell
& $python -m pip install -e '.[complex-tables]'
& $python -m scripts.prepare_models --only docling
& $python -m scripts.benchmark kk --docling --output benchmarks/results/kk-docling.json
```

Suite GPU menjalankan server dari `bin/llama-cpp/llama-server.exe` pada 127.0.0.1:8181 dan menjalankan kedua GGUF secara bergantian. Nilai awal adalah 3.072 token konteks, maksimal 256 token jawaban, satu slot, mode reasoning mati, dan cache prompt mati. `--gpu-layers 99` meminta seluruh lapisan pada GPU. Gunakan `--gpu-layers 20` dan nama output terpisah untuk mengulang dengan offload parsial. Cold start mengukur peluncuran proses hingga health siap dan mencatat permintaan pertama terpisah. Peak RSS mencakup proses benchmark dan server LLM. Peak VRAM adalah penggunaan GPU total hasil sampling `nvidia-smi`, termasuk proses lain yang memakai GPU.

Seed 11–12 menjadi data kalibrasi dan 21–23 menjadi data uji. KK dan OCR memakai semua seed pada split. Korpus retrieval memakai seed pertama pada split dan satu set pertanyaan yang sama untuk setiap varian. Hasil OCR menghitung satu field target per dokumen. Review pada tabel berarti field target tertahan atau kosong. Akurasi field otomatis adalah jumlah exact match dibagi jumlah penerimaan otomatis. Recall@k memeriksa apakah dokumen dan halaman berlabel muncul dalam k chunk teratas. Akurasi jawaban memakai nilai target dalam jawaban dan akurasi kutipan mengharuskan himpunan dokumen–halaman yang tepat. Hasil fixture sintetis dan sampel p95 kecil dipakai untuk keputusan awal MVP.

## Hasil baseline

Model dan runtime yang dipakai mencakup Python 3.10.6, PostgreSQL 16.2, pgvector extension 0.6.2, pgvector Python 0.5.1, PyMuPDF 1.28.2, PaddleOCR 3.7.0, PaddlePaddle 3.3.1, PaddleX 3.7.2, OpenCV 4.10.0.84, NumPy 1.26.4, Sentence Transformers 3.0.1, Transformers 4.44.0, dan PyTorch 2.5.1. E5 menggunakan revisi `614241f622f53c4eeff9890bdc4f31cfecc418b3` dan bobot `model.safetensors`. Kedua revisi GGUF ditetapkan dalam skrip persiapan. [Skrip persiapan](scripts/prepare_models.py)

| Eksperimen | Hasil uji pada fixture |
| --- | --- |
| OCR halaman penuh | 9/12 exact, 9/9 field otomatis akurat, dan 3/12 menuju review. Ketiga kegagalan berasal dari foto miring dengan silau. |
| OCR dengan preprocessing | 12/12 exact dan 12/12 otomatis akurat. Pada foto miring dengan silau naik dari 0/3 ke 3/3 exact. |
| OCR dengan preprocessing dan crop ambigu | 12/12 exact dan 12/12 otomatis akurat. Varian crop belum menambah hasil exact pada fixture ini. |
| KK posisi | 3/15 nama tidak lengkap pada satu halaman dan 3/15 pada tabel yang berlanjut. Seluruh 30 baris ditemukan dan tidak ada NIK yang berpindah baris. |
| KK grid | 30/30 baris ditemukan dengan nama utuh dan pasangan NIK yang sesuai. |
| KK Docling lokal | 30/30 baris ditemukan dengan pasangan yang tepat. p95 sebesar 13,45 detik untuk satu halaman dan 11,45 detik untuk tabel berlanjut. Pada run yang sama, parser grid mencapai 6,10 ms dan 11,69 ms. |
| RAG keyword / dense / hybrid | Ketiganya mencapai Recall@1, @3, dan @5 sebesar 5/5, termasuk dua pertanyaan layout. Keyword memiliki p95 terendah pada korpus ini. |
| RAG ekstraktif deterministik | Konteks penuh dan `scr_medium` mendapat 5/5 untuk jawaban, 5/5 untuk kutipan dan 2/2 abstensi. `scr_minimal` mendapat 4/5 untuk jawaban dan kutipan, serta 2/2 abstensi. |
| Smoke test scan | PP-OCRv5 membaca PDF raster, worker menyelesaikan indeks, dan query mendapat jawaban serta kutipan dari halaman 1. Uji memakai egress guard Python, PostgreSQL loopback, dan bobot lokal. |
| Akses | Fixture canary lulus untuk tiga mode retrieval, lookup, kutipan, preview, masking, dan unduhan. Uji ulang lulus setelah pencabutan izin atau akun, termasuk ketika jawaban sedang dibuat, versi pengganti masih dalam antrean, dan API dibuat ulang. |

Suite regresi lulus **19/19**. Worker menyiapkan model saat pertama kali mendeteksi halaman raster. Batas 45 detik diterapkan pada pemrosesan halaman setelah tahap pemuatan model.

Docling 2.60.1 memakai Transformers 4.57.1, Layout Heron revisi `8f39ad3`, dan TableFormer Accurate v2.3.0 yang telah tersedia lokal. Lihat rincian per kondisi, seed, dan varian. [OCR](benchmarks/results/ocr.json) · [Kalibrasi OCR](benchmarks/results/ocr-calibration.json) · [KK](benchmarks/results/kk.json) · [Docling](benchmarks/results/kk-docling.json) · [Retrieval dan smoke](benchmarks/results/rag.json) · [Kalibrasi retrieval](benchmarks/results/rag-calibration.json)

Pada RTX 3050 Laptop 4.096 MiB dengan driver 621.24 dan llama.cpp build 12676 (`d35dc4d9e`), Qwen3 4B memakai peak VRAM 3.215 MiB. Qwen3 1.7B memakai 1.788 MiB. Uji startup terpisah mengonfirmasi 37/37 dan 29/29 lapisan pada GPU. Kedua model dapat berjalan tanpa memindahkan lapisan ke CPU pada konfigurasi ini. Puncak RSS terukur dari proses benchmark dan server sekitar 3.224 MiB untuk 4B dan 3.001 MiB untuk 1.7B. Startup membutuhkan 11,55 detik untuk 4B dan 2,79 detik untuk 1.7B. [Hasil GPU](benchmarks/results/gpu.json)

| Model dan konteks | Jawaban / kutipan / abstensi | p95 hangat | p95 bersama batch OCR |
| --- | --- | ---: | ---: |
| Qwen3 1.7B penuh | 0/6 · 2/6 · 2/2 | 1.030 ms | 18.086 ms |
| Qwen3 1.7B `scr_medium` | 1/6 · 3/6 · 2/2 | 901 ms | 7.502 ms |
| Qwen3 1.7B `scr_minimal` | 1/6 · 3/6 · 2/2 | 1.182 ms | 18.507 ms |
| Qwen3 4B penuh | 5/6 · 6/6 · 2/2 | 1.991 ms | 9.985 ms |
| Qwen3 4B `scr_medium` | 5/6 · 6/6 · 2/2 | 1.747 ms | 20.265 ms |
| Qwen3 4B `scr_minimal` | 4/6 · 5/6 · 2/2 | 1.706 ms | 19.674 ms |

Untuk MVP pada beban dengan OCR, kandidat sementara adalah preprocessing di CPU, parser KK grid, dan Qwen3 4B dengan konteks penuh. Di antara konfigurasi yang memberikan 6/6 kutipan dan 2/2 abstensi, kandidat ini memiliki p95 terendah saat OCR berjalan. Keyword menjadi pilihan retrieval pada korpus sintetis yang diukur dengan p95 4,87 ms. Angka kualitas GPU masih di bawah usulan target jawaban, sehingga keputusan produksi tetap terbuka.

Untuk mengulang konfigurasi GPU kandidat melalui API, gunakan `LLM_MODEL_NAME=Qwen3-4B-Q4_K_M.gguf` dan alias server yang sama. Set `retrieval_mode` ke `hybrid` dan `context_reduction` ke `full`. Perbandingan model GPU memakai hybrid yang sama untuk semua varian.

Skor jawaban mensyaratkan nilai beserta satuan jika tercantum pada label. Dalam pemeriksaan ulang, satu jawaban 4B mengembalikan `45` untuk jawaban berlabel `45 detik` dengan kutipan halaman yang benar. Sebagian keluaran 1.7B mengulang awalan `evidence_id=` dalam ID kutipan sehingga ditahan oleh pemeriksaan ID.

Usulan target untuk dibahas dengan pemilik sistem adalah p95 retrieval 150 ms, akurasi field yang diterima otomatis 99%, akurasi jawaban berkutipan dan abstensi 95%, dan peak VRAM 3.584 MiB agar ada ruang pada kartu 4 GiB. Porsi review perlu dipantau bersamaan dengan akurasi penerimaan otomatis. Satu temuan akses lintas akun yang tidak diizinkan menggagalkan uji akses. SLA dan keputusan produksi memerlukan dokumen serta volume yang mewakili pemakaian bisnis.

## Pemrosesan dan retensi

Tujuan MVP adalah mengekstrak field yang diperlukan untuk verifikasi KTP/KK, menerbitkan lookup metadata sertifikat, serta menjawab pertanyaan berdasarkan bukti dokumen yang diizinkan. Pencarian naratif dibatasi pada bagian sertifikat dan dokumen umum yang disetujui oleh pipeline. NIK mengikuti izin dan masking. Simpan dokumen, OCR, dan crop pada penyimpanan privat terenkripsi. Log dan audit mencatat kejadian dan ID dengan redaksi field sensitif. Jalur penghapusan menghapus indeks aktif, field, halaman, serta blob lokal terkait.

Pemilik sistem atau pengendali data perlu menetapkan dasar dan tujuan pemrosesan setiap jenis dokumen, daftar field wajib termasuk kebutuhan NIK penuh, peran yang boleh melihat atau mengunduh sumber asli, masa simpan per jenis data, prosedur penghapusan di cadangan, serta proses permintaan subjek data. Nilai 30 hari di konfigurasi adalah usulan retensi cadangan. Verifikasi penghapusan salinan cadangan memerlukan job retensi yang ditetapkan oleh pemilik sistem.
