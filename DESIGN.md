# DESIGN.md: Sistem Desain Visual DocIntel Lokal

## Identitas & Design Read

Reading this as: aplikasi web operasional dokumen rahasia dan evaluasi kapasitas AI untuk direksi perbankan ekspor-impor serta engineer infrastruktur, bergaya editorial perbankan korporat, dial `ENERGY 2 / RHYTHM 2 / MOTION 1`.

Dial: `ENERGY 2 / RHYTHM 2 / MOTION 1`

## Alasan Satu Kalimat per Keputusan Utama (R-31)

- **Palet warna**: Permukaan kertas hangat (`#F7F6F2`) meredam silau proyektor ruang rapat saat membaca tabel padat, biru tua institusional (`#0F2942`) menetapkan otoritas navigasi dan tindakan primer, sementara aksen tembaga (`#9A4406` pada terang, `#F59E0B` pada gelap) dipakai khusus untuk sinyal yang menuntut keputusan manusia (`perlu_verifikasi`, penanda `DATA DEMO`, dan batas kapasitas).
- **Tema terang dan gelap**: Tema terang menjadi bawaan presentasi bisnis di hadapan klien perbankan, sedangkan toggle tema gelap penuh mendukung sesi inspeksi crop OCR dan tabel benchmark berdurasi panjang.
- **Tipografi**: Rumpun sans sistem humanis (`"Segoe UI", system-ui, -apple-system, sans-serif`) menjamin keterbacaan teks bahasa Indonesia secara 100% lokal tanpa unduhan font eksternal, dipasangkan dengan monospace (`"Consolas", ui-monospace, monospace`) berfitur `tabular-nums` khusus angka latensi, token, `run_id`, dan NIK tersamar.
- **Tata letak dan ritme (`RHYTHM 2`)**: Komposisi tiap layar dibentuk oleh keputusan utamanya (panel antrean + meja verifikasi di Dokumen, percakapan + laci bukti di Chat, matriks berdampingan di Evaluasi, serta penyaring tabel + kalkulator dua kolom di Sizing) sehingga tidak mengulang kartu seragam.
- **Spasi dan radius**: Skala spasi kelipatan `4px` memadatkan baris data tanpa mengorbankan target sentuh `44 x 44 px`, sedangkan radius dibedakan secara fungsional (`8px` untuk panel kontainer, `6px` untuk kontrol input/tombol, `4px` untuk lencana status teknis, tanpa bentuk pil seragam).
- **Halaman Chat**: Atas permintaan pemilik produk, Chat memakai gelembung percakapan (pertanyaan di kanan, jawaban di kiri) dan komposer mengambang berbentuk pil di bawah, sehingga radius besar (`22px` sampai `26px`) hanya berlaku di halaman ini. Avatar berupa inisial teks (`A` untuk Anda, `D` untuk DocIntel), bukan foto. Kutipan tampil sebagai chip di dalam gelembung jawaban. Berkas yang diunggah lewat tombol `+` tampil sebagai kartu bergaris putus di sisi pengguna, dan angka kinerja memakai chip kecil bermonospace agar mudah dibandingkan antarjawaban.
- **Gerak (`MOTION 1`)**: Transisi dibatasi pada perubahan fokus/hover (`120ms`) dan indikator progres unggah/streaming nyata, serta berhenti penuh saat `prefers-reduced-motion: reduce` aktif.
- **Aset visual dan ikon (R-04, R-23)**: Identitas memakai wordmark teks murni `DocIntel Lokal` tanpa logo atau foto profil rekaan, dan ikon SVG garis geometris hanya dipakai bila memperjelas fungsi kontrol dengan teks pendamping yang terlihat.

## Pasangan Kontras Terverifikasi WCAG AA

### Mode Terang

- Teks utama `#14202E` di atas latar halaman `#F7F6F2`: `15.9:1` (Lulus AA normal & besar)
- Teks utama `#14202E` di atas panel `#FFFFFF`: `16.6:1` (Lulus AA)
- Teks sekunder `#425265` di atas `#F7F6F2`: `7.3:1` (Lulus AA)
- Tombol primer `#0F2942` dengan teks `#FFFFFF`: `14.1:1` (Lulus AA)
- Lencana aksen perhatian `#9A4406` dengan teks `#FFFFFF`: `5.6:1` (Lulus AA)
- Lencana terukur `#14532D` di atas `#ECFDF5`: `8.4:1` (Lulus AA)
- Pesan galat `#991B1B` di atas `#FEF2F2`: `7.5:1` (Lulus AA)

### Mode Gelap

- Teks utama `#EDF2F7` di atas latar halaman `#0D1520`: `15.2:1` (Lulus AA)
- Teks utama `#EDF2F7` di atas panel `#152232`: `13.1:1` (Lulus AA)
- Teks sekunder `#A3B4C6` di atas `#152232`: `6.7:1` (Lulus AA)
- Tombol primer `#2563EB` dengan teks `#FFFFFF`: `5.1:1` (Lulus AA)
- Lencana aksen perhatian `#F59E0B` dengan teks `#14202E`: `9.4:1` (Lulus AA)
- Lencana terukur `#86EFAC` di atas `#0F291E`: `9.8:1` (Lulus AA)
- Pesan galat `#FCA5A5` di atas `#351317`: `7.4:1` (Lulus AA)
