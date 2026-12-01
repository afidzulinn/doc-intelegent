"""Build the LaTeX test report for Indonesia Eximbank from the measured result files.

Every number comes from benchmarks/results/*.json or the certificate schemas; a missing file shows
a visible "belum diukur" note instead of a guessed number. Modules:

* data.py: result files, the test machine, values measured by hand
* latex.py: escaping, number format, chart and preamble
* overview.py, extraction.py, runtime.py: one function per report section
* appendix.py: field schemas, glossary, how to repeat the measurements
"""

from __future__ import annotations

from scripts.exim_report.appendix import appendix_glossary, appendix_repro, appendix_schemas
from scripts.exim_report.data import REPORT_DATE, load
from scripts.exim_report.latex import PREAMBLE
from scripts.exim_report.extraction import section_certificates, section_identity, section_messy, section_real
from scripts.exim_report.overview import (
    section_documents,
    section_hardware,
    section_limits,
    section_pilot,
    section_security,
    section_summary,
)
from scripts.exim_report.runtime import section_speed


def build_report(tests_passed: int | None = None, tests_total: int | None = None) -> str:
    base = load("baseline-61.json")
    messy = load("messy-package.json")
    cert = load("certificate-schemas.json")
    real = load("real-scans.json")
    scale = load("eximbank-scale.json")
    scan_old = load("eximbank-scale-scan25.json")
    scan_new = load("eximbank-scale-scan25-ocr-accel.json")
    stages = load("ingest-stages.json")

    title = f"""\\begin{{document}}
\\begin{{titlepage}}
\\vspace*{{4cm}}
{{\\Huge\\bfseries Laporan Uji DocIntel Lokal\\par}}
\\vspace{{0.6cm}}
{{\\Large Dokumen yang diproses, hasil pengukuran, dan perangkat keras\\par}}
\\vspace{{2.5cm}}
{{\\large Disiapkan untuk Indonesia Eximbank\\par}}
\\vspace{{0.4cm}}
{{\\large {REPORT_DATE}\\par}}
\\vfill
{{\\small Semua pengukuran dilakukan di satu laptop tanpa koneksi internet. Dokumen uji adalah data buatan atau templat kecuali disebutkan lain. Tidak ada dokumen Indonesia Eximbank yang dipakai dalam uji ini.\\par}}
\\end{{titlepage}}
\\tableofcontents
\\newpage
"""
    parts = [
        PREAMBLE,
        title,
        section_summary(cert, base, real, scan_new),
        section_documents(cert, messy, real, base),
        section_hardware(scan_new or scale or stages),
        section_identity(base, messy),
        section_certificates(cert, base, messy),
        section_messy(messy),
        section_real(real),
        section_speed(scale, scan_old, scan_new, stages),
        section_security(tests_passed, tests_total),
        section_limits(),
        section_pilot(),
        appendix_schemas(),
        appendix_glossary(),
        appendix_repro(),
        "\\end{document}\n",
    ]
    return "\n".join(parts)
