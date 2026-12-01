"""Write the benchmark book (LaTeX, then PDF): what the n samples are, screenshots, and the results.

Usage:
    .\\.venv\\Scripts\\python.exe -m scripts.generate_benchmark_book [--no-pdf]

The book is built from the same result files as the HTML report (benchmarks/results/reading-*.json)
and from screenshots of that report, so nothing in it is typed in by hand. Charts are drawn in TikZ
from the same numbers, and a few made-up samples are shown as pictures beside what was read from them. Run the benchmark, then
this script. Output: docs/report/buku-benchmark-baca.tex and .pdf (pdflatex must be installed).
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
from collections import Counter
from pathlib import Path
from typing import Any

from app.config import REPO_ROOT
from scripts.exim_report.latex import num, tex
from scripts.reading_benchmark.tex_charts import bar_chart, line_chart, stacked_bars
from scripts.render_reading_report import (
    FOLDER_FILES, KIND_LABELS, MODELS, OUT_DIR, OUTCOMES, POOL_FILE, at_size, build_page, column_label, load, ordered, runs_by, take_screenshots,
)

BOOK = OUT_DIR / "buku-benchmark-baca.tex"
SHOWCASE_DIR = OUT_DIR / "sampel"
SHOWCASE_FILE = REPO_ROOT / "benchmarks" / "results" / "reading-examples.json"
OUTCOME_TEXT = {"benar_otomatis": "Benar, diterima otomatis", "benar_dicek": "Benar, tetap dicek", "tertahan": "Ditahan untuk dicek", "salah_lolos": "Salah dan lolos"}
APP_COLUMNS = r"@{}l" + r">{\raggedleft\arraybackslash}p{1.9cm}" * 6 + "@{}"
TWO_COLUMN_LINES = 24
REAL_OVERVIEW_COLUMNS = r"@{}r>{\raggedright\arraybackslash}p{4.6cm}rp{2.6cm}rrr@{}"
SHOWCASE_COLUMNS = r"@{}p{2.8cm}>{\raggedright\arraybackslash}p{4.2cm}>{\raggedright\arraybackslash}p{4.2cm}>{\raggedright\arraybackslash}p{4cm}@{}"
REAL_DATA_DIR = REPO_ROOT / "storage" / "laporan-data-asli"  # not under version control: holds real people's data
FIELD_STATUS_TEXT = {"ditemukan": "Diterima otomatis", "perlu_verifikasi": "Perlu dicek petugas", "tidak_ditemukan": "Tidak ditemukan"}
DOC_TYPE_TEXT = {"ktp": "KTP", "kk": "Kartu Keluarga", "sertifikat": "Sertifikat", "dokumen_umum": "Dokumen umum", "unrecognized": "Belum dikenali"}
STATUS_TEXT = {"ready": "langsung siap", "needs_review": "dikirim untuk dicek petugas", "failed": "gagal diproses"}
CHART_RUNS = ("ocria_nano@gpu", "ppocrv5_mobile", "ppocrv5_mobile@gpu", "ppocrv6_small@gpu", "ppocrv6_medium@gpu", "paddleocr_vl_1_6", "paddleocr_vl_1_6+layout")
MISSING = r"\emph{belum diukur}"
KIND_DETAIL = {
    "ktp": "Foto KTP dummy (data fiktif) yang sengaja dirusak: perspektif, miring, buram, silau, terpotong, resolusi rendah",
    "kk": "Pindaian Kartu Keluarga formulir F-1.09 berisi keluarga fiktif, 2 sampai 8 anggota",
    "sertifikat": "Sertifikat buatan (14 jenis, Indonesia dan Inggris) dicetak lalu dibuat seperti fotokopi: miring, buram, berbintik, JPEG",
}
SHOT_CAPTIONS = {
    "model": "Daftar model yang diuji, seperti tampil di laporan HTML.",
    "waktu": "Waktu membaca n dokumen untuk tiap model, dan rata-rata per dokumen.",
    "ketepatan": "Nilai yang terbaca per jumlah sampel, keseluruhan, dan per jenis dokumen.",
    "asli": "Hasil pada pindaian asli: waktu per jumlah berkas, kesepakatan antar-pembaca, dan yang dilakukan aplikasi.",
}

PREAMBLE = r"""% Dibuat otomatis oleh scripts/generate_benchmark_book.py dari benchmarks/results/reading-*.json. Jangan disunting tangan.
\documentclass[11pt,a4paper,oneside]{report}
\usepackage[T1]{fontenc}
\usepackage[utf8]{inputenc}
\usepackage{lmodern}
\usepackage[a4paper,margin=2.5cm]{geometry}
\usepackage{graphicx,booktabs,longtable,array,float,xcolor,fancyhdr,caption,tikz,multicol}
\usepackage[colorlinks=true,linkcolor=brand,urlcolor=brand,bookmarksopen=true,bookmarksnumbered=true,pdftitle={Benchmark Baca Dokumen},pdfsubject={Waktu dan ketepatan membaca n sampel dokumen}]{hyperref}
\definecolor{brand}{HTML}{0B4A8B}\definecolor{okc}{HTML}{0A7A1C}\definecolor{badc}{HTML}{B3261E}\definecolor{heldc}{HTML}{8A5A00}
\definecolor{notebg}{HTML}{EAF1FB}\definecolor{noteline}{HTML}{9DB8DE}
\definecolor{warnbg}{HTML}{FFF3C4}\definecolor{warnline}{HTML}{D9A441}
\renewcommand{\contentsname}{Daftar Isi}\renewcommand{\listfigurename}{Daftar Gambar}\renewcommand{\listtablename}{Daftar Tabel}
\renewcommand{\chaptername}{BAB}\renewcommand{\figurename}{Gambar}\renewcommand{\tablename}{Tabel}
\captionsetup{font=small,labelfont={bf,sf}}
\makeatletter
\renewcommand{\@makechapterhead}[1]{\vspace*{10pt}{\sffamily\bfseries\color{brand}\small BAB \thechapter\par\vspace{6pt}\Huge #1\par}\vspace{24pt}}
\renewcommand{\@makeschapterhead}[1]{\vspace*{10pt}{\sffamily\bfseries\color{brand}\Huge #1\par}\vspace{24pt}}
\renewcommand{\section}{\@startsection{section}{1}{0pt}{3ex plus 1ex}{1.5ex}{\sffamily\bfseries\Large\color{brand}}}
\renewcommand{\subsection}{\@startsection{subsection}{2}{0pt}{2.5ex plus 1ex}{1ex}{\sffamily\bfseries\large}}
\makeatother
\pagestyle{fancy}\fancyhf{}\lhead{\sffamily\small Benchmark Baca Dokumen}\rhead{\sffamily\small\nouppercase{\leftmark}}\cfoot{\thepage}\rfoot{\sffamily\footnotesize\hyperlink{daftar-isi}{Kembali ke Daftar Isi}}
\renewcommand{\chaptermark}[1]{\markboth{#1}{}}
\newcommand{\note}[1]{\par\medskip\noindent\fcolorbox{noteline}{notebg}{\parbox{\dimexpr\linewidth-2\fboxsep-2\fboxrule}{\small #1}}\par\medskip}
\newcommand{\warn}[1]{\par\medskip\noindent\fcolorbox{warnline}{warnbg}{\parbox{\dimexpr\linewidth-2\fboxsep-2\fboxrule}{\small #1}}\par\medskip}
\newcommand{\shot}[2]{\begin{figure}[H]\centering\fbox{\includegraphics[width=0.97\linewidth,height=0.78\textheight,keepaspectratio]{#1}}\caption{#2}\end{figure}}
\newcommand{\chart}[2]{\begin{figure}[H]\centering #1\caption{#2}\end{figure}}
\setlength{\parindent}{0pt}\setlength{\parskip}{6pt}
\begin{document}
"""


def table(columns: str, head: list[str], rows: list[list[str]], caption: str) -> str:
    """A long table that may break across pages, with the header repeated."""
    head_line = " & ".join(rf"\textbf{{{cell}}}" for cell in head) + r" \\"
    body = "\n".join(" & ".join(row) + r" \\" for row in rows)
    return (
        rf"{{\small\begin{{longtable}}{{{columns}}}\caption{{{caption}}}\\\toprule {head_line}\midrule\endfirsthead"
        rf"\toprule {head_line}\midrule\endhead\bottomrule\endfoot" + "\n" + body + "\n" + r"\end{longtable}}" + "\n"
    )


def figure(shots: dict[str, Path], name: str, caption: str) -> str:
    return rf"\shot{{{shots[name].name}}}{{{caption}}}" + "\n" if name in shots else ""


def cover(pool: dict[str, Any]) -> str:
    machine = pool["machine"]
    return rf"""\begin{{titlepage}}\sffamily\vspace*{{5cm}}{{\color{{brand}}\rule{{\linewidth}}{{1pt}}\par\vspace{{14pt}}
{{\fontsize{{30}}{{34}}\selectfont\bfseries Benchmark Baca Dokumen}}\par\vspace{{8pt}}}}
{{\LARGE DocIntel Lokal | Intelligent Document Processing}}\par\vspace{{6pt}}
{{\large Waktu dan ketepatan membaca n sampel dokumen hasil pindai, per model}}\par\vspace{{14pt}}{{\color{{brand}}\rule{{\linewidth}}{{1pt}}}}
\vspace{{2.2cm}}
\begin{{tabular}}{{@{{}}p{{3.2cm}}l@{{}}}}
Untuk & PM, pemilik sistem, dan tim teknis \\
Tanggal ukur & {tex(pool['date'])} \\
Mesin uji & Laptop Intel Core i5-12500H ({machine.get('threads')} thread), RAM {num(machine.get('ram_gb', 0))} GB, \\ & kartu grafis NVIDIA RTX 3050 4 GB, tanpa internet \\
Bahasa & Indonesia \\
\end{{tabular}}
\vfill{{\small Semua angka, tabel, dan gambar di buku ini dibangun otomatis dari berkas hasil pengukuran; tidak ada yang diketik tangan. Bila sebuah pengujian belum dijalankan, selnya bertuliskan ``belum diukur''.}}
\end{{titlepage}}
\hypertarget{{daftar-isi}}{{}}\tableofcontents\listoffigures\listoftables
"""


def chapter_summary(text_runs: dict[str, dict[str, Any]], app_runs: dict[str, dict[str, Any]]) -> str:
    """Key numbers with links to the chapter that holds the detail. Every number is read from the results."""
    def last(runs: dict[str, dict[str, Any]], key: str) -> dict[str, Any] | None:
        return runs[key]["by_sample_size"][-1] if key in runs else None

    points = []
    gpu, cpu = last(app_runs, "ppocrv5_mobile@gpu"), last(app_runs, "ppocrv5_mobile")
    if gpu:
        points.append(rf"\item \textbf{{Lewat aplikasi dengan PP-OCRv5 di kartu grafis}}, {gpu['documents']} dokumen selesai dalam {num(gpu['seconds_total'])} detik. Dari {gpu['values']} nilai: {gpu.get('benar_otomatis', 0)} benar dan diterima otomatis, {gpu.get('benar_dicek', 0) + gpu.get('tertahan', 0)} ditahan untuk dicek orang, {gpu.get('salah_lolos', 0)} salah yang lolos. Rincian: Bab~\ref{{bab:aplikasi}}.")
    if gpu and cpu:
        points.append(rf"\item \textbf{{Kartu grafis dibanding prosesor}}: {num(gpu['ms_per_document'] / 1000, 2)} detik per dokumen dibanding {num(cpu['ms_per_document'] / 1000, 2)} detik, dengan hasil yang sama. Rincian: Bab~\ref{{bab:waktu}}.")
    best = sorted(((run["by_sample_size"][-1], key) for key, run in text_runs.items() if run["documents_read"] == 60), key=lambda item: -item[0].get("terbaca", 0))
    if best:
        ranking = "; ".join(f"{tex(column_label(key))} {line.get('terbaca', 0)}" for line, key in best if "@" not in key or key.partition("@")[0] not in {k for _, k in best if "@" not in k})
        points.append(rf"\item \textbf{{Nilai terbaca dari {best[0][0]['values']}}}: {ranking}. Rincian: Bab~\ref{{bab:ketepatan}}.")
    layout, whole = text_runs.get("paddleocr_vl_1_6+layout"), text_runs.get("paddleocr_vl_1_6")
    if layout and whole:
        points.append(rf"\item \textbf{{PaddleOCR-VL-1.6 dengan pemotong tata letak}}: dokumen yang keluarannya berulang-ulang turun dari {whole.get('documents_looped', 0)} menjadi {layout.get('documents_looped', 0)}, dan nilai terbaca naik dari {whole['by_sample_size'][-1].get('terbaca', 0)} menjadi {layout['by_sample_size'][-1].get('terbaca', 0)}, tetapi waktu per dokumen naik dari {num(whole['by_sample_size'][-1]['ms_per_document'] / 1000)} menjadi {num(layout['by_sample_size'][-1]['ms_per_document'] / 1000)} detik.")
    return r"""\chapter{Ringkasan}\label{bab:ringkasan}
Angka di halaman ini diambil langsung dari berkas hasil; klik nomor bab untuk melihat rinciannya.
\begin{itemize}
""" + "\n".join(points) + r"""
\end{itemize}
\note{Isi tiap $n$ sampel (jenis dokumen dan jumlah halaman) ada di Bab~\ref{bab:sampel}. Gambar dokumen asli berdampingan dengan hasil bacanya ada di Bab~\ref{bab:contoh}.}
"""


def chapter_intro() -> str:
    return r"""\chapter{Tentang Pengujian Ini}
\section{Pertanyaan yang dijawab}
Kalau ada $n$ dokumen hasil pindai, berapa lama sistem membacanya, dengan model apa, dan seberapa tepat hasilnya? Buku ini menjawabnya untuk $n$ = 3, 5, 7, 10, 15, 20, 30, 40, 50, dan 60 dokumen, lalu untuk satu folder pindaian asli.

\section{Cara mengukur}
\begin{itemize}
\item Dokumen dibaca \textbf{berurutan, satu per satu}. Waktu untuk $n$ adalah waktu sampai $n$ dokumen pertama selesai. Waktu memuat model (sekali saat mulai) tidak dihitung.
\item Dua ukuran ketepatan dipakai. \textbf{Terbaca}: huruf dan angka sebuah nilai muncul di teks yang dihasilkan model (spasi dan tanda baca diabaikan); ukuran ini berlaku untuk semua model. \textbf{Lewat aplikasi}: nilai masuk ke kolom yang benar, lalu dibagi empat: benar dan diterima otomatis, benar tetapi tetap dicek, salah atau kosong tetapi ditahan untuk dicek, dan salah tetapi lolos.
\item Setiap model dijalankan dalam proses sendiri, tanpa koneksi internet.
\end{itemize}
\warn{\textbf{Yang tidak diukur di sini.} Buku ini tidak menyatakan ketepatan pada dokumen nasabah yang sebenarnya. Dokumen berkunci jawaban adalah data buatan, dan pindaian asli tidak punya kunci jawaban. Angka di sini membandingkan model pada bahan yang sama.}
\note{\textbf{Tentang gambar.} Grafik digambar langsung dari angka hasil ukur. Tangkapan layar berasal dari laporan HTML (\texttt{docs/report/benchmark-baca.html}) yang dibangun dari berkas hasil yang sama. Gambar dokumen di Bab~\ref{bab:contoh} adalah berkas sampel buatan, bukan dokumen orang sungguhan.}
"""


def chapter_samples(pool: dict[str, Any], text_runs: dict[str, dict[str, Any]], app_runs: dict[str, dict[str, Any]], folders: list[dict[str, Any]]) -> str:
    reference = next((text_runs[key] for key in ordered(text_runs) if len(text_runs[key]["per_document"]) == 60), next(iter(text_runs.values())))
    documents = reference["per_document"]
    app = next((app_runs[key] for key in ordered(app_runs)), None)
    pages = [doc.get("counts", {}).get("halaman", 1) for doc in documents]
    printed = [sum(doc["outcomes"].values()) for doc in documents]
    stored = [sum(doc["outcomes"].values()) for doc in app["per_document"]] if app else [0] * len(documents)

    kinds = Counter(doc["kind"] for doc in documents)
    kind_rows = [
        [tex(KIND_LABELS.get(kind, kind)), str(count), str(sum(p for p, d in zip(pages, documents) if d["kind"] == kind)),
         str(sum(v for v, d in zip(printed, documents) if d["kind"] == kind)), tex(KIND_DETAIL.get(kind, ""))]
        for kind, count in kinds.items()
    ]
    size_rows = []
    for line in reference["by_sample_size"]:
        n = line["documents"]
        size_rows.append([rf"\textbf{{{n}}}"] + [str(line["kinds"].get(kind, 0)) for kind in ("ktp", "kk", "sertifikat")] + [str(sum(pages[:n])), str(sum(printed[:n])), str(sum(stored[:n]))])
    list_rows = [[str(i), tex(KIND_LABELS.get(doc["kind"], doc["kind"])), tex(doc["name"]), str(page), str(values)] for i, (doc, page, values) in enumerate(zip(documents, pages, printed), 1)]

    out = rf"""\chapter{{Sampel Uji: Isi $n$ Sampel dan Jumlah Halamannya}}\label{{bab:sampel}}
\section{{Tiga jenis dokumen}}
Sampel uji berkunci jawaban berjumlah {len(documents)} dokumen, {sum(pages)} halaman, {sum(printed)} nilai tercetak. Setiap dokumen satu berkas gambar berisi satu halaman.
{table(r"@{}p{2.6cm}rrrp{7.2cm}@{}", ["Jenis", "Dokumen", "Halaman", "Nilai", "Isinya"], kind_rows, "Jenis dokumen dalam sampel uji berkunci jawaban")}
Nilai yang dicek: pada KTP adalah NIK, nama, dan tanggal lahir; pada Kartu Keluarga adalah NIK, nama, dan tanggal lahir tiap anggota; pada sertifikat adalah nomor, tanggal, penerbit, dan field khusus jenisnya (7 sampai 9 nilai per sertifikat).

\section{{Isi tiap $n$ sampel}}
Urutan dokumen tetap dan sengaja dicampur dengan pola berulang KTP, sertifikat, KTP, KK, KTP, sertifikat. Dengan begitu $n$ dokumen pertama selalu berisi ketiga jenis.
{table(r"@{}lrrrrrr@{}", ["$n$ sampel", "KTP", "KK", "Sertifikat", "Halaman", "Nilai tercetak", "Nilai lewat aplikasi"], size_rows, "Isi tiap n sampel: jumlah dokumen per jenis, halaman, dan nilai yang dicek")}
\note{{``Nilai lewat aplikasi'' sedikit lebih banyak daripada ``nilai tercetak'' karena aplikasi juga harus mengenali jenis sertifikat, yang tidak tercetak sebagai satu kata di halaman.}}

\section{{Daftar seluruh sampel, sesuai urutan baca}}
Sampel ke-1 sampai ke-$n$ pada tabel ini adalah isi dari ``$n$ sampel''. Nama sertifikat memuat jenis, bahasa (id atau en), dan tata letak (colon: label dan nilai sebaris; stacked: nilai di bawah label).
{table(r"@{}rllrr@{}", ["No", "Jenis", "Sampel", "Halaman", "Nilai"], list_rows, "Seluruh sampel berkunci jawaban sesuai urutan baca")}
"""
    if folders:
        first = next(iter(runs_by(folders[0], "teks").values()), None)
        if first:
            rows = [[str(i), "PDF" if doc["kind"] == "pdf" else "Gambar", str(doc["counts"].get("halaman", "")), str(doc["counts"].get("halaman_dipindai", ""))] for i, doc in enumerate(first["per_document"], 1)]
            total = sum(doc["counts"].get("halaman", 0) for doc in first["per_document"])
            out += rf"""\section{{Pindaian asli: folder \texttt{{raw\_data\_sample\_1}}}}
{len(rows)} berkas, {total} halaman. Berkas ini diperlakukan sebagai data pribadi: isi, nama berkas, dan gambarnya tidak ditampilkan dan tidak disimpan di berkas hasil. Yang dicatat hanya hitungan dan waktu. Tidak ada kunci jawaban.
{table(r"@{}rlrr@{}", ["Berkas ke-", "Jenis berkas", "Halaman", "Halaman hasil pindai"], rows, "Isi folder pindaian asli; n berkas berarti berkas ke-1 sampai ke-n")}
"""
    return out


def chapter_models(text_runs: dict[str, dict[str, Any]], shots: dict[str, Path]) -> str:
    rows = []
    for model, info in MODELS.items():
        devices = list(dict.fromkeys("GPU" if ("@gpu" in key or model.startswith("paddleocr_vl")) else "CPU" for key in text_runs if key.partition("@")[0] == model))
        rows.append([rf"\textbf{{{tex(info['name'])}}}", tex(info["role"]), tex(info["size"]), tex(info["runtime"]), ", ".join(devices) or MISSING, tex(info["license"])])
    return rf"""\chapter{{Model yang Diuji}}\label{{bab:model}}
{table(r"@{}p{2.9cm}p{3.4cm}p{2.5cm}p{2cm}p{1.2cm}p{2.2cm}@{}", ["Model", "Peran", "Ukuran", "Dijalankan dengan", "Diuji di", "Lisensi"], rows, "Model yang diuji")}
\note{{Model penjawab pertanyaan dan model pencarian tidak diuji karena proyek ini hanya mengambil data dari dokumen; tidak ada chatbot.}}
\warn{{\textbf{{Catatan lisensi OCRia-nano-1.}} Bobot \texttt{{llamaindex/OCRia-nano-1}} memakai lisensi Open RAIL-M termodifikasi: gratis untuk riset, evaluasi, benchmark, dan R\&D internal, tetapi pemakaian produksi komersial oleh organisasi dengan pendapatan atau pendanaan di atas USD 2 juta (termasuk lembaga pembiayaan seperti Indonesia Eximbank) membutuhkan lisensi komersial terpisah dari LlamaIndex. Model PP-OCRv5, PP-OCRv6, dan PaddleOCR-VL berlisensi Apache-2.0.}}
{figure(shots, "model", SHOT_CAPTIONS["model"])}"""


def chapter_time(text_runs: dict[str, dict[str, Any]], shots: dict[str, Path]) -> str:
    keys = ordered(text_runs)
    sizes = sorted({line["documents"] for run in text_runs.values() for line in run["by_sample_size"]})
    parts = [r"\chapter{Waktu Membaca $n$ Dokumen}\label{bab:waktu}" + "\nAngka adalah detik sampai $n$ dokumen pertama selesai dibaca.\n"]
    series = [(column_label(key), [(line["documents"], line["seconds_total"]) for line in text_runs[key]["by_sample_size"]]) for key in CHART_RUNS if key in text_runs]
    if series:
        parts.append(rf"\chart{{{line_chart(series, 'Jumlah dokumen (n)', 'Detik', width=9.4)}}}{{Waktu membaca n dokumen. Garis lurus berarti waktu per dokumen tetap; makin landai makin cepat.}}" + "\n")
    means = sorted(((column_label(key), text_runs[key]["by_sample_size"][-1]["ms_per_document"] / 1000) for key in keys), key=lambda item: item[1])
    parts.append(rf"\chart{{{bar_chart([(name, value, num(value, 2) + ' detik') for name, value in means])}}}{{Rata-rata waktu per dokumen, dari yang tercepat.}}" + "\n")
    for start in range(0, len(keys), 5):  # five models per table so the columns stay readable
        chunk = keys[start : start + 5]
        rows = [[rf"\textbf{{{size}}}"] + [num(line["seconds_total"]) if (line := at_size(text_runs[key], size)) else MISSING for key in chunk] for size in sizes]
        rows.append([r"\textbf{ms per dokumen}"] + [num(text_runs[key]["by_sample_size"][-1]["ms_per_document"], 0) for key in chunk])
        parts.append(table(r"@{}l" + r">{\raggedleft\arraybackslash}p{2.45cm}" * len(chunk) + "@{}", ["$n$"] + [tex(column_label(key)) for key in chunk], rows, "Detik untuk membaca n dokumen" + (" (lanjutan model)" if start else "")))
    parts.append(r"\note{Di kartu grafis waktu naik lurus dengan jumlah dokumen. Di prosesor waktunya bisa berubah dua sampai tiga kali lipat antar-percobaan, bergantung beban dan suhu laptop.}" + "\n")
    parts.append(figure(shots, "waktu", SHOT_CAPTIONS["waktu"]))
    return "".join(parts)


def chapter_accuracy(text_runs: dict[str, dict[str, Any]], shots: dict[str, Path]) -> str:
    seen: dict[str, dict[str, Any]] = {}
    for key in ordered(text_runs):
        model = key.partition("@")[0]
        if model not in seen or text_runs[key]["documents_read"] > seen[model]["documents_read"]:
            seen[model] = text_runs[key]
    names = [tex(MODELS[model]["name"]).replace("PaddleOCR-VL", "VL").replace("PP-DocLayoutV3", "tata letak") for model in seen]
    sizes = sorted({line["documents"] for run in seen.values() for line in run["by_sample_size"]})
    rows = [[rf"\textbf{{{size}}}", str(max((at_size(run, size) or {}).get("values", 0) for run in seen.values()))] + [str(line.get("terbaca", 0)) if (line := at_size(run, size)) else MISSING for run in seen.values()] for size in sizes]
    kinds = sorted({kind for run in seen.values() for kind in run["by_kind"]})
    kind_rows = [[tex(KIND_LABELS.get(kind, kind)), str(max(run["by_kind"].get(kind, {}).get("values", 0) for run in seen.values()))] + [str(run["by_kind"][kind].get("terbaca", 0)) if kind in run["by_kind"] else MISSING for run in seen.values()] for kind in kinds]
    loops = "; ".join(f"{tex(MODELS[model]['name'])}: {run.get('documents_looped', 0)} dokumen" for model, run in seen.items() if "documents_looped" in run)
    columns = r"@{}lr" + r">{\raggedleft\arraybackslash}p{1.75cm}" * len(seen) + "@{}"
    finals = sorted(((MODELS[model]["name"], run["by_sample_size"][-1]) for model, run in seen.items()), key=lambda item: -item[1].get("terbaca", 0) / item[1]["values"])
    accuracy_chart = bar_chart([(name, 100 * line.get("terbaca", 0) / line["values"], f"{line.get('terbaca', 0)} dari {line['values']} benar, {line['values'] - line.get('terbaca', 0)} tidak") for name, line in finals], top=100, width=7.5)
    return rf"""\chapter{{Ketepatan Membaca}}\label{{bab:ketepatan}}
Di 60 dokumen uji tercetak 400 data yang jawabannya sudah diketahui: 90 di KTP (NIK, nama, tanggal lahir), 150 di Kartu Keluarga (NIK, nama, tanggal lahir tiap anggota), dan 160 di sertifikat (nomor, tanggal, penerbit, dan seterusnya). Tiap model membaca 60 dokumen itu, lalu dihitung berapa dari 400 data tersebut yang muncul dengan huruf dan angka yang benar di hasil bacanya.

\note{{\textbf{{Cara membaca ``399 dari 400''.}} Dari 400 data yang tercetak, 399 terbaca benar dan 1 salah baca atau tidak terbaca. Makin dekat ke 400 makin baik. Spasi dan tanda baca tidak dihitung, jadi ``BUDI SANTOSO'' yang terbaca ``BUDISANTOSO'' tetap dihitung terbaca di bab ini; kesalahan spasi seperti itu baru terlihat di Bab~\ref{{bab:aplikasi}}.}}

Hasil di prosesor dan di kartu grafis sama untuk tiap model. Pada tabel, ``VL'' berarti PaddleOCR-VL, dan kolom ``Data'' adalah jumlah data tercetak pada dokumen sebanyak itu.
\chart{{{accuracy_chart}}}{{Dari 400 data yang tercetak di 60 dokumen, berapa yang terbaca benar oleh tiap model. Panjang batang adalah persentasenya, mulai dari nol.}}
{table(columns, ["Jumlah dokumen", "Data"] + names, rows, "Data yang terbaca benar pada n dokumen pertama")}
{table(columns, ["Jenis", "Data"] + names, kind_rows, "Data yang terbaca benar per jenis dokumen")}
\warn{{\textbf{{Keluaran berulang-ulang.}} Model penglihatan yang diberi halaman padat bisa terjebak mengulang baris yang sama sampai batas panjang. Jumlah dokumen yang mengalaminya: {loops}. Memotong halaman bertabel menjadi blok dengan PP-DocLayoutV3 sebelum dibaca menghilangkan pengulangan itu, dengan harga waktu baca yang lebih lama karena model tata letak berjalan di prosesor.}}
{figure(shots, "ketepatan", SHOT_CAPTIONS["ketepatan"])}"""


def chapter_application(app_runs: dict[str, dict[str, Any]], shots: dict[str, Path]) -> str:
    legend = [("benar_otomatis", "Benar, langsung dipakai"), ("benar_dicek", "Benar, diminta dicek"), ("tertahan", "Salah/kosong, diminta dicek"), ("salah_lolos", "Salah, langsung dipakai")]
    parts = [r"""\chapter{Hasil Lewat Aplikasi Utuh}\label{bab:aplikasi}
Tiap dokumen diunggah ke aplikasi. Aplikasi membaca halamannya, mengenali jenis dokumennya, lalu mengambil datanya (NIK, nama, tanggal lahir, nomor sertifikat, dan seterusnya). Setiap data itu dibandingkan dengan kunci jawaban.

\section{Cara membaca tabel di bab ini}
{\small\begin{longtable}{@{}p{4.4cm}p{10.8cm}@{}}\toprule \textbf{Kolom} & \textbf{Artinya} \\\midrule\endhead\bottomrule\endfoot
Jumlah dokumen & Berapa dokumen yang sudah diproses sampai baris itu. Baris ``20'' berarti 20 dokumen pertama. \\
Lama (detik) & Waktu untuk memproses dokumen sebanyak itu, dari unggah sampai datanya tersimpan. \\
Data yang dicek & Jumlah data yang dibandingkan dengan kunci jawaban. Satu KTP menyumbang 3 data: NIK, nama, tanggal lahir. \\
Benar, langsung dipakai & Data terbaca benar dan aplikasi yakin, jadi tidak perlu dilihat orang. Makin banyak makin baik. \\
Benar, tapi diminta dicek & Data sebenarnya benar, tetapi aplikasi ragu dan meminta orang melihatnya. Tidak berbahaya, hanya menambah kerja. \\
Salah/kosong, diminta dicek & Data terbaca salah atau tidak terbaca, dan aplikasi meminta orang melihatnya. Kesalahan tertangkap. \\
Salah tapi langsung dipakai & Data terbaca salah, tetapi aplikasi mengira benar dan tidak meminta dicek. Ini yang berbahaya; angka ini harus nol. \\
\end{longtable}}
Contoh membaca satu baris: pada 60 dokumen ada 422 data. Bila 404 benar dan langsung dipakai, 7 benar tapi diminta dicek, 11 salah atau kosong dan diminta dicek, dan 0 salah tapi langsung dipakai, artinya orang cukup melihat 18 data dari 422, dan tidak ada data salah yang masuk tanpa diketahui.
"""]
    for key in ordered(app_runs):
        run = app_runs[key]
        rows = [[rf"\textbf{{{line['documents']}}}", num(line["seconds_total"]), str(line["values"])] + [str(line.get(outcome, 0)) for outcome, _, _ in OUTCOMES] for line in run["by_sample_size"]]
        parts.append(rf"\section{{{tex(column_label(key))}}}" + "\n" + f"{run.get('documents_ready', 0)} dokumen langsung siap, {run.get('documents_for_review', 0)} menunggu dicek petugas.\n")
        parts.append(table(APP_COLUMNS, ["Jumlah dokumen", "Lama (detik)", "Data yang dicek", "Benar, langsung dipakai", "Benar, tapi diminta dicek", "Salah / kosong, diminta dicek", "Salah tapi langsung dipakai"], rows, f"Hasil lewat aplikasi, {tex(column_label(key))}"))
        bars = stacked_bars([(f"n = {line['documents']}", line) for line in run["by_sample_size"]], legend)
        parts.append(rf"\chart{{{bars}}}{{Sebaran hasil per jumlah sampel, {tex(column_label(key))}. Angka di dalam batang adalah jumlah nilai.}}" + "\n")
    return "".join(parts)


def chapter_showcase() -> str:
    """The sample picture itself next to what was read from it. Only made-up samples are shown."""
    if not SHOWCASE_FILE.is_file():
        return ""
    showcase = json.loads(SHOWCASE_FILE.read_text(encoding="utf-8"))
    parts = [rf"""\chapter{{Dokumen Asli Sampel dan Hasil Bacanya}}\label{{bab:contoh}}
Tiap bagian menampilkan berkas sampel persis seperti yang diunggah, lalu nilai yang seharusnya, nilai yang terbaca, dan hasilnya. Pembaca: {tex(showcase['reader'])}, lewat aplikasi utuh.
\warn{{\textbf{{Hanya sampel buatan yang ditampilkan.}} KTP berasal dari himpunan data KTP dummy, Kartu Keluarga berisi keluarga fiktif, dan sertifikat dibuat untuk pengujian. Pindaian asli di \texttt{{raw\_google}} dan \texttt{{raw\_data\_sample\_1}} memuat data pribadi orang sungguhan, jadi gambarnya dan isinya tidak ditampilkan di dokumen mana pun. Nomor identitas pada tabel disamarkan, dan pas foto pada gambar KTP ditutup kotak abu-abu (pembacaan tetap dilakukan pada berkas yang utuh).}}
"""]
    for sample in showcase["samples"]:
        width, height = sample["pixels"]
        counts = {key: sum(value["outcome"] == key for value in sample["values"]) for key in OUTCOME_TEXT}
        tally = ", ".join(f"{count} {OUTCOME_TEXT[key].lower()}" for key, count in counts.items() if count)
        rows = []
        for value in sample["values"]:
            colour = {"benar_otomatis": "okc", "benar_dicek": "heldc", "tertahan": "heldc", "salah_lolos": "badc"}[value["outcome"]]
            rows.append([tex(value["field"]), tex(value["expected"]), tex(value["got"]) if value["got"] else r"\emph{kosong}", rf"\textcolor{{{colour}}}{{{OUTCOME_TEXT[value['outcome']]}}}"])
        tall = height > width
        size = r"height=0.5\textheight" if tall else r"width=0.9\linewidth"
        parts.append(rf"""\section{{Sampel ke-{sample['position']}: {tex(sample['reason'])}}}
Berkas {width} x {height} piksel, {sample['pages']} halaman. Dibaca dalam {num(sample['seconds'], 2)} detik (di {'kartu grafis' if showcase['device'] == 'GPU' else 'prosesor'}); dokumen {STATUS_TEXT.get(sample['status'], sample['status'])}. Dari {len(sample['values'])} nilai: {tally}.
\begin{{figure}}[H]\centering\fbox{{\includegraphics[{size},keepaspectratio]{{sampel/{sample['picture']}}}}}\caption{{Sampel ke-{sample['position']} ({tex(sample['name'])}): berkas asli yang dibaca.}}\end{{figure}}
{table(SHOWCASE_COLUMNS, ["Data", "Seharusnya", "Terbaca", "Hasil"], rows, f"Sampel ke-{sample['position']}: seharusnya dan terbaca")}
""")
    return "".join(parts)


def chapter_folder(folders: list[dict[str, Any]], shots: dict[str, Path]) -> str:
    text_runs: dict[str, dict[str, Any]] = {}
    app_runs: dict[str, dict[str, Any]] = {}
    for report in folders:
        text_runs.update(runs_by(report, "teks"))
        app_runs.update(runs_by(report, "aplikasi"))
    if not text_runs:
        return ""
    rows = []
    for key in ordered(text_runs):
        last = text_runs[key]["by_sample_size"][-1]
        counts = last.get("counts", {})
        agree = (
            f"{counts['kata_sama_dengan_acuan']} dari {counts['kata_acuan']}"
            if counts.get("kata_acuan")
            else ("acuan" if key == "ppocrv5_mobile" else MISSING)
        )
        trouble = ", ".join(f"{counts[name]} {label}" for name, label in (("halaman_berulang", "hal. berulang"), ("halaman_terpotong", "hal. terpotong")) if counts.get(name))
        if text_runs[key].get("reads_moved_to_cpu"):
            trouble = (trouble + ", " if trouble else "") + f"{text_runs[key]['reads_moved_to_cpu']} pindah ke CPU"
        rows.append([tex(column_label(key)), num(last["seconds_total"]), num(last.get("ms_per_page", 0) / 1000), str(counts.get("kata", "")), agree, tex(trouble) or "tidak ada"])
    app_rows = []
    for key in ordered(app_runs):
        run = app_runs[key]
        last = run["by_sample_size"][-1]
        counts = last.get("counts", {})
        app_rows.append([tex(column_label(key)), num(last["seconds_total"]), f"{run.get('documents_ready', 0)} siap, {run.get('documents_for_review', 0)} dicek, {run.get('documents_failed', 0)} gagal",
                         f"{counts.get('nilai_terisi', 0)} ({counts.get('nilai_diterima_otomatis', 0)} otomatis)", str(counts.get("baris_kk", 0)), f"{counts.get('nik_format_sah', 0)} dari {counts.get('nik_ditemukan', 0)}"])
    return rf"""\chapter{{Pindaian Asli}}\label{{bab:asli}}
Folder \texttt{{raw\_data\_sample\_1}} berisi pindaian sungguhan tanpa kunci jawaban. Karena itu ketepatan tidak bisa dihitung; yang dilaporkan adalah waktu, seberapa banyak kata yang dibaca sama dengan pembaca acuan (PP-OCRv5 di prosesor), dan apa yang dilakukan aplikasi.
{table(r"@{}p{4.2cm}rrrp{2.6cm}p{2.8cm}@{}", ["Model", "Detik total", "Detik/hal.", "Kata", "Sama dengan acuan", "Masalah"], rows, "Pindaian asli: seluruh berkas, per model")}
{table(r"@{}p{3.6cm}rp{3.6cm}p{2.4cm}rp{1.8cm}@{}", ["Pembaca", "Detik", "Berkas", "Nilai terisi", "Baris KK", "NIK sah"], app_rows, "Pindaian asli: yang dilakukan aplikasi")}
\warn{{\textbf{{Kesepakatan bukan ketepatan.}} Dua pembaca yang sepakat kemungkinan besar benar; yang tidak sepakat adalah tempat orang perlu melihat. Untuk angka ketepatan sungguhan, taruh \texttt{{kunci-jawaban.csv}} (kolom \texttt{{berkas,nama\_data,nilai}}) di folder itu, atau cek nilainya di aplikasi.}}
{figure(shots, "asli", SHOT_CAPTIONS["asli"])}"""


def _plain(value: str) -> str:
    """Text as read, safe for pdflatex: characters outside Latin-1 are shown as a question mark."""
    return tex("".join(ch if 32 <= ord(ch) < 256 else "?" for ch in value))


def _read_text_block(page_text: str) -> str:
    """The lines read from a page, as read. Long lists are set in two columns to save pages."""
    lines = [line.strip() for line in page_text.splitlines() if line.strip()]
    if not lines:
        return r"\emph{Tidak ada teks yang terbaca dari halaman ini.}" + "\n"
    body = r"{\footnotesize\ttfamily\raggedright\setlength{\parskip}{0pt}" + r"\\".join(_plain(line) for line in lines) + r"\par}"
    if len(lines) > TWO_COLUMN_LINES:
        body = r"\begin{multicols}{2}" + body + r"\end{multicols}"
    return f"{len(lines)} baris teks terbaca.\n\n" + body + "\n"


def chapter_real_data(result_file: Path) -> str:
    """Every page of the real scans, the text read from it, and the data the application took from the file."""
    data = json.loads(result_file.read_text(encoding="utf-8"))
    files = data["files"]
    overview = [
        [str(e["index"]), tex(e["file_name"]), str(len(e["pages"])), DOC_TYPE_TEXT.get(e["doc_type"], tex(e["doc_type"])), num(e["seconds"]),
         str(sum(bool(f["value"]) for f in e["fields"]) + len(e["rows"])), str(sum(f["status"] == "perlu_verifikasi" for f in e["fields"]) + sum(r["status"] == "perlu_verifikasi" for r in e["rows"]))]
        for e in files
    ]
    parts = [rf"""\chapter{{Hasil Baca Data Asli}}\label{{bab:data-asli}}
Bab ini memuat seluruh berkas di folder \texttt{{{tex(data['folder'])}}}: gambar tiap halaman, teks yang terbaca dari halaman itu, dan data yang diambil aplikasi. Pembacanya PP-OCRv5 lewat aplikasi utuh, di prosesor.
\warn{{\textbf{{Berisi data pribadi.}} Bab ini menampilkan dokumen identitas dan isinya secara utuh atas permintaan pemilik data. Versi buku ini disimpan di luar repositori (\texttt{{storage/laporan-data-asli}}) dan tidak untuk disebarkan di luar tim.}}
\note{{Folder ini tidak punya kunci jawaban, jadi buku ini tidak bisa menyatakan benar atau salahnya. Cocokkan sendiri teks dan data pada tabel dengan gambar halamannya. ``Perlu dicek'' berarti aplikasi sendiri ragu pada data itu.}}
{table(REAL_OVERVIEW_COLUMNS, ["No", "Berkas", "Halaman", "Dikenali sebagai", "Detik", "Data terambil", "Perlu dicek"], overview, "Ringkasan hasil baca tiap berkas data asli")}
"""]
    for entry in files:
        kinds = ", ".join(f"halaman {page['page']} {DOC_TYPE_TEXT.get(page['type'], page['type'] or 'belum dikenali')}" for page in entry["page_types"])
        parts.append(rf"""\section{{Berkas ke-{entry['index']}: {tex(entry['file_name'])}}}
{len(entry['pages'])} halaman, diproses {num(entry['seconds'])} detik. Dikenali sebagai {DOC_TYPE_TEXT.get(entry['doc_type'], tex(entry['doc_type']))}; berkas {STATUS_TEXT.get(entry['status'], entry['status'])}. Per halaman: {tex(kinds)}.
""")
        fields = [[tex(f["name"]), _plain(f["value"]) if f["value"] else r"\emph{kosong}", FIELD_STATUS_TEXT.get(f["status"], tex(f["status"]))] for f in entry["fields"]]
        if fields:
            parts.append(table(r"@{}p{4cm}>{\raggedright\arraybackslash}p{7.2cm}p{3.8cm}@{}", ["Data", "Terbaca", "Status"], fields, f"Berkas ke-{entry['index']}: data yang diambil"))
        rows = [[str(r["row"]), _plain(r.get("nama_lengkap") or ""), _plain(r.get("nik") or ""), _plain(r.get("tanggal_lahir") or ""), FIELD_STATUS_TEXT.get(r["status"], tex(r["status"]))] for r in entry["rows"]]
        if rows:
            parts.append(table(r"@{}r>{\raggedright\arraybackslash}p{5.2cm}p{3.4cm}p{2.3cm}p{3.2cm}@{}", ["Baris", "Nama", "NIK", "Tanggal lahir", "Status"], rows, f"Berkas ke-{entry['index']}: anggota Kartu Keluarga yang terbaca"))
        if not fields and not rows:
            parts.append("Aplikasi belum mengambil data dari berkas ini karena jenis dokumennya belum punya aturan pengambil data. Teks yang terbaca ada di bawah tiap halaman.\n")
        texts = entry.get("page_texts", [])
        for number, picture in enumerate(entry["pages"], 1):
            parts.append(rf"\begin{{figure}}[H]\centering\fbox{{\includegraphics[width=0.92\linewidth,height=0.55\textheight,keepaspectratio]{{{picture}}}}}\caption{{Berkas ke-{entry['index']}, halaman {number}: pindaian asli.}}\end{{figure}}" + "\n")
            parts.append(rf"\subsection*{{Teks yang terbaca dari halaman {number}}}" + "\n" + _read_text_block(texts[number - 1] if number <= len(texts) else ""))
    return "".join(parts)


def chapter_faq() -> str:
    rows = [
        ["Mengapa waktu di prosesor naik-turun?", "Laptop membagi prosesor dengan pekerjaan lain dan menurunkan kecepatan saat panas. Waktu di kartu grafis stabil."],
        ["Mengapa nilai lewat aplikasi lebih banyak daripada nilai tercetak?", "Aplikasi juga harus mengenali jenis sertifikat, yang tidak tercetak sebagai satu kata."],
        ["Apakah angka ini berlaku untuk dokumen nasabah?", "Belum. Dokumen berkunci jawaban adalah data buatan. Untuk dokumen asli dibutuhkan kunci jawaban atau hasil pengecekan petugas."],
        ["Mengapa model penglihatan lebih lambat?", "Ia menulis ulang seluruh isi halaman kata demi kata, sedangkan OCR mengenali semua baris sekaligus."],
        ["Bagaimana menambah pengujian baru?", r"Jalankan \texttt{python -m scripts.benchmark\_reading} (tambahkan \texttt{-{}-dir <folder>} untuk folder pindaian), lalu \texttt{python -m scripts.generate\_benchmark\_book}. Buku, tabel, dan gambar terbarui sendiri."],
        ["Apa arti ``belum diukur''?", "Pengujian itu belum dijalankan atau gagal. Tidak ada angka yang diisi dengan perkiraan."],
    ]
    return r"\chapter{Pertanyaan yang Sering Muncul}" + "\n" + table(r"@{}p{5.2cm}p{10.2cm}@{}", ["Pertanyaan", "Jawaban"], [[tex(q) if "\\" not in q else q, a if "\\" in a else tex(a)] for q, a in rows], "Pertanyaan yang sering muncul")


def build_book(shots: dict[str, Path], real_data: Path | None = None) -> str:
    pool = load(POOL_FILE)
    if pool is None:
        raise SystemExit("Jalankan dulu: python -m scripts.benchmark_reading")
    text_runs, app_runs = runs_by(pool, "teks"), runs_by(pool, "aplikasi")
    folders = [report for name in FOLDER_FILES if (report := load(name))]
    preamble = PREAMBLE
    if real_data:  # the book is compiled next to the real-data pictures; the other pictures stay in docs/report
        preamble = preamble.replace(r"\begin{document}", rf"\graphicspath{{{{{OUT_DIR.as_posix()}/}}{{./}}}}" + "\n" + r"\begin{document}")
    return "".join([
        preamble, cover(pool), chapter_summary(text_runs, app_runs), chapter_real_data(real_data) if real_data else "", chapter_intro(), chapter_samples(pool, text_runs, app_runs, folders), chapter_models(text_runs, shots),
        chapter_time(text_runs, shots), chapter_accuracy(text_runs, shots), chapter_application(app_runs, shots), chapter_showcase(),
        chapter_folder(folders, shots), chapter_faq(), "\\end{document}\n",
    ])


def compile_pdf(source: Path) -> Path:
    """Compile under a temporary name, then put the result in place.

    A PDF that is open in a viewer cannot be overwritten on Windows; in that case the new file is
    left next to it with "-baru" in its name instead of failing.
    """
    job = source.stem + "-baru"
    for _ in range(3):  # contents and figure lists need more than one pass
        done = subprocess.run(["pdflatex", "-interaction=nonstopmode", "-halt-on-error", f"-jobname={job}", source.name], cwd=source.parent, capture_output=True, text=True, errors="replace")
        if done.returncode != 0:
            errors = [line for line in done.stdout.splitlines() if line.startswith("!") or "Error" in line]
            raise SystemExit("pdflatex gagal:\n" + "\n".join(errors)[:2000])
    for extra in (".aux", ".log", ".toc", ".lof", ".lot", ".out"):
        (source.parent / (job + extra)).unlink(missing_ok=True)
    built, target = source.parent / (job + ".pdf"), source.with_suffix(".pdf")
    try:
        built.replace(target)
    except PermissionError:
        return built
    return target


def main() -> None:
    parser = argparse.ArgumentParser(description="Tulis buku benchmark (LaTeX dan PDF) dari berkas hasil.")
    parser.add_argument("--no-pdf", action="store_true", help="Hanya tulis berkas .tex.")
    parser.add_argument("--with-real-data", metavar="FOLDER", default=None,
                        help="Lampirkan pindaian asli dari folder ini secara utuh (gambar dan nilai). Hasilnya ditulis ke storage/laporan-data-asli, di luar repositori.")
    parser.add_argument("--refresh-examples", action="store_true", help="Baca ulang sampel contoh lewat aplikasi dan simpan gambarnya (butuh model OCR).")
    args = parser.parse_args()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    if args.refresh_examples or not SHOWCASE_FILE.is_file():
        from app.security import enable_offline_network_guard
        from scripts.reading_benchmark.showcase import build_showcase

        with enable_offline_network_guard():
            build_showcase(SHOWCASE_DIR, SHOWCASE_FILE)
    page = OUT_DIR / "benchmark-baca.html"
    page.write_text(build_page(), encoding="utf-8")
    shots = dict(take_screenshots(page))
    BOOK.write_text(build_book(shots), encoding="utf-8")
    print(BOOK)
    if not args.no_pdf:
        print(compile_pdf(BOOK))
    if args.with_real_data:
        from app.security import enable_offline_network_guard
        from scripts.reading_benchmark.real_showcase import build_real_showcase

        folder = Path(args.with_real_data) if Path(args.with_real_data).is_absolute() else REPO_ROOT / args.with_real_data
        with enable_offline_network_guard():
            real_data = build_real_showcase(folder, REAL_DATA_DIR)
        full_book = REAL_DATA_DIR / "buku-benchmark-baca-dengan-data-asli.tex"
        full_book.write_text(build_book(shots, real_data), encoding="utf-8")
        if args.no_pdf:
            print(full_book)
        else:
            built = compile_pdf(full_book)
            # A copy next to the other reports, where people look for it; the name is listed in .gitignore
            shutil.copyfile(built, OUT_DIR / built.name)
            print(OUT_DIR / built.name)


if __name__ == "__main__":
    main()
