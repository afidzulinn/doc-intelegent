"""Appendices: the certificate field schemas, a glossary, and how to repeat the measurements."""

from __future__ import annotations

from app.certificate_schemas import SCHEMAS
from scripts.exim_report.latex import SENSITIF, WAJIB, tex


GROUP_TITLES = {
    "transaksi": "Transaksi dan komoditas ekspor-impor",
    "legalitas": "Legalitas dan standar usaha nasabah",
    "agunan": "Jaminan, agunan, dan penjaminan",
}


KIND_LABEL = {"text": "teks", "date": "tanggal", "id": "nomor", "amount": "nilai uang", "area": "luas"}


def appendix_schemas() -> str:
    out = """\\appendix
\\section{Field yang dibaca untuk tiap jenis sertifikat}
\\label{app:skema}

Field bertanda \\wajib{} wajib ada; bila tidak terbaca, berkas masuk review. Field bertanda \\sensitif{} diperlakukan sebagai data sensitif.
"""
    for group in ("transaksi", "legalitas", "agunan"):
        out += f"\n\\subsection{{{GROUP_TITLES[group]}}}\n"
        for schema in (s for s in SCHEMAS if s.group == group):
            lines = []
            for f in schema.fields:
                marks = (WAJIB if f.required else "") + (SENSITIF if f.sensitive else "")
                examples = ", ".join(a.title() if len(a) > 4 else a for a in f.aliases[:3])
                lines.append(f"{tex(f.label)}{marks} & {KIND_LABEL[f.kind]} & {tex(examples)} \\\\")
            rows = "\n".join(lines)
            access = "rahasia" if schema.default_sensitivity == "confidential" else "umum, kecuali bercap rahasia"
            out += f"""
\\paragraph{{{tex(schema.title)}}} Tingkat akses bawaan: {access}.

\\begin{{longtable}}{{@{{}}p{{4.6cm}}p{{1.7cm}}p{{8.2cm}}@{{}}}}
\\toprule
\\textbf{{Field}} & \\textbf{{Bentuk}} & \\textbf{{Contoh label yang dikenali}} \\\\
\\midrule
\\endhead
{rows}
\\bottomrule
\\end{{longtable}}
"""
    return out


def appendix_glossary() -> str:
    terms = [
        ("OCR", "Membaca tulisan dari gambar, pindaian, atau foto."),
        ("Field", "Satu butir data pada dokumen, misalnya nomor sertifikat atau tanggal terbit."),
        ("Review", "Pemeriksaan oleh manusia terhadap nilai yang diragukan sistem."),
        ("Diterima otomatis", "Nilai yang dianggap cukup yakin sehingga tidak dikirim ke review."),
        ("Salah yang lolos", "Nilai keliru yang diterima otomatis. Ini yang paling perlu ditekan."),
        ("Kunci jawaban", "Nilai yang benar, dipakai untuk menghitung ketepatan."),
        ("Token", "Potongan kata. Satu kata biasanya satu sampai tiga token."),
        ("VRAM", "Memori kartu grafis. Model bahasa harus muat di sini."),
        ("19 dari 20", "Cara menyatakan waktu tunggu yang hampir selalu dipenuhi; satu dari dua puluh permintaan boleh lebih lambat. Istilah teknisnya p95."),
        ("Tingkat akses", "Umum, rahasia, atau data pribadi. Menentukan akun mana yang boleh melihat dokumen."),
    ]
    rows = "\n".join(f"{tex(a)} & {tex(b)} \\\\" for a, b in terms)
    return f"""\\section{{Kamus istilah}}

\\begin{{longtable}}{{@{{}}p{{3.4cm}}p{{11.2cm}}@{{}}}}
\\toprule
\\textbf{{Istilah}} & \\textbf{{Arti}} \\\\
\\midrule
\\endhead
{rows}
\\bottomrule
\\end{{longtable}}
"""


def appendix_repro() -> str:
    return """\\section{Cara mengulang pengukuran}

Semua angka di laporan ini dihasilkan oleh perintah berikut, dijalankan dari folder proyek tanpa koneksi internet. Hasilnya disimpan di \\texttt{benchmarks/results/}.

\\begin{verbatim}
python -m scripts.evaluate_baseline_61          paket uji 1
python -m scripts.prepare_messy_package         membuat paket uji 2
python -m scripts.evaluate_messy_package        menilai paket uji 2
python -m scripts.evaluate_certificate_schemas  sertifikat 14 jenis
python -m scripts.evaluate_real_scans           pindaian nyata
python -m scripts.benchmark scale --counts 10,25,50 --scan-ratio 0.25
python -m scripts.benchmark gpu                 dua model bahasa
python -m pytest                                uji otomatis
python -m scripts.generate_exim_report          membuat laporan ini
\\end{verbatim}
"""
