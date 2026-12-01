# Rujukan riset dan model

Dicek dari halaman resmi pada 27 November 2026. "Belum terverifikasi" berarti sumber resmi tidak menyebutkannya; jangan dianggap benar sebelum diukur sendiri.

## Model yang dipakai atau dikandidatkan

| Model | Lisensi | Boleh komersial | Ukuran | Cara jalan lokal | Sumber |
| --- | --- | --- | --- | --- | --- |
| PP-OCRv5 mobile (det + `latin_PP-OCRv5_mobile_rec`) | Apache-2.0 | Ya | kecil | PaddleOCR 3.7, ONNX Runtime (CPU atau CUDA) | https://www.paddleocr.ai/latest/en/version3.x/algorithm/PP-OCRv5/PP-OCRv5_multi_languages.html |
| PP-OCRv6 tiny / small / medium | Apache-2.0 | Ya | 1,5M / 7,7M / 34,5M parameter | PaddleOCR 3.7 (medium jadi bawaan 3.7), ONNX Runtime | https://www.paddleocr.ai/v3.7.0/version3.x/algorithm/PP-OCRv6/PP-OCRv6.html, arXiv 2606.13108 |
| PP-LCNet_x1_0_doc_ori (arah halaman 0/90/180/270) | Apache-2.0 | Ya | 7 MB, sekitar 3 ms CPU | `DocImgOrientationClassification` | https://huggingface.co/PaddlePaddle/PP-LCNet_x1_0_doc_ori |
| UVDoc (meluruskan halaman melengkung) | Apache-2.0 (kartu Paddle), kode asal MIT | Ya | 30 MB, sekitar 0,9 s per halaman CPU | `TextImageUnwarping` | https://huggingface.co/PaddlePaddle/UVDoc |
| PP-DocLayoutV3 (tata letak, urutan baca, kotak poligon) | Apache-2.0 | Ya | belum terverifikasi | `LayoutDetection(model_name="PP-DocLayoutV3")`; dipakai di dalam PaddleOCR-VL | https://huggingface.co/PaddlePaddle/PP-DocLayoutV3, arXiv 2606.23344 |
| PP-StructureV3 | Apache-2.0 | Ya | model bawaan besar dan lambat menurut dokumentasi | `PPStructureV3(device="cpu")` | https://www.paddleocr.ai/latest/en/version3.x/pipeline_usage/PP-StructureV3.html |
| PaddleOCR-VL-1.5 (0,9B) | Apache-2.0 | Ya | GGUF 936 MB + mmproj 882 MB; terukur 1,9 GB memori kartu | llama.cpp `llama-server --mmproj` (dukungan sejak PR #18825); PaddleOCR `pipeline_version="v1.5"` | https://huggingface.co/PaddlePaddle/PaddleOCR-VL-1.5, arXiv 2601.21957 |
| PaddleOCR-VL-1.6 (0,9B) | Apache-2.0 | Ya | GGUF resmi `PaddlePaddle/PaddleOCR-VL-1.6-GGUF` | Arsitektur sama dengan 1.5; PaddleOCR 3.7 memakai v1.6 sebagai bawaan `PaddleOCRVL` | https://huggingface.co/PaddlePaddle/PaddleOCR-VL-1.6, arXiv 2606.03264 |
| Qwen3-VL-4B-Instruct | Apache-2.0 | Ya | GGUF resmi Q4_K_M 2,5 GB + mmproj | llama.cpp (dukungan qwen3vl sejak b6907) | https://huggingface.co/Qwen/Qwen3-VL-4B-Instruct-GGUF |
| Qwen3-VL-8B-Instruct | Apache-2.0 | Ya | GGUF Q4_K_M 5,03 GB, tidak muat di kartu 4 GB | llama.cpp dengan sebagian di CPU | https://huggingface.co/Qwen/Qwen3-VL-8B-Instruct-GGUF |
| Qwen3-4B-Instruct-2507 | Apache-2.0 | Ya | GGUF Q4_K_M 2,5 GB (tidak ada GGUF resmi Qwen; `unsloth/Qwen3-4B-Instruct-2507-GGUF`) | llama.cpp dengan `response_format` json_schema | https://huggingface.co/Qwen/Qwen3-4B-Instruct-2507 |
| Docling 2.x | Kode MIT; model tata letak Heron Apache-2.0; TableFormer ditandai Apache-2.0 dan CDLA-Permissive-2.0 | Ya | layout 42,9M parameter | `PdfPipelineOptions(artifacts_path=...)` untuk luring | https://github.com/docling-project/docling, arXiv 2501.17887 |
| Tesseract 5 + `ind.traineddata` | Apache-2.0 | Ya | 7,9 MB data bahasa Indonesia | pembanding EXP-01 | https://github.com/tesseract-ocr/tessdata |

## Yang tidak boleh dipakai di produksi tanpa izin tambahan

| Nama | Alasan |
| --- | --- |
| LayoutLMv3 (`microsoft/layoutlmv3-base`) | CC-BY-NC-SA-4.0, non-komersial. Hanya rujukan riset KIE multimodal (arXiv 2204.08387). |
| OCRia-nano-1 (`llamaindex/OCRia-nano-1`) | Lisensi `ocria-nano-1-license` (AI Pubs Open RAIL-M termodifikasi): gratis untuk riset, benchmark, dan R&D internal, tetapi melarang pemakaian komersial untuk organisasi dengan pendapatan tahunan atau total pendanaan di atas USD 2 juta (termasuk LPEI / Indonesia Eximbank) maupun layanan OCR/parsing yang bersaing dengan LlamaParse/LlamaCloud tanpa lisensi komersial LlamaIndex. LiteParse (penggeraknya) berlisensi Apache-2.0. |
| MinerU | "MinerU Open Source License": Apache-2.0 ditambah syarat lisensi komersial terpisah di atas 100 juta pengguna aktif bulanan atau pendapatan USD 20 juta per bulan. Grup perbankan kemungkinan melewati batas pendapatan, jadi perlu lisensi yang dinegosiasikan. |
| Data OmniDocBench | Kode Apache-2.0, data hanya untuk riset. Metriknya (jarak edit ternormalisasi, TEDS, TEDS-S, urutan baca) ditulis ulang dan dihitung pada dokumen kita sendiri. |

## Rujukan arsitektur

| Rujukan | Lisensi | Dipakai untuk |
| --- | --- | --- |
| ExtractThinker | Apache-2.0 | Pola ekstraksi berbasis skema dengan LLM lokal |
| OpenContracts | MIT (versi lama AGPL-3.0; cek versi sebelum mengambil apa pun) | Pola anotasi dan tinjauan dokumen |
| OmniDocBench | lihat di atas | Definisi metrik |

## Fakta teknis yang memengaruhi desain

- PaddleOCR 3.7 mengganti bawaan pipeline OCR biasa ke PP-OCRv6_medium dan bawaan `PaddleOCRVL` ke v1.6. Kode ini selalu menyebut mesin dan versi secara eksplisit.
- PaddleOCR-VL tidak memberi kotak per kata pada mode `OCR:`; PP-StructureV3 dan PP-OCR memberi kotak per baris atau kata. Bukti posisi untuk tiap nilai karena itu tetap diambil dari PP-OCR.
- `llama-server` mendukung keluaran terkunci skema lewat `response_format: {"type": "json_schema", ...}`. Batasan: hanya sebagian JSON Schema, tanpa `$ref` bersarang, `pattern` harus diawali `^` dan diakhiri `$`, model tidak melihat skema sehingga skema juga ditulis di prompt. Hasil selalu divalidasi ulang dengan Pydantic.
- Paddle yang terpasang hanya untuk CPU. Membaca di kartu grafis dilakukan lewat ONNX Runtime GPU (CUDA 12 + cuDNN 9) atau lewat llama.cpp untuk model penglihatan.
