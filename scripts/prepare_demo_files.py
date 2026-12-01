"""Create the small set of files used in the Indonesia Eximbank demo walkthrough.

Usage:
    .\\.venv\\Scripts\\python.exe -m scripts.prepare_demo_files [--out dataset/demo_eximbank]

All content is invented. The set covers what the demo needs to show: certificates that are read
cleanly, a scanned certificate, two files that must go to human review, and a free-form document
that matches no known type. See docs/panduan-demo-eximbank.md for the order to present them.
"""

from __future__ import annotations

import argparse
from dataclasses import replace
from pathlib import Path

import numpy as np

from app.certificate_samples import build_sample, render_pdf
from app.config import REPO_ROOT
from scripts.evaluate_certificate_schemas import degrade_to_scan
from scripts.prepare_messy_package import make_docx


def build(out_dir: Path) -> list[tuple[str, str]]:
    out_dir.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(7)
    written: list[tuple[str, str]] = []

    def save(name: str, payload: bytes, note: str) -> None:
        (out_dir / name).write_bytes(payload)
        written.append((name, note))

    save("01-polis-penjaminan-lpei.pdf", render_pdf(build_sample("polis_penjaminan", "id", "colon")),
         "Polis penjaminan, PDF berteks. Semua field terbaca, akses rahasia.")
    save("02-ska-certificate-of-origin.pdf", render_pdf(build_sample("coo_ska", "en", "colon")),
         "Certificate of Origin berbahasa Inggris, PDF berteks.")
    save("03-sertifikat-halal-pindaian.jpg", degrade_to_scan(render_pdf(build_sample("halal", "id", "stacked")), rng),
         "Sertifikat halal hasil pindai. Dibaca dengan OCR.")
    save("04-shm-agunan-pindaian.jpg", degrade_to_scan(render_pdf(build_sample("shm_shgb", "id", "colon")), rng),
         "Sertipikat hak milik hasil pindai. Akses rahasia, nama pemegang hak ditandai sensitif.")

    polis = build_sample("polis_penjaminan", "id", "colon")
    reversed_dates = replace(polis, lines=tuple((label, "1 Januari 2020" if label == "Periode Berakhir" else value) for label, value in polis.lines))
    save("05-polis-tanggal-terbalik.pdf", render_pdf(reversed_dates),
         "Polis dengan masa berlaku yang berakhir sebelum mulai. Harus masuk review.")

    coa = build_sample("coa", "id", "colon")
    unknown_label = replace(coa, lines=tuple(("Kode Dokumen" if label == "Nomor Laporan" else label, value) for label, value in coa.lines))
    save("06-coa-label-tidak-dikenal.pdf", render_pdf(unknown_label),
         "Certificate of Analysis dengan label nomor yang tidak dikenal. Nomor kosong dan berkas masuk review, bukan terisi salah.")

    save("07-notulen-rapat-logistik.docx", make_docx([
        "Notulen Rapat Tim Logistik",
        "Rapat dihadiri enam orang dan dipimpin oleh Ibu Larasati.",
        "Pengiriman kontainer ke Rotterdam berangkat 14 Maret 2027 dengan kapal MV Nusantara Jaya.",
        "Biaya angkut disepakati USD 2.350 per kontainer dan dibayar 30 hari setelah kapal tiba.",
    ]), "Dokumen bebas yang tidak cocok dengan jenis mana pun. Teksnya tetap dibaca dan disimpan sebagai dokumen umum, akses rahasia.")
    # Two policies of the same kind carrying a line no schema knows. Point at it once on the first
    # file ("Tandai di gambar"), then upload the second: the value is read from the taught place.
    for name, port in (("08-polis-pelabuhan-a.pdf", "Tanjung Priok"), ("09-polis-pelabuhan-b.pdf", "Belawan")):
        save(name, render_pdf(replace(polis, lines=(*polis.lines, ("Pelabuhan Muat", port)))),
             f"Polis dengan baris tambahan Pelabuhan Muat ({port}), untuk menunjukkan sistem belajar dari petugas")
    return written


def main() -> None:
    parser = argparse.ArgumentParser(description="Buat berkas contoh untuk demo Indonesia Eximbank.")
    parser.add_argument("--out", default="dataset/demo_eximbank")
    args = parser.parse_args()
    out_dir = REPO_ROOT / args.out
    for name, note in build(out_dir):
        print(f"{name}: {note}")
    print(f"\nDitulis ke {out_dir}")


if __name__ == "__main__":
    main()
