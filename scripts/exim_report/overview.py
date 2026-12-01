"""Sections that frame the report: summary, documents processed, hardware, security, limits, pilot."""

from __future__ import annotations

from scripts.exim_report.data import HOST, REPORT_DATE
from scripts.exim_report.latex import num, pct, tex
from scripts.exim_report.runtime import fastest_application_run


def section_summary(cert: dict | None, base: dict | None, real: dict | None, reading: dict | None) -> str:
    rows = []
    if base:
        k = base["ktp_30"]
        rows.append(("KTP (30 gambar)", f"NIK tepat {pct(k['nik_exact_match'], 1)}, tanggal lahir tepat {pct(k['tanggal_lahir_exact_match'], 1)}; setiap NIK yang diterima otomatis benar"))
        kk = base["kk_f109_10"]
        rows.append(("Kartu Keluarga (10 keluarga)", f"{kk['extracted_member_rows']} dari {kk['expected_member_rows']} baris anggota terbaca, {kk['row_association_errors']} nama tertukar NIK"))
    if cert:
        d, s = cert["summary"]["digital"], cert["summary"]["scan"]
        rows.append((
            "Sertifikat, 14 jenis",
            f"Berkas digital: {d['benar_otomatis']} dari {d['fields']} field tepat. Pindaian: {s['benar_otomatis'] + s['benar_tapi_review']} dari {s['fields']} tepat, "
            f"{s['salah_lolos']} nilai salah lolos tanpa review",
        ))
    fastest = fastest_application_run(reading)
    if fastest:
        full = fastest["by_sample_size"][-1]
        rows.append((
            f"Kecepatan, {full['documents']} dokumen pindaian",
            f"{num(full['seconds_total'], 1)} detik lewat aplikasi utuh dengan {tex(fastest['model'].split(' + ')[0])} di {tex(fastest['device'])}, "
            f"{num(full['ms_per_document'] / 1000, 2)} detik per dokumen",
        ))
    if real:
        r = real["summary"]
        rows.append(("Pindaian nyata tanpa kunci jawaban", f"{r['files_finished']} dari {r['files']} berkas selesai, semuanya masuk review manusia"))
    body = "\n".join(f"{tex(a)} & {b} \\\\" for a, b in rows)
    return f"""\\section{{Ringkasan}}

DocIntel Lokal membaca dokumen fisik hasil pindai maupun berkas digital dan mengambil data terstruktur darinya di satu mesin tanpa koneksi internet. Laporan ini menjawab tiga pertanyaan: dokumen apa saja yang sudah diproses, seberapa tepat dan cepat hasilnya, dan di perangkat keras apa pengukuran dilakukan.

\\begin{{table}}[H]
\\centering
\\begin{{tabularx}}{{\\textwidth}}{{@{{}}lX@{{}}}}
\\toprule
\\textbf{{Yang diukur}} & \\textbf{{Hasil}} \\\\
\\midrule
{body}
\\bottomrule
\\end{{tabularx}}
\\caption{{Hasil utama. Rincian dan cara ukurnya ada di bagian berikutnya.}}
\\end{{table}}

\\begin{{catatan}}
\\textbf{{Yang perlu dibaca bersama angka di atas.}} Hampir semua dokumen uji adalah data buatan atau templat, bukan dokumen Indonesia Eximbank. Angka ini menunjukkan sistem bekerja dari ujung ke ujung dan di mana titik lemahnya. Angka ini belum menunjukkan ketepatan pada dokumen nasabah yang sebenarnya. Untuk itu diperlukan contoh dokumen nyata beserta kunci jawabannya (Bagian~\\ref{{sec:pilot}}).
\\end{{catatan}}
"""


def section_documents(cert: dict | None, messy: dict | None, real: dict | None, base: dict | None) -> str:
    rows = [
        ("Paket uji 1", "30 KTP, 10 KK, 20 sertifikat templat, 1 PDF standar pelayanan 48 halaman", "61", "Buatan dan templat publik", "Ya"),
    ]
    if messy:
        total = sum(v["documents"] for v in messy["summary"].values())
        rows.append(("Paket uji 2 (berantakan)", "KTP terdistorsi, KK hasil pindai, sertifikat ekspor, bundel campuran, DOCX dan XLSX, memo rahasia tanpa cap", str(total), "Buatan, diturunkan dari paket 1", "Ya"))
    if cert:
        d, s = cert["summary"]["digital"], cert["summary"]["scan"]
        rows.append(("Sertifikat 14 jenis", "Tiap jenis dalam bahasa Indonesia dan Inggris, dua tata letak, versi digital dan versi pindaian", str(d["samples"] + s["samples"]), "Buatan", "Ya"))
    if real:
        r = real["summary"]
        rows.append(("Pindaian nyata", f"KTP, KK, dan NPWP hasil pindai, {r['pages']} halaman, sebagian miring 90 derajat", str(r["files"]), "Pindaian dunia nyata", "Tidak"))
    rows.append(("Korpus skala", "Kebijakan, SOP, perjanjian, dan sertifikat bertema pembiayaan ekspor", "10, 25, 50", "Buatan", "Ya"))
    rows.append(("Dokumen contoh demo", "SOP trade finance dua edisi, kebijakan pembiayaan dua revisi, sertifikat SKA, KTP, KK", "6", "Buatan", "Ya"))
    body = "\n".join(f"{tex(a)} & {tex(b)} & {tex(c)} & {tex(d)} & {tex(e)} \\\\" for a, b, c, d, e in rows)
    return f"""\\section{{Dokumen yang sudah diproses}}

\\begin{{table}}[H]
\\centering
\\small
\\begin{{tabularx}}{{\\textwidth}}{{@{{}}p{{2.9cm}}Xp{{1.3cm}}p{{2.6cm}}p{{1.2cm}}@{{}}}}
\\toprule
\\textbf{{Kelompok}} & \\textbf{{Isi}} & \\textbf{{Jumlah berkas}} & \\textbf{{Asal}} & \\textbf{{Kunci jawaban}} \\\\
\\midrule
{body}
\\bottomrule
\\end{{tabularx}}
\\caption{{Kelompok dokumen uji. ``Kunci jawaban'' berarti nilai yang benar diketahui sehingga ketepatan bisa dihitung.}}
\\end{{table}}

Format berkas yang diterima: PDF berteks, PDF hasil pindai, PNG, JPEG, DOCX, dan XLSX. Berkas Office diubah menjadi PDF berteks saat diunggah. Dokumen yang tidak cocok dengan jenis mana pun tetap disimpan sebagai dokumen umum selama memuat minimal delapan kata yang terbaca, dengan tingkat akses rahasia.

\\subsection{{Jenis dokumen yang dikenali}}

\\begin{{itemize}}
\\item \\textbf{{KTP}}: NIK, nama, tanggal lahir, alamat, dan field lain pada kartu.
\\item \\textbf{{Kartu Keluarga}}: setiap baris anggota sebagai pasangan nama dan NIK.
\\item \\textbf{{Sertifikat}}: 14 jenis dengan daftar field masing-masing (Lampiran~\\ref{{app:skema}}).
\\item \\textbf{{Dokumen umum}}: kebijakan, SOP, perjanjian, memo. Teksnya dibaca dan disimpan; pengambilan pasangan label dan nilai serta tabel sedang dikembangkan.
\\item \\textbf{{Bundel}}: beberapa jenis dalam satu PDF. Setiap halaman dikenali sendiri.
\\end{{itemize}}
"""


def section_hardware(any_versions: dict | None) -> str:
    host_rows = "\n".join(f"{tex(k)} & {tex(v)} \\\\" for k, v in HOST.items())
    versions = (any_versions or {}).get("versions", {})
    python = (any_versions or {}).get("python", "3.10")
    soft = [
        ("Bahasa dan layanan", f"Python {python}, FastAPI, antarmuka web React"),
        ("Basis data", "PostgreSQL 16 dengan Row-Level Security"),
        ("Pembaca gambar (OCR)", f"PP-OCRv5 mobile lewat PaddleOCR {versions.get('paddleocr', '3.7.0')}, PaddlePaddle {versions.get('paddlepaddle', '3.3.1')}"),
        ("Pembaca penglihatan (uji)", "PaddleOCR-VL-1.5, GGUF, dijalankan llama.cpp di kartu grafis"),
        ("Pembaca PDF", f"PyMuPDF {versions.get('pymupdf', '1.28.2')}"),
    ]
    soft_rows = "\n".join(f"{tex(a)} & {tex(b)} \\\\" for a, b in soft)
    return f"""\\section{{Perangkat keras dan perangkat lunak}}
\\label{{sec:hardware}}

Semua pengukuran dilakukan di satu laptop pengembangan. Tidak ada server dan tidak ada layanan awan.

\\begin{{table}}[H]
\\centering
\\begin{{tabularx}}{{\\textwidth}}{{@{{}}p{{4cm}}X@{{}}}}
\\toprule
\\textbf{{Komponen}} & \\textbf{{Spesifikasi}} \\\\
\\midrule
{host_rows}
\\bottomrule
\\end{{tabularx}}
\\caption{{Mesin uji.}}
\\end{{table}}

\\begin{{table}}[H]
\\centering
\\begin{{tabularx}}{{\\textwidth}}{{@{{}}p{{4cm}}Xp{{2.6cm}}@{{}}}}
\\toprule
\\textbf{{Pekerjaan}} & \\textbf{{Dikerjakan oleh}} & \\textbf{{Ukuran model}} \\\\
\\midrule
Membaca gambar dan pindaian & Prosesor (CPU) atau kartu grafis (GPU) & 3 model kecil \\\\
Membaca halaman sulit (uji) & Kartu grafis (GPU), PaddleOCR-VL-1.5 & 1,9 GB \\\\
Menyimpan dan membatasi akses & PostgreSQL di SSD & - \\\\
\\bottomrule
\\end{{tabularx}}
\\caption{{Pembagian kerja. Kartu grafis 4 GB hanya memuat satu model penglihatan pada satu waktu.}}
\\end{{table}}

\\begin{{table}}[H]
\\centering
\\begin{{tabularx}}{{\\textwidth}}{{@{{}}p{{4cm}}X@{{}}}}
\\toprule
\\textbf{{Bagian}} & \\textbf{{Perangkat lunak}} \\\\
\\midrule
{soft_rows}
\\bottomrule
\\end{{tabularx}}
\\caption{{Perangkat lunak utama. Semuanya berjalan lokal; koneksi ke luar mesin ditolak saat sistem berjalan.}}
\\end{{table}}

Kartu grafis kelas server (NVIDIA L4, L40, H100) \\textbf{{belum diuji}}. Perkiraan kebutuhan memorinya ada di laporan sizing terpisah, dan angka kecepatannya baru bisa diisi setelah diukur di perangkat pilot.
"""


def section_security(tests_passed: int | None, tests_total: int | None = None) -> str:
    if tests_passed and tests_total and tests_total > tests_passed:
        suite = f"Dari {tests_total} uji otomatis pada {REPORT_DATE}, {tests_passed} lulus."
    elif tests_passed:
        suite = f"Seluruh {tests_passed} uji otomatis lulus pada {REPORT_DATE}."
    else:
        suite = ""
    return f"""\\section{{Keamanan akses}}

\\begin{{itemize}}
\\item Berkas asli, hasil OCR, dan potongan gambar disimpan terenkripsi di mesin lokal.
\\item Pembatasan akses dijalankan oleh basis data, bukan hanya oleh aplikasi. Dokumen rahasia dan dokumen berisi data pribadi hanya muncul untuk akun yang punya izinnya.
\\item NIK ditampilkan tersamar kecuali untuk akun yang berizin melihat NIK lengkap.
\\item Koneksi ke luar mesin ditolak selama sistem berjalan.
\\item NIK lengkap dan teks OCR tidak ditulis ke log.
\\end{{itemize}}

Uji akses memakai dokumen penanda: dokumen milik satu unit kerja tidak boleh muncul bagi unit lain lewat daftar dokumen, bukti, pratinjau, maupun unduhan, termasuk setelah izin dicabut. Semua uji akses itu lulus. {suite} Pada korpus skala, jumlah dokumen yang bocor antar-unit adalah nol.

Yang belum dilakukan: uji penetrasi oleh pihak ketiga, dan uji akses di bawah beban banyak pengguna sekaligus.
"""


def section_limits() -> str:
    return """\\section{Batasan dan yang belum dibuktikan}
\\label{sec:batasan}

\\begin{itemize}
\\item \\textbf{Belum diuji dengan dokumen Indonesia Eximbank.} Semua kunci jawaban berasal dari data buatan atau templat.
\\item \\textbf{Sertifikat asli lebih beragam} daripada contoh uji. Susunan kata yang tidak dikenal akan membuat field kosong dan berkas masuk review, bukan terisi salah, tetapi itu berarti lebih banyak kerja pemeriksa sampai daftar susunan kata dilengkapi.
\\item \\textbf{Field berbentuk tabel belum dibaca}: hasil uji laboratorium per parameter pada COA dan daftar barang berbaris-baris pada SKA.
\\item \\textbf{Stempel, tanda tangan, dan kode QR tidak diperiksa.} Sistem membaca isi dokumen; ia tidak memeriksa keaslian.
\\item \\textbf{Belum ada pencocokan ke sumber resmi} seperti OSS, BPJPH, atau BPN untuk memastikan nomor sertifikat masih berlaku.
\\item \\textbf{Tulisan tangan} tidak didukung.
\\item \\textbf{Semua angka kecepatan berasal dari satu laptop.} Server pilot belum diukur.
\\item \\textbf{Waktu OCR berubah-ubah} sampai dua kali lipat antar-percobaan pada laptop yang sama, terutama saat pekerjaan lain berjalan.
\\end{itemize}
"""


def section_pilot() -> str:
    return """\\section{Yang dibutuhkan untuk pilot}
\\label{sec:pilot}

Untuk mengganti angka ``pada data buatan'' dengan angka ``pada dokumen Indonesia Eximbank'', diperlukan:

\\begin{enumerate}
\\item \\textbf{Contoh dokumen nyata}: 20 sampai 30 berkas per jenis sertifikat yang paling sering diperiksa, dalam bentuk yang biasa diterima (pindaian, foto, PDF).
\\item \\textbf{Kunci jawaban} untuk contoh itu: nilai yang benar tiap field, diisi oleh petugas yang biasa memeriksanya.
\\item \\textbf{Daftar field yang benar-benar dipakai} dalam keputusan pembiayaan, supaya field wajib di tiap skema sesuai kebutuhan.
\\item \\textbf{Perkiraan volume}: dokumen per hari, porsi pindaian, dan jumlah pengguna pada jam sibuk.
\\item \\textbf{Batas yang bisa diterima}: berapa persen berkas boleh masuk review, dan berapa lama pengguna boleh menunggu.
\\item \\textbf{Perangkat pilot} di lingkungan Indonesia Eximbank untuk mengukur ulang kecepatan.
\\end{enumerate}

Dengan contoh berlabel, laporan ini bisa dibuat ulang dengan perintah yang sama dan hasilnya langsung menunjukkan ketepatan pada dokumen sebenarnya.
"""
