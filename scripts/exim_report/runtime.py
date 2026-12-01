"""Section on speed: document throughput."""

from __future__ import annotations

from scripts.exim_report.data import REPORT_DATE
from scripts.exim_report.latex import bar_chart, missing, num, pct, tex


def section_speed(scale: dict | None, scan_old: dict | None, scan_new: dict | None, stages: dict | None) -> str:
    out = """\\section{Kecepatan memproses dokumen}

Kecepatan sangat bergantung pada jenis halaman. Halaman berteks hampir seketika. Halaman pindaian harus dibaca dengan OCR di prosesor, dan itulah yang menentukan kapasitas.
"""
    if scale:
        last = scale["scale"]["results"][-1]
        out += f"""
\\subsection{{Dokumen berteks saja}}

Pada {last['documents']} dokumen berteks ({last['pages_total']} halaman), sistem memproses {num(last['pages_per_min'], 0)} halaman per menit, termasuk membuat indeks pencarian. Batch pertama setelah server menyala lebih lambat karena model pencarian baru dimuat.
"""
    if scan_old and scan_new:
        rows = []
        for o, n in zip(scan_old["scale"]["results"], scan_new["scale"]["results"]):
            rows.append(
                f"{n['documents']} ({n['scanned_documents']} pindaian) & {num(o['pages_per_min'], 1)} & {num(n['pages_per_min'], 1)} & "
                f"{o['documents_failed']} & {n['documents_failed']} & {num(o['ingest_total_ms'] / 60000, 1)} & {num(n['ingest_total_ms'] / 60000, 1)} \\\\"
            )
        body = "\n".join(rows)
        o_last, n_last = scan_old["scale"]["results"][-1], scan_new["scale"]["results"][-1]
        chart = bar_chart(
            f"Halaman per menit pada {n_last['documents']} dokumen dengan seperempat pindaian, sebelum dan sesudah OCR dipercepat.",
            [("Sebelum", o_last["pages_per_min"], "black!35"), ("Sesudah", n_last["pages_per_min"], "black!75")],
            "halaman/menit",
        )
        out += f"""
\\subsection{{Dokumen campuran: seperempatnya pindaian}}

\\begin{{table}}[H]
\\centering
\\small
\\begin{{tabularx}}{{\\textwidth}}{{@{{}}Xrrrrrr@{{}}}}
\\toprule
 & \\multicolumn{{2}}{{c}}{{\\textbf{{Halaman per menit}}}} & \\multicolumn{{2}}{{c}}{{\\textbf{{Dokumen gagal}}}} & \\multicolumn{{2}}{{c}}{{\\textbf{{Total menit}}}} \\\\
\\textbf{{Jumlah dokumen}} & sebelum & sesudah & sebelum & sesudah & sebelum & sesudah \\\\
\\midrule
{body}
\\bottomrule
\\end{{tabularx}}
\\caption{{``Sebelum'' dan ``sesudah'' merujuk pada percepatan OCR yang dipasang {REPORT_DATE}. Dokumen yang dulu gagal semuanya melewati batas waktu per halaman.}}
\\end{{table}}

{chart}
Khusus halaman pindaian, kecepatannya {num(n_last['pages_per_min_scan_ocr'], 1)} halaman per menit, atau sekitar {num(n_last['pages_per_min_scan_ocr'] * 60, 0)} halaman pindaian per jam, dengan satu pekerja di laptop ini.
"""
    elif scan_old:
        out += "\n" + missing("eximbank-scale-scan25-ocr-accel.json")
    if stages:
        st = stages["ingest_stages"]["standalone_ingest"]
        s = st["stage_ms"]
        total = sum(s.values()) or 1
        names = {"render_ms": "Menggambar halaman", "ocr_ms": "OCR", "extract_ms": "Mengenali jenis dan membaca field", "embed_ms": "Membuat indeks pencarian", "index_ms": "Menyimpan ke basis data"}
        srows = "\n".join(f"{names.get(k, tex(k))} & {num(v / 1000, 1)} & {pct(v, total)} \\\\" for k, v in s.items())
        out += f"""
\\subsection{{Ke mana waktunya habis}}

\\begin{{table}}[H]
\\centering
\\begin{{tabularx}}{{0.75\\textwidth}}{{@{{}}Xrr@{{}}}}
\\toprule
\\textbf{{Tahap}} & \\textbf{{Detik}} & \\textbf{{Porsi}} \\\\
\\midrule
{srows}
\\bottomrule
\\end{{tabularx}}
\\caption{{Satu batch {st['documents']} dokumen, {st['total_pages']} halaman, {st['scan_pages']} di antaranya pindaian. Diukur sebelum OCR dipercepat; angka OCR dan indeks pencarian mencakup waktu memuat model untuk pertama kali.}}
\\end{{table}}

OCR dan pembuatan indeks pencarian memakan hampir seluruh waktu. Keduanya berjalan di prosesor, jadi menambah kartu grafis untuk model bahasa tidak mempercepat pembacaan dokumen.
"""
    return out
