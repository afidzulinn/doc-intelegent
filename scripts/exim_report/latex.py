"""LaTeX building blocks: escaping, Indonesian number format, charts, and the document preamble."""

from __future__ import annotations

from typing import Any


def tex(value: Any) -> str:
    out = str(value)
    for a, b in (
        ("\\", "\\textbackslash{}"), ("&", "\\&"), ("%", "\\%"), ("$", "\\$"), ("#", "\\#"),
        ("_", "\\_"), ("{", "\\{"), ("}", "\\}"), ("~", "\\textasciitilde{}"), ("^", "\\textasciicircum{}"),
    ):
        out = out.replace(a, b) if a != "\\" else out.replace(a, "\x00")
    return out.replace("\x00", "\\textbackslash{}")


def num(value: float, digits: int = 1) -> str:
    """Indonesian number format: decimal comma, thousands dot."""
    text = f"{value:,.{digits}f}"
    return text.replace(",", "\x00").replace(".", ",").replace("\x00", ".")


def pct(part: float, whole: float) -> str:
    return f"{num(100 * part / whole, 1)}\\%" if whole else "-"


def frac(text_value: str) -> str:
    """'29/30' -> '29 dari 30'."""
    a, _, b = text_value.partition("/")
    return f"{a} dari {b}" if b else text_value


def missing(name: str) -> str:
    return f"\\emph{{Belum diukur: berkas \\texttt{{{tex(name)}}} belum ada.}}\n"


def bar_chart(title: str, bars: list[tuple[str, float, str]], unit: str) -> str:
    """Horizontal bars in plain TikZ (the report must compile without pgfplots)."""
    top = max(v for _, v, _ in bars) or 1.0
    width = 8.5
    lines = []
    for i, (label, value, shade) in enumerate(bars):
        y = -i * 0.8
        length = max(0.05, width * value / top)
        lines.append(f"\\node[anchor=east, font=\\small] at (-0.15,{y:.2f}) {{{label}}};")
        lines.append(f"\\fill[{shade}] (0,{y - 0.25:.2f}) rectangle ({length:.2f},{y + 0.25:.2f});")
        lines.append(f"\\node[anchor=west, font=\\small] at ({length + 0.1:.2f},{y:.2f}) {{{num(value, 1)} {unit}}};")
    body = "\n".join(lines)
    return f"""\\begin{{figure}}[H]
\\centering
\\begin{{tikzpicture}}
{body}
\\end{{tikzpicture}}
\\caption{{{title}}}
\\end{{figure}}
"""


PREAMBLE = r"""% Dibuat otomatis oleh scripts/generate_exim_report.py dari benchmarks/results/*.json.
% Jangan sunting angka di sini dengan tangan; jalankan ulang skripnya.
\documentclass[11pt,a4paper]{article}
\usepackage[T1]{fontenc}
\usepackage[utf8]{inputenc}
\usepackage{lmodern}
\usepackage[a4paper,margin=2.4cm]{geometry}
\usepackage{microtype}
\usepackage{parskip}
\usepackage{booktabs}
\usepackage{tabularx}
\usepackage{longtable}
\usepackage{array}
\usepackage{float}
\usepackage{enumitem}
\usepackage{xcolor}
\usepackage{tikz}
\usepackage{caption}
\usepackage{fancyhdr}
\usepackage[hidelinks]{hyperref}
\IfFileExists{indonesian.ldf}{\usepackage[indonesian]{babel}}{%
  \renewcommand{\contentsname}{Daftar Isi}%
  \renewcommand{\tablename}{Tabel}%
  \renewcommand{\figurename}{Gambar}%
  \renewcommand{\appendixname}{Lampiran}%
}
% Indonesian text with English hyphenation patterns breaks words badly; prefer loose lines
\hyphenpenalty=6000
\tolerance=3000
\emergencystretch=3em
\setlist{itemsep=2pt, topsep=4pt}
\captionsetup{font=small, labelfont=bf, skip=6pt}
\renewcommand{\arraystretch}{1.18}
\newcommand{\wajib}{\textsuperscript{\textbf{W}}}
\newcommand{\sensitif}{\textsuperscript{\textbf{S}}}
\newenvironment{catatan}{\par\medskip\noindent\begin{minipage}{\textwidth}\hrule\smallskip\small}{\smallskip\hrule\end{minipage}\par\medskip}
\pagestyle{fancy}
\fancyhf{}
\fancyhead[L]{\small Laporan Uji DocIntel Lokal}
\fancyhead[R]{\small Disiapkan untuk Indonesia Eximbank}
\fancyfoot[C]{\small\thepage}
\renewcommand{\headrulewidth}{0.3pt}
"""


WAJIB = "\\wajib{}"


SENSITIF = "\\sensitif{}"
