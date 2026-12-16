# Desain teknis dan operasi

[Ringkasan dan keputusan](README.md) · [Metode pengukuran](testing-report.md)

## Komponen dan batas tanggung jawab

```mermaid
flowchart LR
  subgraph Lokal["Mesin lokal, koneksi loopback"]
    U[React dan TypeScript] --> A[FastAPI dan autentikasi]
    A --> P[(PostgreSQL dengan RLS)]
    A --> S[(Penyimpanan Fernet)]
    P --> W[Worker ingest]
    S --> W
    W --> B[Inspeksi PDF atau OCR dan ekstraksi]
    B --> D{Fitur aktif}
    D -->|Tidak| V[Publikasi versi]
    D -->|Ya| G[LangGraph]
    G --> T[Alat lokal yang tersedia]
    T -.-> X[VLM lokal opsional]
    G --> V
    V --> P
    P --> L[Evaluasi luring per tenant]
  end
```

Aplikasi dan worker menggunakan PostgreSQL yang sama. Antrean memegang identitas pekerjaan, kepemilikan dan jumlah percobaan. Satu pekerja mengambil baris dengan `FOR UPDATE SKIP LOCKED`. Tidak ada layanan antrean, penyimpanan vektor atau layanan AI jarak jauh yang ditambahkan. Pengolahan lama tetap bertanggung jawab atas pembacaan pertama, pemilihan teks digital menurut kualitas setiap halaman, perbaikan perspektif dan orientasi, ekstraksi spesifik serta pembuatan bukti.

## Alur dan isolasi keadaan

```mermaid
stateDiagram-v2
    [*] --> initialize
    initialize --> observe
    observe --> diagnose
    diagnose --> capability_reflection
    capability_reflection --> memory_reflection
    memory_reflection --> plan
    plan --> execute
    execute --> evaluate
    evaluate --> adapt : masih layak
    adapt --> observe
    evaluate --> accept : semua syarat terpenuhi
    evaluate --> human_review : risiko atau batas tercapai
    evaluate --> incomplete : waktu habis atau sumber tidak lengkap
    evaluate --> cancelled : dibatalkan
    evaluate --> failed : kegagalan graf ditangani worker
    accept --> [*]
    human_review --> [*]
    incomplete --> [*]
    cancelled --> [*]
    failed --> [*]
```

`app/agentic/graph.py` menggunakan [StateGraph dan konteks runtime](https://docs.langchain.com/oss/python/langgraph/graph-api). Hanya topologi graf yang disimpan di memori bersama. `DocumentAgentState` menggunakan kontrak Pydantic yang menolak atribut tambahan. `PageObservation` merekam jenis halaman dan dokumen, bahasa, ukuran, mesin, kualitas teks, kontras, ketajaman, tinta, rotasi, kemiringan, perspektif, tabel yang tersedia, jumlah kata dan waktu. Metrik yang tidak dihasilkan pembaca dapat kosong. `FinalDecision` memisahkan alasan berhenti, validasi, jumlah nilai dan status.

`Workspace` untuk satu eksekusi memegang halaman, gambar, keluaran OCR, dan `ProtectedCandidate`. Data ini tetap di luar keadaan yang diserialisasi. `tracing_context(enabled=False)`, daftar callback kosong dan `checkpointer=False` mencegah pengiriman jejak dan penyimpanan checkpoint graf. Lihat [pengaturan tracing](https://docs.langchain.com/langsmith/trace-without-env-vars). Batasi jaringan juga di tingkat sistem operasi. Isi dokumen tidak dapat memilih fungsi, alamat jaringan, atau parameter model.

```mermaid
sequenceDiagram
    participant U as Petugas
    participant A as API
    participant P as PostgreSQL
    participant W as Worker
    participant G as Graf lokal
    U->>A: Unggah
    A->>P: Versi dan pekerjaan
    W->>P: Ambil pekerjaan
    loop Halaman
      W->>P: Periksa pembatalan dan checkpoint
      W->>W: Baca halaman dan simpan bukti terenkripsi
    end
    W->>W: Ekstraksi awal
    opt Mode pembanding, pendamping atau aktif
      W->>G: Objek privat dan metadata
      G->>P: Periksa status pekerjaan
      G-->>W: Keputusan dan kandidat terpisah
    end
    W->>P: Kunci pekerjaan, dokumen dan versi
    alt Batal, versi usang atau telah diterbitkan
      W-->>P: Jangan terbitkan ulang
    else Versi masih berlaku
      W->>P: Publikasi dan ringkasan dalam satu transaksi
      U->>A: Periksa bukti dan koreksi
      A->>P: Simpan pelaku, riwayat dan label yang memenuhi syarat
    end
```

Jika pekerja mengulang pekerjaan, ia memuat halaman yang sudah selesai dari checkpoint terenkripsi. Matriks transformasi dan ukuran ikut disimpan. Mode pendamping dan aktif dapat merender ulang halaman tersimpan yang memiliki transformasi jika ukurannya cocok. Pekerjaan graf sebelum transaksi dapat dijalankan lagi. Tidak ada pemulihan pada setiap simpul. Pembatalan diperiksa antartahap dan saat publikasi. Panggilan native yang sedang berjalan bisa tetap menyelesaikan komputasi.

## Pemilihan tindakan

**Capability Reflection.** `tools.capabilities` memeriksa kecocokan mesin Paddle, berkas backend, perangkat dan cakupan digit di kamus pengenal. Daftar bahasa kosong pada alat numerik berarti hanya cakupan digit yang diperiksa. Dukungan alfabet tidak membuktikan mutu OCR satu bahasa. Periksa [cakupan model PaddleOCR](https://www.paddleocr.ai/latest/en/version3.x/algorithm/PP-OCRv5/PP-OCRv5_multi_languages.html) dan artefak lokal saat menambah bahasa. Tindakan memerlukan halaman KTP hasil pindai, gambar tersedia, koordinat di dalam halaman dan RSS proses di bawah batas worker. Pemeriksaan terakhir dijalankan juga pada eksperimen yang menonaktifkan penyaringan awal.

**Memory Reflection.** `policy.reflect` membandingkan sidik SHA-256 dari tenant, dokumen, versi, pipeline, kebijakan, halaman, nama kolom, tindakan, mesin, perangkat dan revisi pembaca. Sidik ini tidak dihitung dari nilai pribadi. Riwayat menyimpan hasil, durasi dan perubahan status kandidat. Hanya gangguan sementara yang dapat mengulang sidik yang sama dalam sisa anggaran. Riwayat jangka panjang berupa agregat terpisah per tenant. Tidak ada pencarian isi dokumen lain untuk mengisi nilai.

**Kebijakan awal.** `policy.plans` mengurutkan tindakan dengan skor preferensi dikurangi bobot komputasi dikali upaya dan bobot risiko dikali risiko. Preferensi 1 untuk kontras pada halaman berkualitas kontras rendah, atau potongan biasa pada halaman lainnya. Tindakan lain bernilai 0. Pasangan upaya dan risiko untuk potongan biasa, kontras, halaman biner dan pembaca visual masing-masing adalah (0,1 dan 0,1), (0,2 dan 0,2), (1 dan 0,4), (1 dan 1). Bobot awal komputasi 0,25 dan risiko 0,5. Semua merupakan prioritas heuristik. Durasi diukur, belum diprediksi. Kualitas langkah bernilai 1 jika tersedia kandidat yang lolos pemeriksaan dan 0 jika tidak. Angka tersebut tidak menyatakan probabilitas kebenaran.

| Batas bawaan | Arti |
| --- | --- |
| 3 putaran, 12 tindakan per halaman, 24 per dokumen | Batas terkecil yang relevan menghentikan pengulangan. Satu tindakan per putaran. |
| 2 pembacaan wilayah per kolom | Percobaan pada NIK yang dicatat ekstraktor awal ikut mengurangi sisa anggaran. |
| 1 alternatif halaman, maksimum 1 pemeriksaan visual | Alternatif menggunakan Otsu dan mesin yang sama tanpa pengulangan bersarang. Potongan dan alternatif tercatat terpisah. |
| 2 putaran tanpa perbaikan | Hentikan saat stagnan. Konflik, kandidat yang perlu verifikasi, pembatalan atau ketiadaan tindakan aman dapat menghentikan lebih awal. |
| 60 detik per halaman dan 180 detik per dokumen | Anggaran fase adaptif setelah ekstraksi awal. Batas worker untuk pembacaan awal terpisah. Tidak ada jaminan penghentian paksa operasi native atau kueri basis data yang macet. |

Satu slot thread membatasi percobaan tambahan yang masih berjalan per proses. Jika pembacaan melewati batas waktu, hasil terlambat tidak dipublikasikan. Tidak ada pergantian mesin global di tengah pekerjaan. VLM hanya tersedia jika diaktifkan dengan port khusus dan berkas PaddleOCR-VL-1.6 lokal. Permintaan potongan menuju loopback tanpa proxy atau pengalihan. Daftar kemampuan memeriksa berkas, belum memverifikasi identitas server, kesehatan, lisensi operasional atau memori bebas server. Keluaran generatif tidak disimpan sebagai NIK. Layanan tidak dinyalakan oleh graf.

## Bahasa, bukti dan tinjauan

- `language.py` mendeteksi `id` atau `en` berdasarkan sekurangnya tiga petunjuk kata berbeda, `mixed` jika keduanya terpenuhi, serta `unknown` bila bukti kurang. Dokumen dapat campuran karena halaman berbeda. Label memiliki kamus sendiri dan tidak memaksa bahasa antarmuka.
- Registri alias `id-en-1` memisahkan NIK, nomor paspor, NPWP, nomor pajak internasional dan nomor rekening. Pencocokan mendekati hanya berlaku pada label nonidentitas tertentu dengan jarak satu edit dan satu tujuan. Kandidat demikian perlu konfirmasi.
- `normalization.py` menjaga nol di depan dan mata uang. Tanggal bulan tertulis diterjemahkan ke ISO. Tanggal numerik yang bisa dibaca dalam dua urutan tetap kosong kecuali aturan lokal eksplisit tersedia. Angka finansial memakai Decimal, aturan pemisah dan tanda negatif. Satuan fisik pada label jumlah dipertahankan. Kandidat menyimpan nilai asli dan hasil normalisasi terpisah. Status ambigu menyertai hasil kosong.
- Deteksi label dan pemetaan lokasi bersifat konservatif. Bila baris yang cocok tidak unik, koordinat dibiarkan kosong. Potongan pemulihan memuat wilayah halaman dan, jika tersedia, hasil proyeksi balik dengan invers matriks. Koordinat PDF digital memakai satuan halaman PDF. Hasil pindai memakai piksel gambar yang diproses.
- KTP memerlukan 16 digit ASCII, hari dan bulan yang mungkin serta kecocokan tanggal lahir pada halaman yang sama bila tersedia. Pemeriksaan ini tidak membuktikan keabsahan identitas. Dua halaman KTP tidak saling mengisi. Untuk alternatif halaman, area irisan minimal setengah luas kotak terbesar. NIK hasil pemulihan hanya saran. Petugas harus memeriksa sumber sebelum menyimpan draf.
- KK mempertahankan asosiasi nama, NIK dan tanggal pada baris yang sama. Baris tidak lengkap, identitas berulang, atau karakter yang dikonversi menjadi digit memerlukan tinjauan. NPWP memakai aturan awal dan pemeriksaan nama wajib pajak. Sertifikat memakai registri awal. Jenis umum tetap memiliki informasi generik dengan status pemeriksaan skema. Dukungan penuh paspor, faktur, rekening koran dan tabel kompleks belum tersedia.
- Pada `shadow` status dan nilai awal dipertahankan. Kegagalan menyimpan ringkasan ditangani dalam savepoint. Pada `assisted` petugas memperoleh saran. Pada `assisted` dan `active` kegagalan pembacaan, konversi karakter yang tidak dapat dibuktikan dan konflik pembacaan identitas dapat menahan dokumen. Nilai identitas hasil substitusi huruf dibersihkan menjadi `null`. Pada `active` aturan tambahan juga dapat menahan dokumen yang lolos tahap awal. Tidak ada pelonggaran otomatis.
- Penandaan ditolak, tidak terbaca atau perlu salinan baru berlaku pada versi tersebut dan menahan status meskipun klasifikasi diperbarui. Gunakan versi pengganti untuk tindak lanjut. Penandaan ini tidak mengirim pesan keluar dan tidak melatih model.

## Penyimpanan dan akses

```mermaid
erDiagram
    DOCUMENTS ||--o{ DOCUMENT_VERSIONS : mempunyai
    DOCUMENT_VERSIONS ||--o| AGENT_RUNS : menghasilkan
    DOCUMENT_VERSIONS ||--o{ DOCUMENT_PAGES : mempunyai
    DOCUMENT_VERSIONS ||--o{ EXTRACTED_FIELDS : menghasilkan
    DOCUMENT_VERSIONS ||--o{ KK_MEMBERS : menghasilkan
    DOCUMENTS ||--o{ REVIEW_HISTORY : mencatat
    DOCUMENTS ||--o{ TRAINING_LABELS : melabeli
    AGENT_RUNS {
        text id PK
        text tenant_id FK
        text document_id FK
        text version_id UK
        jsonb summary
        bytea encrypted_candidates
        timestamptz created_at
    }
```

Kunci asing gabungan menjaga tenant, dokumen dan versi tetap konsisten. Hanya worker boleh menambah rekaman. Pengguna aplikasi membaca versi aktif sesuai RLS dokumen. Metadata tidak memuat teks OCR, perintah model atau gambar. Bukti kandidat disegel dengan Fernet dan diperiksa terhadap ID proses setelah dibuka. Mode pembanding tidak menyimpan kandidat. Penghapusan versi oleh mekanisme retensi yang berwenang ikut menghapus rekaman graf. Belum ada masa simpan otomatis baru. Terapkan kebijakan retensi organisasi, termasuk cadangan, sebelum penggunaan riil. Kolom bisnis lama seperti nilai ekstraksi dan cuplikan tetap memakai struktur lama. RLS tidak mengenkripsi seluruh basis data. Perlindungan volume, cadangan, kunci dan hak operator tetap diperlukan.

## Kontrak HTTP

Semua rute di bawah memakai awalan `/api/v1`, autentikasi dan `Cache-Control: no-store`. Akses tanpa autentikasi ditolak dengan 401, izin kurang dengan 403 dan sumber tidak terlihat dengan 404. Konflik status pekerjaan atau versi menggunakan 409. Masukan tidak sah menggunakan 422. Respons 200 dapat memuat keputusan perlu tinjauan.

| Metode dan rute | Izin dan hasil |
| --- | --- |
| `GET /documents/{id}/agent-runs` | `doc:read`. Daftar kosong jika belum ada proses. Versi aktif memuat status, pengamatan, langkah, durasi, kebijakan, alasan dan keputusan petugas. |
| `GET /agent-runs/{id}/candidates` | `doc:read`, `doc:review`, `pii:read_sensitive`, `pii:read_unmasked` dan `confidential:read` sekaligus. Nilai terlindungi dibuka atas permintaan. Akses dicatat. |
| `POST /agent-runs/{id}/review` | `doc:review`. Properti `action` menerima `reject`, `unreadable` atau `request_copy`. |
| `GET /agent-capabilities` | `doc:read`. Mode, konfigurasi kebijakan dan ketersediaan alat. |
| `GET /learning/strategy-performance` | `doc:review`. Distribusi mesin, bahasa, tindakan, tinjauan dan p95 untuk versi aktif yang terlihat. |
| `GET /learning/calibration` | `doc:review`. Cakupan label pertama dan proporsi koreksi hasil otomatis pada sampel audit. |
| `POST /jobs/{id}/cancel` | `doc:upload` dan pemilik. Fitur harus diaktifkan. Pekerjaan belum diterbitkan dapat dibatalkan. |

Koreksi dan konfirmasi tetap memakai `PATCH /documents/{id}/review`. Gunakan bukti halaman dan area yang ada. Penyalinan kandidat ke draf tidak mengirim persetujuan.

## Pembelajaran dan persetujuan

```mermaid
flowchart LR
    A[Verifikasi petugas] --> B[Riwayat dan label pertama]
    B --> C[Pemetaan dokumen asal]
    C --> D[Pemisahan grup per tenant]
    D --> E[Pelatihan luring]
    D --> F[Validasi audit]
    E --> F
    F --> G[Uji audit terpisah]
    G -.-> H[Persetujuan model]
    H -.-> I[Pembanding dan evaluasi dampak]
    I -.-> J[Promosi atau pemulihan versi]
```

`verified_fields` memerlukan pemetaan lengkap ID dokumen ke grup asal yang disediakan pengelola data. Tanpa grup asal, observasi tidak digunakan. Jika satu varian yang terpetakan termasuk `golden_holdout` lama, seluruh grup tersebut disisihkan dari pengembangan kalibrasi, termasuk validasi dan uji internal. Kueri menggunakan sesi tenant yang berwenang sehingga pengelola harus memastikan semua varian grup terlihat. Hanya verifikasi pertama untuk kolom aktif yang memenuhi syarat dari mesin Paddle yang dikenal. Gunakan skor sebelum tinjauan, indikator perubahan dan asal audit. Jangan gunakan nilai yang dikoreksi, skor sesudah pemeriksaan atau durasi akhir sebagai fitur awal. Pengelompokan hash tenant dan grup asal membagi sisa data menjadi sekitar 60% pelatihan, 20% validasi, dan 20% uji internal.

`evaluate_calibration` menolak pencampuran tenant dan mesin. Minimal bawaan 30 grup per bagian dan kedua kelas pada pelatihan merupakan pengaman pengembangan. Pengujian memerlukan audit independen, dengan pemeriksaan keterwakilan oleh pengelola. Regresi logistik dan regresi isotonik dibandingkan menurut Brier validasi. Model terpilih diukur pada bagian uji. Fungsi mengembalikan Brier, ECE, dan kelompok reliabilitas dengan rata-rata prediksi, ketepatan aktual serta tingkat kesalahan. Tidak ada berkas model yang diaktifkan dari hasil ini.

Status `insufficient_data` menahan pelatihan. Persetujuan dan promosi yang digambar garis putus-putus masih memerlukan integrasi untuk kebijakan adaptif. Registri dan persetujuan ambang lama tetap terpisah. Percobaan yang menghasilkan kandidat mengukur kelayakan format. Untuk melatih pemilih strategi, manfaat pengulangan atau risiko tinjauan, perlukan label berpasangan yang diverifikasi atas tindakan yang benar-benar dijalankan. Pengoptimalan parameter dan E6/E7 menunggu data, registrasi versi fitur serta model, pengujian pembanding, persetujuan manusia dan verifikasi pemulihan. Sakelar kebijakan terlatih saja tidak dapat mengubah aturan.
