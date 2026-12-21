# Rencana implementasi

## Heartbeat worker dan worker paralel, 21 Desember 2026

- [x] Worker kini menulis heartbeat dari thread sendiri setiap 15 detik, juga saat job berjalan. Sebelumnya heartbeat hanya ditulis di antara job, sehingga job lebih dari 240 detik membuat worker tampak tidak sehat dan peluncur gagal. Job yang berjalan lebih dari 30 menit menghentikan heartbeat, sehingga worker yang macet tetap terdeteksi.
- [x] Uji: tiga uji unit untuk heartbeat saat diam, saat job berjalan dan saat job melewati batas. Di Docker CPU, umur heartbeat paling lama 14 detik selama job 225 detik.
- [x] `DOCINTEL_WORKERS` mengatur jumlah worker (bawaan 1). Setiap worker mengambil job lain dengan `SKIP LOCKED`.
- [x] Ukur pada PC ini (Docker CPU, memori 7,59 GB, Qwen aktif), dua salinan berkas KTP dan KK diunggah bersamaan, satu kali per konfigurasi:

  | Worker | Selesai | Puncak memori semua kontainer |
  | --- | --- | --- |
  | 1 | 485 detik | 5,3 GB |
  | 2 | 359 detik | 6,3 GB |

- [ ] Risiko: Qwen melayani satu permintaan sekaligus, sehingga worker kedua menunggu Qwen dan percepatan hanya sekitar 1,35 kali. Worker menghentikan job di atas 3 GB, sehingga dua worker dengan berkas besar bisa melewati memori Docker 7,59 GB. Ulangi pengukuran beberapa kali dan dengan berkas besar sebelum menaikkan bawaan.

## Pemecahan otomatis per dokumen, 21 Desember 2026

- [x] Tanpa pilihan jenis, PDF yang berisi lebih dari satu dokumen kini dipecah menjadi dokumen anak, sama seperti mode pilihan. Jenis setiap halaman diambil dari deteksi otomatis. Kartu identitas menjadi satu dokumen per halaman. Halaman dokumen umum, sertifikat dan invoice yang berurutan tetap satu dokumen. Berkas berisi satu dokumen tetap dibaca di tempat. Pilihan jenis kini hanya mempersempit jenis yang dibaca.
- [x] Alasan: berkas KTP dan KK tanpa pilihan sebelumnya menjadi satu dokumen KTP, sehingga isian kepala KK, termasuk nomor KK, tidak terbaca. Satu dokumen hanya memakai satu skema.
- [x] Uji: KTP, KTP, KK tanpa pilihan menjadi tiga anak. Satu KTP tanpa pilihan tidak dipecah. Uji bundel perjanjian dan KTP kini mengharapkan dua anak, dengan NIK pada anak KTP. Gambar (PNG, JPG) tidak dipecah.
- [ ] Risiko: invoice beberapa halaman dengan halaman lanjutan yang terdeteksi sebagai dokumen umum akan terpecah sebelum halaman totalnya. Ukur pada berkas nyata berlabel sebelum menambah aturan penggabungan.

## Pembacaan dinamis dengan cakupan baca, 21 Desember 2026

- [x] Baca kedua tabel anggota KK lewat baris penomoran kolom (1) sampai (17), lalu sambungkan lewat kolom "No". Ke-17 kolom anggota kini terisi, termasuk pendidikan, golongan darah, status hubungan dan nama orang tua. Nilai hanya mengisi kolom kosong. Lihat [rencana](superpowers/plans/2026-12-21-pembacaan-dinamis.md).
- [x] Ukur cakupan baca per halaman. Baris yang belum masuk isian dibaca sebagai `lain.{label}`. Pada dokumen umum, tabel berjudul dibaca sebagai `tabel.{t}.{baris}.{kolom}`.
- [x] Jika cakupan di bawah `reading_coverage_target` (0,85) dan Qwen aktif, Qwen membaca hanya baris yang belum tercakup. Usulan disimpan hanya jika nilainya ditemukan di baris itu, selalu dengan status perlu verifikasi. Label identitas seperti NIK dan nomor KK dari model ditolak.
- [x] Dokumen umum yang hanya berisi isian terbuka tetap masuk tinjauan manusia. Halaman tinjauan menampilkan cakupan dan menandai baris yang belum terbaca dengan garis putus.
- [x] Uji dengan halaman sintetis dan PDF KK digital melalui worker. Seluruh suite tidak menambah kegagalan baru dibanding kondisi sebelum perubahan.
- [ ] Kalibrasi ambang cakupan dan ukur ketepatan per sel pada KK dan dokumen umum nyata berlabel. Simpan bukti per sel tabel kedua KK di basis data.
- [x] Perbaiki lima temuan dari uji KK pindaian nyata di Docker CPU. Laporan hanya memuat jumlah dan nama kolom.
  - Batas kolom kini berada di celah kosong terlebar antara dua label. Celah yang menyentuh label kanan tidak dipakai, kecuali kolom itu kosong. Sebelumnya teks pendek di kolom lebar masuk ke kolom sempit kosong di sebelahnya. Pada KK nyata, ketiga anggota kini terisi 14 kolom. Tiga kolom lain memang kosong di sumber.
  - Sel tanpa huruf dan angka, misalnya `•` hasil OCR dari tanda `-`, dianggap kosong. Baris kosong tidak lagi menjadi anggota baru.
  - Label kepala keluarga wajib diawali "NAMA". Teks "KEPALA KELUARGA" di blok tanda tangan tidak lagi dibaca sebagai label.
  - Nilai berlabel berhenti di lompatan kolom (celah lebih dari empat lebar huruf). Pada KK nyata, alamat sebelumnya ikut memuat label kolom kanan karena OCR tidak membaca titik dua kolom itu.
  - Nomor KK dibaca dari baris "No." atau "Nomor KK" yang nilainya tepat 16 angka. Judul tabel anggota juga diawali "No", sehingga aturan lama menolak nomor itu karena ada empat kecocokan. Nomor yang sama dengan NIK anggota tetap ditolak. Pada KK nyata, nomor terbaca dari baris di bawah judul.
  - Pada KTP, KK, NPWP dan sertifikat, pasangan label yang cocok dengan kolom tetap yang kosong mengisi kolom itu dengan status perlu verifikasi. Pasangan dibaca dari semua baris, kecuali nilainya sudah ada di kotak bukti pembaca lain. Dokumen umum tetap memakai `lain.*`.
  - Qwen membaca teks saja dengan anggaran 90 detik per halaman dan paling banyak 20 isian. Satu isian yang terlalu panjang dibuang tanpa menolak jawaban lain. Pada CPU, gambar menambah sekitar 23 detik dan membuat satu panggilan melewati 90 detik.

## Pilihan jenis dokumen dan berkas campuran, 21 Desember 2026

- [x] Petugas memilih jenis dokumen saat unggah, misalnya KTP, KK, akta kelahiran atau invoice kesehatan. Tanpa pilihan, aplikasi tetap mendeteksi jenis otomatis dan membaca berkas sebagai satu dokumen. Lihat [rencana](superpowers/plans/2026-12-21-pilihan-jenis-dokumen.md).
- [x] Berkas dengan lebih dari satu dokumen terpilih dipecah menjadi dokumen anak. Setiap anak menyimpan halaman asal dan melewati alur biasa: ekstraksi, agen, tinjauan dan ekspor. Halaman di luar pilihan diberi tanda `dilewati`. Pemrosesan ulang tidak menambah anak baru.
- [x] Kontrak `structured-2` menambah akta kelahiran dengan isian tetap dan invoice kesehatan dengan isian dinamis (`rincian.*`, `ringkasan.*`, `lain.*`). Invoice memeriksa jumlah rincian terhadap total. Kedua jenis bersifat data pribadi.
- [x] Uji dengan PDF digital sintetis: dua KTP dalam satu berkas, akta dan invoice dalam satu berkas dengan agen mati dan menyala, serta pilihan tunggal dengan halaman lain. Seluruh suite: 344 lulus. Sebelas kegagalan sama dengan kondisi sebelum perubahan karena `onnxruntime` tidak terpasang di venv ini.
- [ ] Ukur ketepatan pemecahan dan isian pada dokumen nyata berlabel. Belum ada angka akurasi.
- [ ] Salin hasil OCR induk ke anak agar pindaian tidak dibaca dua kali. Tambahkan petunjuk Qwen untuk akta dan invoice setelah diuji pada sampel berlabel.

## Qwen pada PC baru dan pemeriksaan kontribusi, 21 Desember 2026

- [x] Lanjutkan `bd6455c` dengan opsi [pemasangan Qwen](qwen-vl.md) di Windows, Linux dan macOS. Verifikasi SHA-256 ketiga komponen PP-OCRv5 Mobile serta bobot dan proyektor Qwen yang sudah tersedia. Uji peluncur Windows di Docker dan enam skenario shell POSIX dengan simulasi Compose.
- [x] Bedakan ketersediaan berkas, konfigurasi, kesiapan model visual pada worker dan kontribusi model pada setiap versi dokumen. Periksa status di Studio serta jumlah isian pada halaman hasil dalam bahasa Indonesia dan Inggris. Uji tampilan hasil pada lebar 320, 390, 768 dan 1440 piksel di Chrome.
- [x] Uji Docker CPU terpisah dengan PNG, PDF KTP dan PDF KK sintetis. Pastikan keluaran terstruktur tertahan sebelum persetujuan dan tersedia sesudah pemeriksaan. Pastikan dua anggota KK tampil sebagai dua baris terpisah.
- [x] Perbaiki pemetaan negara tujuan, tujuan pembiayaan, tanggal dokumen dan tenggat pembayaran. Pada uji ulang formulir sintetis yang sama, tujuh isian acuan cocok di JSON. Empat berasal dari aturan dan tiga dari Qwen. Hasil ini hanya menguji integrasi.
- [x] Jalankan 152 tes terpilih dan delapan subtes pada CPU dengan ONNX Runtime 1.22.1. Aktifkan Docker pada `127.0.0.1:8787` setelah memastikan antrean kosong. Cocokkan aset web dengan build. Keempat layanan sehat. WSL tidak mendeteksi adaptor NVIDIA pada PC ini sehingga peluncur otomatis memilih CPU.
- [ ] Verifikasi pada mesin NVIDIA tujuan dan ukur hasil pada dokumen berlabel independen. Bobot dan image harus tersedia di masing-masing mesin.

## Pemeriksaan dokumen untuk klien, 20 Desember 2026

- [x] Jadikan **Proses dokumen** halaman awal. Hubungkan unggah, pencarian, filter status, pemantauan pekerjaan, koreksi, persetujuan dan unduh. Pertahankan [Studio alur](http://localhost:8787/#/alur/studio) untuk pemeriksaan teknis.
- [x] Cocokkan halaman dengan versi aktif dan ukuran koordinat pembaca. Sembunyikan penanda bila posisi tidak dapat dipastikan. Uji PDF berotasi, dimensi berbeda, akses dan pergantian versi.
- [x] Jalankan 216 tes backend terpilih pada CPU. Uji Edge dengan PDF sintetis delapan isian, penanda gambar PNG, koreksi, persetujuan serta penerimaan XLSX, CSV dan JSON di memori. Periksa tata letak pada lebar 320 hingga 1487 piksel, keyboard, tema, bahasa, nama panjang, hasil kosong dan pemulihan dari unggahan tidak valid.
- [x] Perbarui hanya API pada 8787 saat antrean kosong. Cocokkan aset web dengan versi uji, periksa volume dan status worker GPU. Pertahankan image terdahulu dengan tag lokal `docintel-local:before-client-ui-cpu`.
- [ ] Bandingkan waktu penyelesaian, kesalahan yang terlewat dan jumlah bantuan yang dibutuhkan petugas pada alur lama dan baru. Gunakan dokumen berlabel independen. Periksa juga pada perangkat sentuh fisik.

## Dokumen umum dan pembacaan ulang selektif, 20 Desember 2026

- [x] Hubungkan aturan label dan kalimat, lokasi sumber, pemeriksaan konflik, verifikasi manual, hasil per kolom dan ekspor JSON, CSV serta XLSX. Lihat [panduan alur dan pemetaan tiga makalah](agentic-ocr/alur-dokumen-umum.md).
- [x] Tampilkan progres versi yang diproses, hasil dan jejak per halaman. Pertahankan respons lama saat parameter `progress` tidak diminta.
- [x] Terapkan pembatasan alat, area dan pengulangan berdasarkan riwayat. Catat proporsi luas dan alasan setiap percobaan. Periksa isolasi tenant, versi aktif, data demo, label pertama, kelompok uji tertahan dan persetujuan sebelum membandingkan strategi secara luring.
- [x] Jalankan 212 tes terpilih pada Windows. Uji integrasi melalui Docker CPU untuk satu surat sintetis dalam PDF digital dan PNG. Keduanya melewati sepuluh tahap, delapan isian cocok dengan contoh, bukti tersedia dan ekspor menunggu persetujuan. Buka hasil XLSX dengan pembaca independen. Uji panel dan jejak melalui Edge pada lingkungan uji.
- [x] Perbarui API dan worker 8787 ketika antrean kosong. Verifikasi GPU otomatis, model PP-OCRv5 Mobile, mode pendamping, operasi luring, pemeriksaan wajib dan volume yang sama. Pemeriksaan GPU ini terbatas pada kesiapan worker.
- [ ] Ukur dampak perubahan dengan uji berpasangan pada pindai berlabel independen per jenis dokumen dan perangkat. Evaluasi kebijakan kandidat secara luring sebelum pengaktifan apa pun. Belum ada hasil pelatihan RL.

## Panduan instalasi per sistem operasi, 19 Desember 2026

- [x] Siapkan petunjuk instalasi, verifikasi, pengoperasian dan pemulihan untuk [Windows](instalasi-windows.md), [Linux](instalasi-linux.md) dan [macOS](instalasi-macos.md). Sertakan [pemasangan CPU luring](instalasi-luring.md) untuk AMD64 dan ARM64.
- [x] Susun tiga PDF dua halaman. Periksa tampilan, tautan, penyalinan perintah dan isi paket Docker serta ZIP LaTeX. Periksa sintaks 26 blok perintah shell dan 9 blok PowerShell. Seluruh 35 tes terkait perangkat serta peluncur lulus.
- [x] Validasi konfigurasi Compose untuk CPU AMD64, CPU ARM64 dan GPU NVIDIA AMD64. Konfigurasi Qwen tetap menggunakan CPU. Uji pada Mac fisik serta pemasangan luring di mesin baru masih perlu dilakukan.

## Instalasi Docker pada komputer NVIDIA, 19 Desember 2026

- [x] Sediakan [panduan tim IT](instalasi-gpu.md), [PDF](panduan/instalasi-gpu.pdf) dan peluncur `setup-gpu` untuk Ubuntu dan Windows. Pilihan instalasi ini mewajibkan OCR pada GPU dengan Qwen3-VL pada CPU. Peluncur `start` tetap menyediakan mode otomatis.
- [x] Uji pemasangan dan kasus kegagalan dengan simulasi perintah Docker di Windows dan Linux, termasuk `--offline` dan `--check`. Sebanyak 35 tes peluncur dan perangkat lulus di Windows, termasuk pemeriksaan umur laporan worker dalam nanodetik. Enam tes pemasangan juga lulus di kontainer Linux.
- [x] Validasi gabungan Compose, periksa SHA-256 bobot asli dalam kontainer luring, dan pastikan `--check` menolak worker CPU pada lingkungan terpisah meskipun API, worker, database dan Qwen sehat.
- [ ] Jalankan instalasi pertama dan uji dokumen sintetis pada GPU NVIDIA di mesin tujuan. Verifikasi pula pemindahan arsip image ke host luring bersih sebelum serah terima.

## Pemilihan perangkat OCR di Docker pada 17 Desember 2026

- [x] Sediakan [peluncur otomatis](workflow/README.md#pemilihan-gpu-dan-cpu) Windows dan POSIX. Periksa driver CUDA di kontainer tanpa dokumen atau jaringan. Minta satu GPU hanya untuk pemeriksaan dan worker. Pertahankan profil CPU serta volume yang sama bila pemeriksaan gagal.
- [x] Pisahkan paket ONNX Runtime CPU dan GPU. Tolak build yang menarik kedua paket secara langsung atau melalui dependensi lain. Gunakan PyMuPDF 1.28.2 untuk konversi PDF di kedua image.
- [x] Terapkan pemeriksaan kesiapan sesuai `reliable-ml`. Periksa penyedia CUDA tiap sesi dan uji gambar sintetis sebelum worker mengambil pekerjaan. Laporkan perangkat, presisi, penyebab perpindahan ke CPU dan jumlah percobaan ulang di `/ready`. Simpan perangkat worker pada identitas pekerjaan agar riwayat tetap konsisten setelah pergantian perangkat.
- [x] Uji pemilihan CPU otomatis di Docker Desktop Windows tanpa NVIDIA, CPU paksa, peluncur luring, PDF digital dan PNG sintetis. Uji simulasi mencakup GPU tersedia, inisialisasi gagal dan kehabisan memori. Di kontainer uji Linux, 106 tes terkait lulus dan satu tes dilewati karena model OCRia belum tersedia.
- [x] Verifikasi image GPU hanya memuat paket ONNX Runtime GPU, pustaka CUDA 12 dan cuDNN 9 dapat dimuat, dan pemeriksaan driver menolak sesi CUDA tanpa adaptor sebelum masuk ke kode native. Uji inferensi CPU pada gambar sintetis di image yang sama.
- [ ] Uji inferensi GPU fisik pada Docker Linux x86-64 dengan NVIDIA. Catat kesetaraan hasil dengan CPU, latensi p95 serta puncak memori untuk beban kerja berlabel. Build image dan simulasi tidak mengukur kinerja GPU.

## Format dokumen dan bukti per halaman pada 17 Desember 2026

- [x] Samakan pilihan PDF, JPEG, PNG statis, WebP statis, TIFF, DOCX dan XLSX pada empat jalur unggah. Tampilkan [batas konversi Office](workflow/README.md#format-dan-pratinjau) dan tolak tabel yang melampaui batas atau rumus tanpa hasil tersimpan.
- [x] Gunakan `computer-vision-python` dan `opencv` untuk memeriksa urutan halaman TIFF, dimensi, anggaran memori, latar transparan dan pemetaan abu-abu 16-bit pada TIFF dan PNG.
- [x] Kaitkan pratinjau dengan versi dan halaman sumber. Periksa perpindahan halaman dalam dua bahasa serta penolakan permintaan versi lama. TIFF yang dahulu masuk sebagai satu halaman perlu diunggah ulang melalui **Ganti versi**.
- [x] Gunakan `reliable-ml` untuk memisahkan uji fungsi dari pengukuran mutu. Sebanyak 55 tes terkait lulus di Windows dengan ONNX Runtime CPU. Uji peramban pada Docker QA mencakup tujuh format sintetis, PDF campuran, tinjauan, keluaran dan lima halaman dalam dua bahasa pada lebar 390 dan 1.440 piksel.
- [x] Periksa kesiapan API, basis data, worker, akses langsung dan pilihan format pada layanan Docker lokal di port 8787. Model aktif saat pemeriksaan adalah PP-OCRv5 mobile melalui ONNX Runtime CPU.
- [ ] Ukur kelengkapan per halaman dan akurasi per isian dengan label independen untuk setiap format. Uji sintetis di atas hanya memeriksa fungsi.

## Agentic OCR lokal pada 16 Desember 2026

- [x] Terapkan pemilihan Engineering Book Skills per pekerjaan dalam [AGENTS.md](../AGENTS.md). Gunakan `computer-vision-python` dan `opencv` untuk pemisahan lapisan teks dan area gambar, `ai-engineering` untuk batas tindakan agen, `reliable-ml` untuk uji per jalur, serta `data-intensive-systems` untuk transaksi dan pengendalian revisi.
- [x] Sediakan pilihan bahasa Inggris (awal) dan Indonesia di lima halaman dashboard serta studio luring. Uji penyimpanan preferensi, draf aturan, dokumen terpilih, hasil simulasi dan tata letak ponsel.
- [x] Buka kanvas langsung melalui sesi operator lokal. Uji pemeriksaan asal permintaan, izin operator, isolasi tenant dan API yang tetap memerlukan token.
- [x] Jalankan orkestrasi per versi, ekstraksi teks dan OCR, pemeriksaan tata letak, aturan berdasarkan jenis dokumen, pengayaan tujuan dan antrean keluaran lokal.
- [x] Uji PDF digital dengan gambar berteks, rotasi 90 derajat, latar datar dan model tidak tersedia. Hasil gabungan memerlukan tinjauan sampai dikalibrasi.
- [x] Uji dokumen sintetis tiga halaman melalui peramban. Periksa jalur teks, pindai dan gabungan, tinjauan, persetujuan dan tujuan. [Tampilan hasil](workflow/agentic-ocr.png) menggunakan data uji.
- [x] Tahan ekspor dan keluaran lama setelah koreksi, penolakan atau penggantian versi. Periksa konflik revisi aturan saat dua tab menyimpan pengaturan.
- [x] Verifikasi layanan Linux AMD64 pada port 8787, akses langsung tanpa formulir dan mode pendamping. Uji API serta worker Linux ARM64 di emulasi Docker dengan database uji terpisah. PDF digital dan PNG sintetis di ARM64 mencapai `ready` dengan jalur baca yang sesuai.
- [x] Periksa indeks terbaru berisi 237 berkas dan 720 hubungan, buka lima diagram historis secara luring dan validasi build ulang ZIP.
- [ ] Ukur akurasi pada sampel operasional berlabel independen per jenis, mutu dan jalur halaman, termasuk halaman campuran. Catat kehilangan nilai wajib, salah lolos, beban tinjauan serta p95 waktu baca.
- [ ] Sebelum akses bersama, ganti sesi operator lokal dengan identitas individu dan pisahkan kewenangan pengelola aturan, pemeriksa dan penerima.

Rangkaian CPU terbaru menghasilkan 218 tes lulus. Satu tes benchmark tersendat karena `dataset/messy/manifest_messy.json` belum tersedia. Dua tes dilewati karena prasyarat baseline dan OCRia. Uji paritas GPU dikecualikan. Pengujian sintetis memeriksa fungsi dan status. Ketepatan ekstraksi data operasional belum diukur.

## Studio alur dan Docker sebelum integrasi agen pada 16 Desember 2026

- [x] Petakan kode aplikasi melalui lima diagram Archify dan [indeks interaktif per berkas](workflow/index.html).
- [x] Pisahkan simulasi kanvas dari sepuluh tahap aktual dan dari keputusan rilis ambang.
- [x] Uji drag-and-drop, undo/redo, hubungan wajib, penyimpanan lokal, mode gelap dan layar ponsel di browser.
- [x] Revisi presentasi V.3 dan periksa 32 halaman PDF beserta tautan pendamping.
- [x] Jalankan [Compose CPU](workflow/README.md) di Docker Desktop Windows dengan kontainer Linux AMD64. Uji PDF digital, gambar sintetis, pemuatan ulang data dan kelima halaman aplikasi.
- [x] Bangun image Linux ARM64, lalu uji API dan worker di bawah emulasi dengan PostgreSQL uji terpisah. PDF memakai teks digital dan PNG menjalankan OCR. Kedua berkas sintetis mencapai status `ready` pada kedua arsitektur.
- [x] Periksa 223 tampilan berkas dan 660 hubungan pada indeks, buka kelima diagram secara luring dan validasi build dari hasil ekstraksi `dist/docintel-local.zip`.
- [ ] Uji pada host macOS dan Linux fisik, serta pada sampel operasional berlabel yang disetujui.
- [ ] Ulangi pengujian kumpulan benchmark setelah manifest `dataset/messy/manifest_messy.json` tersedia.

Hasil pytest lokal pada CPU dengan ONNX Runtime 1.22.1 dan tiga model PP-OCRv5 mobile terverifikasi mencatat 207 lulus, satu gagal karena manifest tersebut tidak ada, dua dilewati karena prasyarat baseline dan OCRia belum tersedia, serta satu uji paritas GPU dikecualikan. Uji integrasi Docker memeriksa jalur pemrosesan dan status. Akurasi dokumen operasional masih memerlukan label independen.

## Evaluasi OCR adaptif pada 16 Desember 2026

[Laporan dan hasil pengujian](agentic-ocr/README.md) melengkapi fase awal di bawah. Dukungan pindai pada lingkungan ini masih terbatas oleh ketersediaan bobot dan manifest.

- [x] Audit ulang jalur awal, keputusan arsitektur dan pembanding E0.
- [x] Graf lokal dengan anggaran, refleksi kemampuan dan riwayat, pengujian penghentian, pembatalan serta pemulihan NIK menggunakan pembaca tiruan.
- [x] Pengamatan Indonesia, Inggris, campuran dan tidak diketahui serta normalisasi dengan acuan sintetis.
- [x] Migrasi maju, RLS, bukti terenkripsi, perlindungan mode pembanding dan pengujian API di PostgreSQL sementara.
- [x] Panel detail, tinjauan dan pemantauan dengan verifikasi build terpisah.
- [x] Umpan balik pertama per kolom, pemisahan grup dan perbandingan kalibrasi pada data uji.
- [x] Ablasi E0 sampai E5 untuk 60 PDF digital sintetis.
- [ ] Uji keenam regresi tertahan dengan bobot dan manifest resmi. Ukur dampak pemulihan pada pindai berlabel dan perangkat sasaran.
- [ ] Verifikasi alur petugas di browser, pembatasan sumber daya, rotasi kunci dan kebijakan retensi.
- [ ] Evaluasi terpisah strategi terlatih, kalibrasi produksi, manfaat pengulangan dan VLM dengan persetujuan versi sebelum E6 dan E7.

Acuan: prompt induk IDP dan [analisis kesenjangan](architecture-gap-analysis.md). Setiap fase ditutup dengan tes yang lulus. Kotak yang dicentang berarti sudah dikerjakan dan diuji; tanggal di sebelahnya adalah tanggal selesai.

## Fase 1: Penilaian repo dan pemangkasan ruang lingkup

- [x] Inventaris repo per berkas (hapus / ubah / tetap) - 27 Nov 2026
- [x] Verifikasi model, lisensi, dan API dari sumber resmi: [research-references.md](research-references.md) - 27 Nov 2026
- [x] Analisis kesenjangan dan ADR 0001 sampai 0006 - 27 Nov 2026
- [x] Cadangkan kode, dokumen, dan diff yang belum di-commit ke `storage/backup-sebelum-rombak-2026-11-27/` - 27 Nov 2026
- [x] Hapus modul, rute, tes, halaman web, dan skrip chatbot/RAG/embedding (13 modul `app/`, 3 rute, 3 skrip, 11 berkas tes, 3 halaman web) - 27 Nov 2026
- [x] Potong bagian RAG dari berkas campuran (ingest, API, launcher, demo, web, skrip evaluasi, laporan) - 27 Nov 2026
- [x] Migrasi `0009`: hapus `document_chunks`, `rag_feedback*`, `eval_runs`, ekstensi `vector` - 27 Nov 2026
- [x] Hapus dependensi `pgvector`, `sentence-transformers`, `langchain-*`, `ragas` dari `pyproject.toml` - 27 Nov 2026
- [x] Pengaturan sistem: pilihan model penjawab diganti pilihan perangkat baca (CPU/GPU) - 27 Nov 2026
- [x] Halaman yang kehabisan memori kartu grafis dibaca ulang di CPU, tidak gagal - 27 Nov 2026
- [x] `AGENTS.md`, `CLAUDE.md`, README, arsitektur, keamanan, panduan Swagger, DESIGN diperbarui - 27 Nov 2026
- [x] Tes: 132 tes, 131 lulus. Satu gagal karena folder `swagger_portal` terhapus dari luar sesi ini (aset halaman Swagger); belum dipulihkan menunggu konfirmasi - 27 Nov 2026
- [x] Sisa tanya jawab dibersihkan: setelan model penjawab, pencarian, dan Langfuse di `app/config.py` dan `.env.example`; tes chat lama; log latih E5 (`checkpoints/`); hasil ukur RAG; dokumen dan diagram arsitektur chat; bagian chat di `hasil-pengukuran.md`, panduan demo, dan laporan LaTeX; basis data baru tidak lagi butuh pgvector (`0001` tidak membuat ekstensi `vector`, Docker memakai `postgres:16`) - 1 Des 2026
- [ ] Hapus berkas model yang tidak dipakai lagi dari disk (`models/multilingual-e5-small`, `models/llm/*.gguf`) setelah dikonfirmasi pemilik

## Fase 2: Irisan vertikal ujung ke ujung

- [x] Representasi kanonik `canon-1` (Pydantic) dan builder (`app/canonical/`) - 1 Des 2026
- [ ] Penyimpanan representasi kanonik `canon-1` per versi dokumen di PostgreSQL
- [ ] Ekstraksi generik untuk dokumen tak dikenal: pasangan label-nilai, identitas (NIK, NPWP, nomor), tanggal, jumlah uang (Decimal), dengan bukti
- [x] Tabel dari pindaian: deteksi struktur baris/kolom kombinatorial dari kotak OCR (`app/canonical/tables.py`) - 1 Des 2026
- [ ] Tabel database `extracted_tables` dan penulisan otomatis saat ingest
- [ ] Ekspor JSON, CSV, XLSX per dokumen dan per kumpulan (`POST /documents/{id}/export`, unduh dari web)
- [ ] `GET /documents/{id}/extraction`, `/classification`, `/validation`, `/pages`

## Fase 3: Adaptor baca tambahan

- [x] PP-OCRv5 dan PP-OCRv6 small/medium, ONNX Runtime CPU - 26 Nov 2026
- [x] OCR di GPU lewat ONNX Runtime CUDA (`OCR_DEVICE=gpu`) - 27 Nov 2026
- [x] Adaptor pembanding `OCRia-nano-1` (LlamaIndex 8,1M param, ONNX Runtime native di `app/ocria_nano.py`) + benchmark 60 dokumen dan `raw_data_sample_1` - 1 Des 2026
- [x] Adaptor PaddleOCR-VL (1.5 dan 1.6 GGUF) lewat `llama-server` di `app/vlm_adapter.py`, termasuk mode `OCR:`, `Table Recognition:` (parser OTSL/HTML/Markdown ke `canon-1`), dan deteksi pengulangan - 1 Des 2026
- [ ] Adaptor Docling untuk PDF digital dan Office
- [x] Registri model di kode (`app/model_registry.py`) dengan checksum SHA-256, lisensi, perangkat, presisi: [model-registry.md](model-registry.md) - 1 Des 2026

## Fase 4: Pra-proses adaptif dan rute halaman

- [x] Metrik kualitas per halaman (`app/page_quality.py`, tercatat pada `PageInspectionResult`) - 1 Des 2026
- [ ] Penyimpanan persisten `page_quality_metrics` ke PostgreSQL
- [x] Pra-proses adaptif hanya bila metrik memintanya; validasi homografi well-posed, deskew Huber IRLS, dan matriks koordinat 3x3 disimpan di `PreprocessResult` - 1 Des 2026
- [ ] PP-LCNet doc_ori untuk halaman terbalik 180 derajat; UVDoc hanya untuk halaman melengkung
- [ ] Mesin rute per halaman dengan alasan tercatat dan batas percobaan ulang
- [x] Profil perangkat keras dari deteksi (`app.model_registry.detect_hardware_profile`) - 1 Des 2026

## Fase 5: Klasifikasi, pemisahan, dokumen tak dikenal

- [ ] Taksonomi dari konfigurasi, kelas "Unknown" eksplisit
- [x] Segmen dokumen di dalam satu PDF (batas dokumen). Dipakai dokumen anak, bukan tabel `document_segments`, agar tinjauan dan ekspor tidak berubah.
- [x] Registri kolom versi pertama untuk KTP, KK beserta anggota, NPWP, sertifikat dan dokumen umum. Lihat [kontrak PostgreSQL](qwen-vl.md).
- [x] Qwen3-VL-4B-Instruct lokal dengan JSON Schema, bukti per isian, persetujuan versi dan uji sintetis di Docker CPU.
- [ ] Skema khusus faktur, rekening koran dan jenis tambahan beserta uji pada dokumen berlabel independen.

## Fase 6: Verifikasi bukti dan tinjauan

- [ ] Validasi Pydantic, aturan bisnis yang bisa dikonfigurasi, rekonsiliasi jumlah dengan `Decimal`
- [ ] Pembaca kedua untuk nilai kritis
- [ ] Status dokumen APPROVED / PARTIAL_SUCCESS; API `reviews`

## Fase 7: Pekerjaan, penyimpanan, pengerasan API

- [ ] Mesin status eksplisit, backoff, ambil-ulang pekerjaan macet, cancel, dead-letter (ADR 0002)
- [ ] Unggah massal, ID batch, kunci idempotensi, TIFF/BMP, PDF berpassword
- [ ] `/health/live`, `/health/ready`, `/metrics`

## Fase 8: Aplikasi web

- [ ] Ringkasan, unggah massal, antrean, ekspor, tabel yang bisa diedit, skema, model, benchmark, audit

## Fase 9: Benchmark dan optimasi

- [x] Benchmark baca per jumlah sampel, CPU dan GPU, 60 dokumen berkunci jawaban - 27 Nov 2026
- [ ] Matriks EXP-01 sampai EXP-10 pada sampel yang sama, CER/WER, TEDS
- [ ] Sekitar 300 dokumen dasar sintetis dengan varian kerusakan terpisah

## Fase 10: Keamanan, penerapan, dokumentasi

- [ ] Uji luring penuh dengan jaringan keluar dimatikan
- [ ] Uji injeksi prompt dari isi dokumen
- [ ] Dokumen desain sistem dan laporan ilmiah LaTeX

## Batasan dan asumsi yang diketahui

- Kartu acuan 4 GB; lihat ADR 0005.
- Pindaian asli (`dataset/raw_google`, `dataset/raw_data_sample_1`) tidak punya kunci jawaban dan berisi data pribadi; hanya hitungan dan waktu yang boleh disimpan.
