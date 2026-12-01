"""Synthetic Indonesia Eximbank export certificates (no real customer data), used by the messy test package."""

from __future__ import annotations

import io
import random
from typing import Any

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

CERT_TYPES = (
    ("SKA", "Surat Keterangan Asal (SKA) Form E", "Kementerian Perdagangan Republik Indonesia"),
    ("ISO", "Sertifikat Sistem Manajemen Mutu ISO 9001:2015", "Lembaga Sertifikasi Mutu Nusantara"),
    ("HAL", "Sertifikat Halal Produk Ekspor", "Badan Penyelenggara Jaminan Produk Halal"),
    ("SVLK", "Sertifikat Legalitas Kayu (SVLK)", "Lembaga Verifikasi Legalitas Kayu Indonesia"),
)
COMMODITIES = ("kopi arabika", "udang beku", "furnitur rotan", "minyak sawit", "tekstil batik", "karet alam")
DESTINATIONS = ("Jepang", "Belanda", "Uni Emirat Arab", "Amerika Serikat", "Tiongkok", "Australia")
EXPORTERS = ("PT Samudra Niaga Ekspor", "CV Rotan Lestari", "PT Kopi Gayo Mandiri", "PT Bahari Beku Sejahtera")


def _write_lines(c: canvas.Canvas, x: float, y: float, lines: list[str], size: float = 10.5) -> float:
    c.setFont("Helvetica", size)
    for ln in lines:
        c.drawString(x, y, ln)
        y -= 16
    return y


def _heading(c: canvas.Canvas, x: float, y: float, title: str) -> float:
    c.setFont("Helvetica-Bold", 12)
    c.drawString(x, y, title)
    return y - 20


def generate_export_certificate_pdf(rng: random.Random, serial: int) -> tuple[bytes, dict[str, Any]]:
    """Export certificate with label fields and a validity clause on page 1, an obligation on page 2."""
    code, jenis, penerbit = rng.choice(CERT_TYPES)
    nomor = f"EXIM-{code}-2026-{serial:04d}"
    tanggal = f"2026-{rng.randint(1, 9):02d}-{rng.randint(10, 28):02d}"
    commodity, dest, exporter = rng.choice(COMMODITIES), rng.choice(DESTINATIONS), rng.choice(EXPORTERS)
    validity = rng.choice([6, 12, 18, 24, 36])
    surveillance = rng.choice([3, 6, 9])

    buf = io.BytesIO()
    w, h = A4
    c = canvas.Canvas(buf, pagesize=A4)
    c.setFont("Helvetica-Bold", 17)
    c.drawCentredString(w / 2, h - 60, "SERTIFIKAT EKSPOR")
    _write_lines(c, 60, h - 105, [
        f"Jenis Sertifikat : {jenis}",
        f"Nomor Sertifikat : {nomor}",
        f"Penerbit : {penerbit}",
        f"Tanggal Terbit : {tanggal}",
    ], size=11)
    y = _heading(c, 60, h - 200, "1. Ruang Lingkup Ekspor")
    y = _write_lines(c, 60, y, [
        f"Sertifikat {nomor} diberikan kepada {exporter} untuk ekspor komoditas {commodity}",
        f"dengan negara tujuan {dest} dan menjadi dokumen pendukung pembiayaan ekspor.",
    ])
    y = _heading(c, 60, y - 16, "2. Masa Berlaku dan Pengawasan")
    _write_lines(c, 60, y, [
        f"Masa berlaku sertifikat {nomor} adalah {validity} bulan sejak tanggal terbit.",
        f"Audit pengawasan untuk sertifikat {nomor} dilakukan setiap {surveillance} bulan.",
    ])
    c.showPage()
    y = _heading(c, 60, h - 65, "3. Kewajiban Eksportir")
    _write_lines(c, 60, y, [
        "Eksportir wajib menyampaikan salinan dokumen pengapalan kepada bank pemberi pembiayaan",
        "paling lambat 5 hari kerja setelah tanggal bill of lading.",
    ])
    c.save()
    truth = {
        "nomor_sertifikat": nomor, "jenis_sertifikat": jenis, "penerbit": penerbit, "tanggal_terbit": tanggal,
        "validity_months": validity, "surveillance_months": surveillance,
    }
    return buf.getvalue(), truth
