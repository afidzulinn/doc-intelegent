"""Sections on reading documents: identity cards, certificates, messy files, real scans."""

from __future__ import annotations

from app.certificate_schemas import SCHEMAS
from scripts.exim_report.latex import frac, missing, num, pct, tex


def section_identity(base: dict | None, messy: dict | None) -> str:
    if not base:
        return "\\section{Hasil: KTP dan Kartu Keluarga}\n" + missing("baseline-61.json")
    k, kk = base["ktp_30"], base["kk_f109_10"]
    scan = kk.get("ocr_scan_200dpi", {})
    out = f"""\\section{{Hasil: KTP dan Kartu Keluarga}}

\\subsection{{KTP, 30 gambar}}

\\begin{{table}}[H]
\\centering
\\begin{{tabularx}}{{\\textwidth}}{{@{{}}Xr@{{}}}}
\\toprule
\\textbf{{Ukuran}} & \\textbf{{Hasil}} \\\\
\\midrule
NIK terbaca tepat & {pct(k['nik_exact_match'], 1)} \\\\
Dari NIK yang diterima otomatis ({k['nik_auto_accepted']} kartu), yang benar & {pct(k['nik_auto_accuracy'], 1)} \\\\
Tanggal lahir tepat & {pct(k['tanggal_lahir_exact_match'], 1)} \\\\
Nama tepat termasuk spasi & {pct(k['nama_exact_match'], 1)} \\\\
Nama tepat bila spasi diabaikan & {pct(k['nama_alnum_exact_match'], 1)} \\\\
Kartu yang dikirim ke review manusia & {pct(k['review_rate'], 1)} \\\\
Waktu baca per kartu, 19 dari 20 kartu selesai dalam & {num(k['p95_ms'] / 1000, 1)} detik \\\\
\\bottomrule
\\end{{tabularx}}
\\caption{{KTP pada paket uji 1.}}
\\end{{table}}

Selisih pada nama berasal dari spasi yang hilang, misalnya dua kata terbaca menyatu. Nama yang terlihat menyatu kini otomatis masuk review.

\\subsection{{Kartu Keluarga, 10 keluarga dengan {kk['expected_member_rows']} anggota}}

\\begin{{table}}[H]
\\centering
\\begin{{tabularx}}{{\\textwidth}}{{@{{}}Xrr@{{}}}}
\\toprule
\\textbf{{Ukuran}} & \\textbf{{PDF berteks}} & \\textbf{{Hasil pindai}} \\\\
\\midrule
Baris anggota terbaca & {kk['extracted_member_rows']} dari {kk['expected_member_rows']} & {scan.get('extracted_member_rows', '-')} dari {kk['expected_member_rows']} \\\\
Nama yang terpasang ke NIK orang lain & {kk['row_association_errors']} & {scan.get('structure_grid_row_errors', '-')} \\\\
Nama panjang dua baris terbaca utuh & {frac(kk['long_wrapped_name_exact'])} & {frac(scan.get('long_wrapped_name_exact', '-'))} \\\\
Waktu per kartu, 19 dari 20 selesai dalam & {num(kk['p95_ms'], 0)} milidetik & {num(scan.get('p95_ms', 0) / 1000, 1)} detik \\\\
\\bottomrule
\\end{{tabularx}}
\\caption{{Kartu Keluarga pada paket uji 1. Kesalahan paling berbahaya pada KK adalah nama yang terpasang ke NIK baris lain; itu tidak terjadi.}}
\\end{{table}}
"""
    if messy and "ktp_distorsi" in messy["summary"]:
        m = messy["summary"]["ktp_distorsi"]
        c = m["checks"]
        variants = messy.get("ktp_by_variant", {})
        labels = {
            "buram": "Buram", "foto_perspektif": "Foto miring perspektif", "miring": "Diputar", "resolusi_rendah": "Resolusi rendah",
            "silau": "Silau", "terpotong": "Terpotong",
        }
        vrows = "\n".join(
            f"{labels.get(name, tex(name))} & {frac(v['nik_benar'])} & {frac(v['nama_benar'])} & {frac(v['tanggal_lahir_benar'])} \\\\"
            for name, v in variants.items()
        )
        out += f"""
\\subsection{{KTP dalam kondisi buruk, {m['documents']} gambar}}

KTP dari paket 1 dirusak dengan enam cara yang biasa terjadi pada foto ponsel dan fotokopi.

\\begin{{table}}[H]
\\centering
\\begin{{tabularx}}{{\\textwidth}}{{@{{}}Xrrr@{{}}}}
\\toprule
\\textbf{{Kondisi}} & \\textbf{{NIK tepat}} & \\textbf{{Nama tepat}} & \\textbf{{Tanggal lahir tepat}} \\\\
\\midrule
{vrows}
\\midrule
\\textbf{{Semua}} & {frac(c['nik_benar'])} & {frac(c['nama_benar'])} & {frac(c['tanggal_lahir_benar'])} \\\\
\\bottomrule
\\end{{tabularx}}
\\caption{{KTP terdistorsi pada paket uji 2. {m['status'].get('needs_review', 0)} dari {m['documents']} kartu masuk review.}}
\\end{{table}}

Nilai salah yang lolos tanpa review: NIK {_silent(c, 'nik')}, nama {_silent(c, 'nama')}, tanggal lahir {_silent(c, 'tanggal_lahir')}. Gambar dengan sisi pendek di bawah 320 piksel selalu dikirim ke review karena tulisannya terlalu kecil untuk dipercaya.
"""
    return out


def _silent(checks: dict[str, str], name: str) -> str:
    value = checks.get(f"{name}_tanpa_salah_diam")
    if not value:
        return "-"
    ok, _, total = value.partition("/")
    return f"{int(total) - int(ok)} dari {total}"


def section_certificates(cert: dict | None, base: dict | None, messy: dict | None) -> str:
    out = "\\section{Hasil: sertifikat}\n\\label{sec:sertifikat}\n\n"
    out += (
        "Indonesia Eximbank memeriksa sertifikat milik nasabah, bukan menerbitkannya. Sistem mengenali 14 jenis sertifikat dalam tiga kelompok dan "
        "membaca field yang berbeda untuk tiap jenis. Daftar lengkap field ada di Lampiran~\\ref{app:skema}.\n\n"
    )
    if not cert:
        return out + missing("certificate-schemas.json")
    title = {s.key: s.title for s in SCHEMAS}
    short = {
        "coo_ska": "Certificate of Origin / SKA", "coa": "Certificate of Analysis", "inspeksi": "Inspeksi / kualitas", "fitosanitari": "Fitosanitari / kesehatan",
        "fumigasi": "Fumigasi", "asuransi_kargo": "Asuransi pengiriman", "nib": "NIB / Sertifikat Standar", "halal": "Halal", "sni": "SNI", "iso": "ISO",
        "svlk": "SVLK", "rspo": "RSPO", "shm_shgb": "SHM / SHGB", "polis_penjaminan": "Polis penjaminan LPEI",
    }
    d, s = cert["summary"]["digital"], cert["summary"]["scan"]
    rows = []
    for schema in SCHEMAS:
        a, b = d["by_type"][schema.key], s["by_type"][schema.key]
        rows.append(
            f"{tex(short.get(schema.key, title[schema.key]))} & {a['benar_otomatis']}/{a['fields']} & "
            f"{b['benar_otomatis']} & {b['benar_tapi_review']} & {b['salah_masuk_review']} & {b['salah_lolos']} & {b['fields']} & {num(b['avg_processing_s'], 1)} \\\\"
        )
    body = "\n".join(rows)
    out += f"""\\subsection{{Cara uji}}

Setiap jenis dibuat dalam empat versi: bahasa Indonesia dan Inggris, masing-masing dengan label dan nilai sebaris serta label di atas nilai. Setiap versi diproses dua kali: sebagai PDF berteks, dan sebagai pindaian yang dimiringkan, diburamkan, diberi bintik, lalu disimpan sebagai JPEG. Totalnya {d['samples']} berkas digital dan {s['samples']} pindaian, dengan {d['fields']} field yang diperiksa pada tiap kelompok.

Setiap field jatuh ke salah satu dari empat hasil:

\\begin{{itemize}}
\\item \\textbf{{Benar, diterima otomatis}}: nilai tepat dan sistem yakin.
\\item \\textbf{{Benar, tetapi dikirim ke review}}: nilai tepat, sistem ragu. Aman, hanya menambah kerja pemeriksa.
\\item \\textbf{{Salah, dikirim ke review}}: nilai keliru atau kosong, dan sistem tahu harus diperiksa. Aman.
\\item \\textbf{{Salah, lolos}}: nilai keliru tetapi diterima otomatis. Ini satu-satunya hasil yang berbahaya.
\\end{{itemize}}

\\subsection{{Hasil per jenis}}

\\begin{{table}}[H]
\\centering
\\small
\\begin{{tabularx}}{{\\textwidth}}{{@{{}}Xr|rrrrr|r@{{}}}}
\\toprule
 & \\textbf{{Digital}} & \\multicolumn{{5}}{{c|}}{{\\textbf{{Pindaian (jumlah field)}}}} & \\textbf{{Detik}} \\\\
\\textbf{{Jenis}} & benar & benar & benar, & salah, & salah, & total & per \\\\
 & otomatis & otomatis & review & review & \\textbf{{lolos}} & & pindaian \\\\
\\midrule
{body}
\\midrule
\\textbf{{Semua}} & {d['benar_otomatis']}/{d['fields']} & {s['benar_otomatis']} & {s['benar_tapi_review']} & {s['salah_masuk_review']} & {s['salah_lolos']} & {s['fields']} & {num(s['avg_processing_s'], 1)} \\\\
\\bottomrule
\\end{{tabularx}}
\\caption{{Ketepatan field sertifikat. Kolom terakhir adalah rata-rata waktu baca satu pindaian satu halaman di prosesor.}}
\\end{{table}}

\\begin{{itemize}}
\\item \\textbf{{Berkas digital}}: {d['benar_otomatis']} dari {d['fields']} field tepat ({pct(d['benar_otomatis'], d['fields'])}), {d['docs_ready']} dari {d['samples']} berkas langsung siap. Seluruh {d['samples']} berkas selesai dalam {num(d['batch_wall_seconds'], 0)} detik, termasuk membuat indeks pencarian.
\\item \\textbf{{Pindaian}}: {s['benar_otomatis'] + s['benar_tapi_review']} dari {s['fields']} field tepat ({pct(s['benar_otomatis'] + s['benar_tapi_review'], s['fields'])}). {s['docs_ready']} dari {s['samples']} berkas siap tanpa review, {s['docs_needs_review']} masuk review.
\\item \\textbf{{Nilai salah yang lolos pada pindaian}}: {s['salah_lolos']} dari {s['fields']} field ({pct(s['salah_lolos'], s['fields'])}).
\\item \\textbf{{Jenis sertifikat dikenali dengan benar}}: {d['type_field_ok']} dari {d['samples']} berkas digital, {s['type_field_ok']} dari {s['samples']} pindaian.
\\end{{itemize}}

\\begin{{catatan}}
\\textbf{{Batas uji ini.}} Sertifikat contoh dibuat dengan susunan kata yang memang dikenal sistem, dan tata letaknya sederhana. Sertifikat asli memakai kop, stempel, tabel, tanda tangan, dan susunan kata yang jauh lebih beragam. Uji ini membuktikan mekanismenya bekerja untuk tiap jenis dan menunjukkan berapa yang hilang karena OCR. Uji ini tidak membuktikan ketepatan pada sertifikat nasabah.
\\end{{catatan}}

\\subsection{{Pengaman supaya nilai yang salah tidak lolos}}

\\begin{{itemize}}
\\item Pada pindaian, nomor dan nilai uang yang wajib dibaca dua kali: sekali dari halaman penuh dan sekali dari potongan yang diperbesar. Bila hasilnya berbeda, nilai masuk review. Pemeriksaan bentuk saja tidak bisa menangkap angka yang hilang satu digit.
\item Field wajib yang tidak terbaca membuat berkas masuk review. Contoh field wajib: nilai pertanggungan pada polis, masa berlaku pada sertifikat halal, pemegang hak dan luas tanah pada SHM.
\\item Tanggal harus berbentuk tanggal, nilai uang harus punya mata uang, nomor harus memuat angka atau tanda baca nomor. Yang tidak memenuhi masuk review.
\\item Tanggal yang urutannya tidak masuk akal (berakhir sebelum terbit) membuat kedua tanggal masuk review.
\\item Jenis sertifikat yang tidak jelas tidak ditebak: halaman yang cocok dengan dua jenis dibiarkan tanpa jenis dan diperiksa manusia.
\\item Sertifikat agunan dan polis penjaminan otomatis bertingkat akses rahasia; nama pemegang hak dan tertanggung ditandai sebagai data sensitif.
\\end{{itemize}}
"""
    if base and "nomor_exact" in base.get("qvista_sertifikat_20", {}):
        q = base["qvista_sertifikat_20"]
        out += f"""
\\subsection{{Sertifikat templat berbahasa Inggris, {q['evaluated_count']} gambar}}

Dua puluh gambar sertifikat dari {q['templates_covered']} templat publik (sertifikat penghargaan dan pelatihan). Sertifikat ini tidak termasuk 14 jenis di atas, jadi hanya empat field umum yang dibaca.

\\begin{{itemize}}
\\item Nomor sertifikat tepat: {q['nomor_exact']} dari {q['evaluated_count']}. Nomor salah yang lolos: {q['nomor_wrong_auto_accepted']}.
\\item Jenis terbaca pada {q['fields_filled']['jenis_sertifikat']} gambar dan tanggal pada {q['fields_filled']['tanggal_terbit']} gambar. Keduanya disimpulkan dari kalimat, jadi selalu dikirim ke review.
\\item Penerbit terbaca pada {q['fields_filled']['penerbit']} gambar; templatnya memang tidak mencetak penerbit.
\\item Waktu baca, 19 dari 20 gambar selesai dalam {num(q['p95_ms'] / 1000, 1)} detik.
\\end{{itemize}}
"""
    if messy and "sertifikat_ekspor" in messy["summary"]:
        m = messy["summary"]["sertifikat_ekspor"]
        value = m["checks"].get("nomor_sertifikat_benar")
        if value:
            out += f"\nPada paket uji 2, nomor sertifikat ekspor berbahasa Indonesia (SKA, ISO, halal, SVLK) terbaca tepat pada {frac(value)} berkas.\n"
    return out


def section_messy(messy: dict | None) -> str:
    if not messy:
        return "\\section{Hasil: dokumen berantakan}\n" + missing("messy-package.json")
    s = messy["summary"]

    def check(cat: str, key: str) -> str:
        return frac(s.get(cat, {}).get("checks", {}).get(key, "-"))

    rows = [
        ("Bundel: perjanjian, KTP, dan KK dalam satu PDF", s.get("bundel_campuran", {}).get("documents", "-"),
         f"Jenis tiap halaman benar pada {check('bundel_campuran', 'page_types')}; tingkat akses benar pada {check('bundel_campuran', 'sensitivity')}"),
        ("DOCX dan XLSX", s.get("office", {}).get("documents", "-"),
         f"Isi bisa dicari pada {check('office', 'text_searchable')}; tingkat akses benar pada {check('office', 'sensitivity')}"),
        ("Memo rahasia tanpa cap RAHASIA", s.get("rahasia_tanpa_cap", {}).get("documents", "-"),
         f"Tetap diberi akses rahasia pada {check('rahasia_tanpa_cap', 'sensitivity')}"),
        ("KK hasil pindai", s.get("kk_pindai", {}).get("documents", "-"),
         f"Semua baris tepat pada {check('kk_pindai', 'kk_semua_baris_benar')}; rata-rata {num(s.get('kk_pindai', {}).get('avg_ms_per_doc', 0) / 1000, 1)} detik per kartu"),
    ]
    body = "\n".join(f"{tex(a)} & {b} & {c} \\\\" for a, b, c in rows)
    return f"""\\section{{Hasil: dokumen berantakan}}

Paket uji 2 meniru berkas yang biasa diterima bank: beberapa dokumen digabung dalam satu PDF, berkas Office, dan dokumen rahasia yang tidak diberi cap.

\\begin{{table}}[H]
\\centering
\\begin{{tabularx}}{{\\textwidth}}{{@{{}}p{{5.2cm}}rX@{{}}}}
\\toprule
\\textbf{{Kelompok}} & \\textbf{{Berkas}} & \\textbf{{Hasil}} \\\\
\\midrule
{body}
\\bottomrule
\\end{{tabularx}}
\\caption{{Dokumen berantakan pada paket uji 2. Seluruh paket selesai diproses dalam {num(messy['ingest_seconds'] / 60, 1)} menit di prosesor.}}
\\end{{table}}

Aturan yang dipakai: dokumen tanpa penanda publik dianggap rahasia walau tanpa cap. Satu halaman KTP atau KK di dalam bundel membuat seluruh berkas diperlakukan sebagai data pribadi.
"""


def section_real(real: dict | None) -> str:
    if not real:
        return "\\section{Hasil: pindaian nyata}\n" + missing("real-scans.json")
    r = real["summary"]
    return f"""\\section{{Hasil: pindaian nyata}}

Tiga berkas PDF hasil pindai dari dunia nyata ({r['pages']} halaman) berisi KTP, KK, dan NPWP. Sebagian halaman dipindai miring 90 derajat dan tata letak KK-nya berbeda dari templat. Berkas ini \\textbf{{tidak punya kunci jawaban}}, jadi ketepatan nilainya tidak bisa dihitung. Yang bisa dilihat: apakah berkas selesai diproses, apa yang ditemukan, dan apakah hasil yang meragukan dikirim ke review.

\\begin{{table}}[H]
\\centering
\\begin{{tabularx}}{{\\textwidth}}{{@{{}}Xr@{{}}}}
\\toprule
\\textbf{{Ukuran}} & \\textbf{{Hasil}} \\\\
\\midrule
Berkas selesai diproses & {r['files_finished']} dari {r['files']} \\\\
Berkas yang lolos tanpa review & {r['files_ready_without_review']} dari {r['files']} \\\\
Halaman dikenali sebagai KTP / sebagai KK & {r['ktp_pages']} / {r['kk_pages']} \\\\
Berkas dengan NIK KTP berformat sah & {r['ktp_nik_format_valid']} dari {r['files']} \\\\
Baris anggota KK terbaca, dengan NIK berformat sah & {r['kk_rows']} baris, {r['kk_rows_nik_format_valid']} sah \\\\
Waktu per berkas & {num(r['seconds_per_file_min'], 0)} sampai {num(r['seconds_per_file_max'], 0)} detik \\\\
Waktu OCR per halaman & {num(r['ocr_seconds_per_page_min'], 0)} sampai {num(r['ocr_seconds_per_page_max'], 0)} detik \\\\
\\bottomrule
\\end{{tabularx}}
\\caption{{Pindaian nyata. ``Format sah'' berarti 16 digit dengan kode wilayah dan tanggal yang masuk akal; itu belum berarti nilainya benar.}}
\\end{{table}}

Uji inilah yang paling banyak mengubah sistem. Pada percobaan pertama hanya satu dari tiga berkas yang selesai; dua lainnya melewati batas waktu, dan tidak ada NIK maupun baris KK yang terbaca. Perbaikannya: pengenalan teks dipercepat, halaman miring diputar otomatis, KK tanpa judul tetap dikenali, dan KK dengan tata letak berbeda dibaca dari posisi NIK lalu dikirim ke review.

Yang masih kurang: NPWP belum punya pembaca field sendiri dan disimpan sebagai teks biasa, dan tidak semua KTP terbaca NIK-nya.
"""
