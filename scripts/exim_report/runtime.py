"""Section on speed: how long reading n documents takes, from the reading benchmark."""

from __future__ import annotations

from scripts.exim_report.latex import bar_chart, missing, num, tex

RESULT_FILE = "reading-by-sample-size.json"


def _full_size(run: dict) -> dict:
    """The row measured on every document of the run (the largest n)."""
    return run["by_sample_size"][-1]


def application_runs(reading: dict) -> list[dict]:
    """Runs through the whole application: reading, recognising the type, taking and checking values."""
    return [run for run in reading.get("runs", []) if run.get("mode") == "aplikasi"]


def fastest_application_run(reading: dict | None) -> dict | None:
    runs = application_runs(reading or {})
    return min(runs, key=lambda run: _full_size(run)["seconds_total"]) if runs else None


def _application_table(runs: list[dict]) -> str:
    rows = []
    for run in sorted(runs, key=lambda r: _full_size(r)["seconds_total"]):
        full = _full_size(run)
        rows.append(
            f"{tex(run['model'].split(' + ')[0])} & {tex(run['device'])} & {num(full['seconds_total'], 1)} & "
            f"{num(full['ms_per_document'] / 1000, 2)} & {full['benar_otomatis']} & {full.get('salah_lolos', 0)} \\\\"
        )
    body = "\n".join(rows)
    documents = _full_size(runs[0])["documents"]
    values = _full_size(runs[0])["values"]
    return f"""\\begin{{table}}[H]
\\centering
\\small
\\begin{{tabularx}}{{\\textwidth}}{{@{{}}Xl*{{4}}{{>{{\\raggedleft\\arraybackslash}}p{{2.0cm}}}}@{{}}}}
\\toprule
\\textbf{{Pembaca}} & \\textbf{{Di}} & \\textbf{{Detik untuk {documents} dokumen}} & \\textbf{{Detik per dokumen}} & \\textbf{{Benar, langsung dipakai}} & \\textbf{{Salah tapi lolos}} \\\\
\\midrule
{body}
\\bottomrule
\\end{{tabularx}}
\\caption{{{documents} dokumen satu halaman (KTP, KK, sertifikat) lewat aplikasi utuh: baca, kenali jenis, ambil nilai, periksa, simpan. Dua kolom terakhir dihitung dari {values} nilai yang jawabannya diketahui.}}
\\end{{table}}
"""


def _reading_chart(reading: dict) -> str:
    runs = [run for run in reading.get("runs", []) if run.get("mode") == "teks"]
    runs.sort(key=lambda r: _full_size(r)["seconds_total"])
    bars = [
        (f"{tex(_short_name(run['model']))}, {tex(run['device'].split(' ')[0])}", _full_size(run)["seconds_total"], "black!65")
        for run in runs
    ]
    documents = _full_size(runs[0])["documents"]
    return bar_chart(
        f"Detik untuk membaca {documents} dokumen, tiap model. Makin pendek makin cepat. VL berarti PaddleOCR-VL; ``+ tata letak'' berarti halaman dipotong dulu dengan PP-DocLayoutV3.",
        bars,
        "detik",
    )


def _short_name(model: str) -> str:
    """Model names short enough for a chart label."""
    return model.replace("PaddleOCR-VL", "VL").replace("PP-DocLayoutV3", "tata letak")


def section_speed(reading: dict | None) -> str:
    out = """\\section{Kecepatan memproses dokumen}

Kecepatan sangat bergantung pada pembaca gambar yang dipakai dan apakah ia berjalan di prosesor (CPU) atau di kartu grafis (GPU). Rincian per jumlah dokumen (3, 5, 7, 10, sampai 60) ada di buku benchmark baca (\\texttt{docs/report/buku-benchmark-baca.pdf}).
"""
    if not reading:
        return out + "\n" + missing(RESULT_FILE)
    runs = application_runs(reading)
    if runs:
        out += "\n\\subsection{Lewat aplikasi utuh}\n\n" + _application_table(runs)
    if any(run.get("mode") == "teks" for run in reading.get("runs", [])):
        out += "\n\\subsection{Membaca teks saja, tiap model}\n\n" + _reading_chart(reading)
    out += """
PP-OCRv5 di kartu grafis adalah yang tercepat dan menjadi bawaan. Model penglihatan (PaddleOCR-VL) lebih lambat dan dipakai sebagai pembaca cadangan untuk dokumen yang sulit, bukan untuk semua halaman.
"""
    return out
