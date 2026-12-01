# ADR 0003: Web tetap React + Vite, dilayani FastAPI

Status: diterima, 27 November 2026.

## Konteks

Prompt induk menyebut Next.js dan Tailwind CSS sebagai pilihan. Repo sudah punya SPA React 19 + TypeScript + Vite dengan sistem desain sendiri (`DESIGN.md`, token warna terang dan gelap, uji kontras), dibangun menjadi berkas statis di `app/web_static/` dan dilayani FastAPI.

## Keputusan

Tetap React + Vite. Tidak ada Node.js yang berjalan di server produksi; hasil build hanya berkas statis. Next.js tidak memberi manfaat yang dibutuhkan di sini (tidak ada SEO, tidak ada render di server), dan menambah satu proses yang harus dijaga di jaringan luring. Tailwind tidak dipasang karena sistem desain sudah memakai token CSS sendiri.

## Kapan ditinjau ulang

Bila tim frontend bank mewajibkan Next.js, atau bila aplikasi web harus dipasang terpisah dari API.
