"""Write the LaTeX test report for Indonesia Eximbank from the measured result files.

Usage:
    .\\.venv\\Scripts\\python.exe -m scripts.generate_exim_report [--tests-passed 120]
    docker run --rm -v "${PWD}/docs/report:/work" -w /work texlive/texlive:latest-small \\
        latexmk -pdf -interaction=nonstopmode laporan-uji-eximbank.tex

The report itself is assembled in scripts/exim_report/.
"""

from __future__ import annotations

import argparse

from app.config import REPO_ROOT
from scripts.exim_report import build_report

OUT_TEX = REPO_ROOT / "docs" / "report" / "laporan-uji-eximbank.tex"


def main() -> None:
    parser = argparse.ArgumentParser(description="Buat laporan uji LaTeX untuk Indonesia Eximbank dari berkas hasil pengukuran.")
    parser.add_argument("--tests-passed", type=int, default=None, help="Jumlah uji otomatis yang lulus pada run pytest terakhir.")
    parser.add_argument("--tests-total", type=int, default=None, help="Jumlah seluruh uji otomatis pada run yang sama.")
    parser.add_argument("--output", default=str(OUT_TEX.relative_to(REPO_ROOT)))
    args = parser.parse_args()
    out = REPO_ROOT / args.output
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(build_report(args.tests_passed, args.tests_total), encoding="utf-8", newline="\n")
    print(f"Ditulis: {out}")


if __name__ == "__main__":
    main()
