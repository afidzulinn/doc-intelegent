# ADR 0005: Pembagian CPU dan GPU, satu model penglihatan di kartu pada satu waktu

Status: diterima, 27 November 2026.

## Konteks

Laptop acuan: i5-12500H (16 thread), RAM 16 GB, RTX 3050 4 GB. Pengukuran 27 November 2026 pada 60 dokumen berkunci jawaban yang sama (`benchmarks/results/reading-by-sample-size.json`):

| Pembaca | Perangkat | Rata-rata per dokumen | Nilai terbaca |
| --- | --- | --- | --- |
| PP-OCRv5 mobile | CPU (ONNX Runtime) | 1.953 ms | 390/400 |
| PP-OCRv5 mobile | GPU (ONNX Runtime CUDA) | 576 ms | 390/400 |
| Aplikasi utuh dengan PP-OCRv5 | CPU | 4.690 ms | 404/422 benar otomatis, 0 salah lolos |
| Aplikasi utuh dengan PP-OCRv5 | GPU | 476 ms | 404/422 benar otomatis, 0 salah lolos |
| PaddleOCR-VL-1.5 halaman penuh | GPU (llama.cpp) | 4.417 ms | 339/400, 9 dokumen berulang |

Paddle yang terpasang hanya versi CPU. ONNX Runtime GPU 1.19 dengan CUDA 12 dan cuDNN 9 berjalan di kartu ini.

## Keputusan

- PP-OCR berjalan di GPU lewat ONNX Runtime CUDA bila tersedia (`OCR_DEVICE=gpu`), dengan batas memori (`OCR_GPU_MEMORY_MB`); bila tidak, di CPU.
- Model penglihatan dan bahasa (PaddleOCR-VL, Qwen3-VL, Qwen3-4B-Instruct) berjalan di `llama-server` lokal. Di kartu 4 GB hanya satu yang dimuat pada satu waktu; pengelola model memuat dan melepas sesuai antrean.
- Model penglihatan tidak dijalankan untuk setiap halaman. Rute memilihnya hanya untuk halaman dengan tabel atau tata letak kompleks, atau sebagai pembaca kedua untuk nilai kritis.
- Profil perangkat keras dipilih dari hasil deteksi (`nvidia-smi`), bukan diasumsikan. Angka kapasitas untuk L4, L40, A100, H100 ditandai sebagai perkiraan sampai diukur.

## Akibat

Paket `onnxruntime-gpu` menggantikan `onnxruntime` di lingkungan GPU (keduanya memakai nama modul yang sama, jadi tidak boleh terpasang bersamaan). Lingkungan CPU tetap memakai `onnxruntime`.
