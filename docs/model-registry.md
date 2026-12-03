# Registri Model Lokal

Diperbarui: 1 Desember 2026. Seluruh ukuran berkas dan digest SHA-256 dihitung langsung oleh `app.model_registry.inspect_installed_models(include_sha256=True)` dari artefak lokal di bawah `models/`.

## Profil perangkat keras acuan (terdeteksi)

Hasil `app.model_registry.detect_hardware_profile()`:

| Parameter | Nilai terukur |
| --- | --- |
| Prosesor | Intel Core i5-12500H, 16 thread |
| RAM total | 15,7 GB |
| Kartu grafis | NVIDIA GeForce RTX 3050 Laptop GPU, 4096 MiB VRAM |
| ONNX Runtime GPU | `onnxruntime-gpu==1.19.0` + CUDA 12.6 + cuDNN 9.3 (`CUDAExecutionProvider` aktif, bawaan `OCR_DEVICE=gpu`) |
| Batas VLM bersamaan (4 GB VRAM) | Maksimal 1 model terkuantisasi pada satu waktu (ADR 0005) |

## Daftar model lokal dan status lisensi produksi

| ID model | Nama | Peran | Runtime & presisi | Ukuran ONNX/GGUF di disk | Lisensi | Boleh produksi Eximbank |
| --- | --- | --- | --- | ---: | --- | --- |
| `ppocrv5_mobile` | PP-OCRv5 mobile | OCR utama (bawaan) | ONNX Runtime CUDA, FP16 Tensor Core (FP32 arsip) | 9,6 MB FP16 (18,74 MB FP32) | Apache-2.0 | Ya |
| `ppocrv6_small` | PP-OCRv6 small | OCR generasi baru ringan (50 bahasa) | ONNX Runtime CUDA, FP32 det + FP16 rec | 19,5 MB aktif (29,60 MB FP32) | Apache-2.0 | Ya |
| `ppocrv6_medium` | PP-OCRv6 medium | OCR generasi baru paling teliti | ONNX Runtime CUDA, FP16 Tensor Core (FP32 arsip) | 66,1 MB FP16 (132,17 MB FP32) | Apache-2.0 | Ya |
| `ocria_nano` | OCRia-nano-1 (LlamaIndex) | Pembanding OCR + LayoutNet (8,1M param, CPU-first) | ONNX Runtime CPU/CUDA, FP32 + INT8 (`rec_latin`) | 17,77 MB (1,4 MB untuk det+router+Latin) | `ocria-nano-1-license` (Open RAIL-M modified) | Tidak tanpa lisensi komersial (> USD 2 juta) |
| `paddleocr_vl_1_5` | PaddleOCR-VL-1.5 | VLM pembaca halaman kompleks (0,9B) | llama.cpp CUDA, GGUF | 1.733,34 MB | Apache-2.0 | Ya |
| `paddleocr_vl_1_6` | PaddleOCR-VL-1.6 | VLM pembaca halaman kompleks terbaru (0,9B) | llama.cpp CUDA, GGUF | 1.733,34 MB | Apache-2.0 | Ya |

## Checksum SHA-256 berkas terpasang

| Model | Berkas relatif | Ukuran (byte) | SHA-256 |
| --- | --- | ---: | --- |
| `ppocrv5_mobile` | `models/paddleocr/official_models/PP-OCRv5_mobile_det/inference.onnx` | 4.826.518 | `a431985659dc921974177a95adcfbb90fd9e51989a5e04d70d0b75f597b6e61d` |
| `ppocrv5_mobile` | `models/paddleocr/official_models/latin_PP-OCRv5_mobile_rec/inference.onnx` | 8.042.023 | `7888113072263cb471b93f66dd5e2ad70548dc526fa1ace760d0d973dd121498` |
| `ppocrv5_mobile` | `models/paddleocr/official_models/PP-LCNet_x1_0_textline_ori/inference.onnx` | 6.777.816 | `38aa97cd4be591e0ad304e659f07ba30d946f27a63315433f6659c69c8778345` |
| `ppocrv6_small` | `models/paddleocr/official_models/PP-OCRv6_small_det/inference.onnx` | 9.880.512 | `d73e0058b7a8086bbd57f3d10b8bcd4ff95363f67e06e2762b5e814fe9c9410e` |
| `ppocrv6_small` | `models/paddleocr/official_models/PP-OCRv6_small_rec/inference.onnx` | 21.159.378 | `5435fd747c9e0efe15a96d0b378d5bd157e9492ed8fd80edf08f30d02fa24634` |
| `ppocrv6_medium` | `models/paddleocr/official_models/PP-OCRv6_medium_det/inference.onnx` | 62.032.837 | `eb13b44b25bb36f89528b68720af8a61d9cf381176107f465db1757b65d086e1` |
| `ppocrv6_medium` | `models/paddleocr/official_models/PP-OCRv6_medium_rec/inference.onnx` | 76.554.979 | `9c09abf0957f7968c7586464b7397b84ad2387a0497a351af40e9acc71b673ba` |
| `ocria_nano` | `models/ocria-nano-1/det.onnx` | 347.580 | `70ea641d74c4d7d3acb734002cc1507350d8350ad44aeedc6f8ac6017dbcff7a` |
| `ocria_nano` | `models/ocria-nano-1/router.onnx` | 159.029 | `daccb2e3ce3891b7cb95037ada3861e05fd288d7678d2a1e662d9483e04dd361` |
| `ocria_nano` | `models/ocria-nano-1/rec_latin.onnx` | 943.530 | `7ac8f6815b4b127f244c14f86c51f65224c82e022c1ee71f867f2be955be4da4` |
| `ocria_nano` | `models/ocria-nano-1/tablenet.onnx` | 17.182.635 | `3b913866067d6e43f73a4e4c9c1eace955b7959447043cc39ea1d30e4c552a95` |
| `paddleocr_vl_1_5` | `models/vlm/PaddleOCR-VL-1.5.gguf` | 935.768.992 | `299051d54faa065abc505cc39b8383ea338fd3020c775ea3e0ba514a7022328c` |
| `paddleocr_vl_1_5` | `models/vlm/PaddleOCR-VL-1.5-mmproj.gguf` | 881.770.496 | `e7f1a72400fba517046f90d964e2fa0f4dac7781ee3b1bc5d2022f5f8cecbd87` |
| `paddleocr_vl_1_6` | `models/vlm/PaddleOCR-VL-1.6/PaddleOCR-VL-1.6-GGUF.gguf` | 935.769.056 | `f3ae46ec885050acf4b3d31944431e1fd90d50664fb09126af4a3c050ba14ee8` |
| `paddleocr_vl_1_6` | `models/vlm/PaddleOCR-VL-1.6/PaddleOCR-VL-1.6-GGUF-mmproj.gguf` | 881.770.560 | `204d757d7610d9b3faab10d506d69e5b244e32bf765e2bab2d0167e65e0a058a` |

## Optimasi FP16 ONNX + Graph Fusion di GPU RTX 3050 (1 Des 2026)

Dikonversi lewat `python -m scripts.optimize_ocr_fp16` (`app/ocr_fp16.py`) dengan arsip FP32 tetap utuh (`inference.onnx` + `inference_fp16.onnx`), gerbang paritas numerik GPU (`cosine >= 0,995`, `argmax >= 0,985`, 0 NaN/Inf) dan gerbang kecepatan (`min_speedup >= 1,02x`), serta `ORT_ENABLE_ALL` + `cudnn_conv_use_max_workspace=1` (`OCR_PRECISION=auto`):

| Mesin (GPU RTX 3050, 60 dok) | Waktu FP32 | Waktu FP16 | Percepatan | Terbaca (/400) | Delta akurasi | Catatan |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| **PP-OCRv5 mobile** | 38,62 dtk (644 ms/dok) | **17,91 dtk (298 ms/dok)** | **2,16x (-53,6%)** | **396 / 400** | **+0** | Ketiga model (`det`, `rec`, `ori`) fused FP16; ukuran 18,8 MB -> 9,6 MB |
| **PP-OCRv6 small** | 24,77 dtk (413 ms/dok) | **23,77 dtk (396 ms/dok)** | **1,04x (-4,0%)** | **397 / 400** | **+0** | `rec` & `ori` fused FP16; `small_det` otomatis tetap FP32 oleh gerbang kecepatan |
| **PP-OCRv6 medium** | 40,19 dtk (670 ms/dok) | **34,53 dtk (576 ms/dok)** | **1,16x (-14,1%)** | **399 / 400** | **+0** | `rec` fused FP16 (1,47x), `medium_det` conservative FP16 (1,03x); ukuran 132 MB -> 66 MB |

Uji aplikasi penuh (`aplikasi:ppocrv5_mobile@gpu` dengan FP16 aktif, termasuk unggah terenkripsi, PostgreSQL, ekstraksi, dan validasi): turun dari **30,3 dtk (505 ms/dok)** menjadi **22,9 dtk (382 ms/dok, median 316 ms/dok, -24,4% end-to-end)** dengan **405/422** benar otomatis, **13** benar dicek, **4** tertahan, **0 salah lolos**, dan **80/80 NIK sah** (KTP 282 ms/dok, sertifikat 351 ms/dok, KK 742 ms/dok).

Catatan `TensorrtExecutionProvider`: paket `onnxruntime-gpu==1.19.0` menyertakan penyedia TensorRT, tetapi pustaka `nvinfer*.dll` tidak terpasang di host ini (`LoadLibrary` error 126). Jalur aktif menggunakan `CUDAExecutionProvider` + cuDNN 9.3 + `ORT_ENABLE_ALL` + `cudnn_conv_use_max_workspace=1` yang langsung menjalankan kernel FP16 Tensor Core Ampere di RTX 3050.

Data mentah paritas kernel dan benchmark 60 dokumen tersimpan di `benchmarks/results/ocr-fp16-parity.json` dan `benchmarks/results/ocr-fp16-vs-fp32.json`.

## Optimasi Native ONNX Pipeline, CV Proxy, dan Micro-Cascade (3 Des 2026)

Dilanjutkan pada lapisan mesin inferensi (`app/ocr_fast.py`, `app/ocr.py`, `app/page_quality.py`, `app/ingest_worker.py`, `app/extractors.py`):

1. **Native ONNX Runtime Pipeline (`FastPaddleOnnxPipeline`)**: melewati wrapper Python PaddleX sehingga cold startup turun dari **21-27 detik menjadi ~1,4-2,3 detik (~10x lebih cepat)**, deteksi dijalankan sekali per halaman (menghapus deteksi ganda `_detect_sideways_share`), orientasi garis di-probe maksimal 8 crop terlebar per halaman, dan batching pengenalan dikelompokkan berdasarkan rasio lebar (`REC_MAX_SPREAD=1,25`, `REC_MIN_W=160`) agar global self-attention SVTR tidak terdistorsi padding nol.
2. **CV Proxy & Scale Floor**: deteksi perspektif/deskew dihitung pada proxy skala kecil (`<= 900 px`), persentil kualitas pakai histogram `O(256)` (`fast_u8_percentiles`), dan kartu kecil/hasil warp dinormalisasi ke lantai skala `factor = max(1,6, min(2,5, 620 / min_side))` dengan `INTER_LANCZOS4`.
3. **Micro-Cascade & Pemulihan Crop Dua Arah**: crop dengan skor `< 0,88` (~1,2% crop) dapat diuji ulang dengan `PP-OCRv6_medium_rec` FP16 (`OCR_CASCADE_REC=auto`), worker mempertahankan thread CUDA persisten, dan ketidakcocokan NIK vs `tanggal_lahir` memicu re-OCR dua arah pada crop gambar.

| Mesin (GPU RTX 3050, 60 dok) | Waktu FP32 (PaddleX) | Waktu FP16 (PaddleX) | Waktu Native Fast FP16 | Percepatan vs FP32 | Terbaca (/400) | Warmup |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| **PP-OCRv5 mobile** (`cascade=off`) | 38,62 dtk (644 ms/dok) | 17,91 dtk (298 ms/dok) | **11,66 dtk (194 ms/dok)** | **3,31x (-69,8%)** | **398 / 400** | 2,0 dtk |
| **PP-OCRv5 mobile** (`cascade=auto`) | 38,62 dtk (644 ms/dok) | 17,91 dtk (298 ms/dok) | **12,53 dtk (209 ms/dok)** | **3,08x (-67,6%)** | **398 / 400** | 1,4 dtk |
| **PP-OCRv6 small** (`cascade=off`) | 24,77 dtk (413 ms/dok) | 23,77 dtk (396 ms/dok) | **13,27 dtk (221 ms/dok)** | **1,87x (-46,4%)** | 396 / 400 | 1,9 dtk |
| **PP-OCRv6 medium** (`cascade=off`) | 40,19 dtk (670 ms/dok) | 34,53 dtk (576 ms/dok) | **21,46 dtk (358 ms/dok)** | **1,87x (-46,6%)** | 397 / 400 | 2,3 dtk |

Uji aplikasi penuh (`aplikasi:ppocrv5_mobile@gpu`, termasuk enkripsi Fernet, PostgreSQL, ekstraksi, dan validasi): turun dari **30,3 dtk (505 ms/dok)** -> **22,9 dtk (382 ms/dok)** -> **18,0 dtk (300 ms/dok, median 259 ms/dok, -40,6% end-to-end vs FP32)** dengan **406/422** benar otomatis, **13** benar dicek, **3** tertahan (turun dari 11), **0 salah lolos**, dan **80/80 NIK sah** (lebih cepat dari `OCRia-nano-1` GPU aplikasi 18,7 dtk dengan 0 salah lolos dibanding 12 salah lolos). Data mentah tersimpan di `benchmarks/results/ocr-machine-opt-gpu.json`.

## Ringkasan uji langsung PaddleOCR-VL-1.6 GGUF (1 Des 2026)

Diukur lewat adaptor `app/vlm_adapter.py` (`llama-server.exe` di GPU RTX 3050 4 GB, VRAM tambahan terukur **1.889 MB**, kecepatan decode **153 sampai 168 token/detik**):

1. **Mode `OCR:`** pada sampel uji sintetis: KTP rusak (perspektif, miring, buram) **9/9** (1,74 sampai 2,26 detik), sertifikat COO/SKA dan COA **19/19** (2,13 sampai 2,26 detik). Pada KK 2 anggota halaman utuh, mode `OCR:` mencatat **5/6** dalam 4,45 detik dengan `looped=True`.
2. **Mode `Table Recognition:`** menghasilkan format OTSL (`<fcel>`, `<ecel>`, `<lcel>`, `<ucel>`, `<nl>`) yang langsung di-parse ke `CanonicalTable` (`canon-1`): tabel ekspor sintetis 4x4 terbaca **16/16 sel tepat** dalam **0,85 detik** (`looped=False`), dan KK 2 anggota yang sempat berulang di mode `OCR:` naik menjadi **6/6** dalam **2,06 detik** (`looped=False`, tabel `6 x 9`).
3. **Hasil benchmark 60 dokumen & 15 halaman asli** (tercatat di `benchmarks/results/reading-by-sample-size.json` dan `reading-raw_data_sample_1-vl16.json`): halaman penuh **378/400** (251,7 dtk, 9 berulang); dengan pemotong tata letak **PP-DocLayoutV3** naik ke **392/400** (KK 149/150, sertifikat 160/160, **0 berulang**, 557,8 dtk) dan pada pindaian asli `raw_data_sample_1` turun ke **0 halaman berulang / terpotong** (133,2 dtk untuk 15 halaman).

## Ringkasan perbandingan OCRia-nano-1 vs PP-OCR (1 Des 2026)

Diukur pada 60 dokumen berkunci jawaban (30 KTP rusak, 10 KK, 20 sertifikat; 400 nilai tercetak) dan 5 berkas pindaian asli (`dataset/raw_data_sample_1`, 15 halaman):

1. **Kecepatan**: `OCRia-nano-1` di GPU RTX 3050 selesai dalam **13,7 detik** (229 ms/dokumen; **18,7 detik** lewat aplikasi utuh) pada 60 dokumen dan **7,1 detik** (471 ms/halaman; **7,8 detik** lewat aplikasi utuh) pada 15 halaman pindaian asli. Di CPU selesai dalam **16,0 detik** (267 ms/dokumen) pada 60 dokumen dan **8,3 detik** (555 ms/halaman) pada pindaian asli.
2. **Ketepatan**: `OCRia-nano-1` membaca **365 dari 400** nilai di GPU dengan pra-proses adaptif (360/400 sebelumnya di CPU): kuat pada sertifikat (**158/160 = 98,8%**) dan KK (**145/150 = 96,7%**), tetapi lemah pada font OCR-A NIK e-KTP karena model `rec_latin.onnx` (0,80M param int8, 791 karakter Latin+Kirilik+Yunani) sering menukar angka OCR-A (`3 -> B/з`, `1 -> L/I`, `6 -> ь`). Lewat aplikasi utuh, `OCRia-nano-1` masih menghasilkan **9 sampai 12 salah lolos**, dibanding **0 salah lolos** pada PP-OCRv5.
3. **Keputusan produksi**: Pertahankan **PP-OCRv5 mobile** (bawaan, 0 salah lolos, Apache-2.0) atau **PP-OCRv6 small** (397/400, Apache-2.0). `OCRia-nano-1` dipertahankan sebagai pembanding riset/benchmark lokal saja kecuali organisasi membeli lisensi komersial LlamaIndex dan menambahkan jalur khusus untuk NIK KTP.
