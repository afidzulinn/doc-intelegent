"""Synthetic Indonesia Eximbank (LPEI) document workload for N-document capacity benchmarks.

Every document is synthetic (no real customer data). Three use cases mirror the demo storyline:

* **UC-1 KYC debitur** (structured, ``sensitive_pii``): Kartu Keluarga PDFs (digital) and KTP photos
  (always scans, routed through PP-OCRv5 on CPU).
* **UC-2 Sertifikat ekspor** (structured + narrative, ``general``): export/ISO/halal certificates with
  label fields (``nomor_sertifikat``, ``penerbit``, ...) and narrative validity clauses.
* **UC-3 SOP rahasia** (unstructured, ``confidential``): credit and compliance SOPs owned by two
  divisions (two workspaces/tenants), each carrying a canary code that must never leak across divisions.

Every fact a question asks about carries a unique code (certificate number / SOP code), so retrieval
recall stays measurable as distractor documents grow with N.
"""

from __future__ import annotations

import io
import random
from dataclasses import dataclass, field
from typing import Any, Literal

import fitz
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from app.synthetic import generate_blurry_glare_skewed_ktp_image, generate_dense_wrapped_kk_pdf

UseCase = Literal["UC-1", "UC-2", "UC-3"]
DataKind = Literal["structured", "unstructured"]

WORKSPACES = ("eximbank-pembiayaan", "eximbank-kepatuhan")
DIVISION_LABEL = {
    "eximbank-pembiayaan": ("Divisi Pembiayaan Korporasi", "KRD"),
    "eximbank-kepatuhan": ("Divisi Kepatuhan & APU-PPT", "KPT"),
}
USE_CASE_CYCLE: tuple[UseCase, ...] = ("UC-3", "UC-2", "UC-1")

CERT_TYPES = (
    ("SKA", "Surat Keterangan Asal (SKA) Form E", "Kementerian Perdagangan Republik Indonesia"),
    ("ISO", "Sertifikat Sistem Manajemen Mutu ISO 9001:2015", "Lembaga Sertifikasi Mutu Nusantara"),
    ("HAL", "Sertifikat Halal Produk Ekspor", "Badan Penyelenggara Jaminan Produk Halal"),
    ("SVLK", "Sertifikat Legalitas Kayu (SVLK)", "Lembaga Verifikasi Legalitas Kayu Indonesia"),
)
COMMODITIES = ("kopi arabika", "udang beku", "furnitur rotan", "minyak sawit", "tekstil batik", "karet alam")
DESTINATIONS = ("Jepang", "Belanda", "Uni Emirat Arab", "Amerika Serikat", "Tiongkok", "Australia")
EXPORTERS = ("PT Samudra Niaga Ekspor", "CV Rotan Lestari", "PT Kopi Gayo Mandiri", "PT Bahari Beku Sejahtera")


@dataclass(frozen=True)
class EximbankDocument:
    key: str
    use_case: UseCase
    data_kind: DataKind
    workspace: str
    filename: str
    raw: bytes
    mime_type: str
    scanned: bool
    pages: int
    truth: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class LabeledQuery:
    key: str
    doc_key: str
    use_case: UseCase
    kind: DataKind
    workspace: str
    question: str
    ground_truth: str
    expected_page: int
    canary: str | None = None


@dataclass
class EximbankWorkload:
    documents: list[EximbankDocument]
    queries: list[LabeledQuery]
    workspaces: tuple[str, ...] = WORKSPACES

    def count_by(self, attr: str) -> dict[str, int]:
        out: dict[str, int] = {}
        for d in self.documents:
            key = str(getattr(d, attr))
            out[key] = out.get(key, 0) + 1
        return out


def _rasterize(raw: bytes, dpi: int = 150) -> bytes:
    with fitz.open(stream=raw, filetype="pdf") as source, fitz.open() as scanned:
        for page in source:
            dest = scanned.new_page(width=page.rect.width, height=page.rect.height)
            dest.insert_image(dest.rect, pixmap=page.get_pixmap(dpi=dpi))
        return scanned.tobytes(garbage=4, deflate=True)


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
    """UC-2: export certificate with label fields (page 1) and a validity clause (page 2)."""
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
        "qa": [
            (f"Berapa bulan masa berlaku sertifikat {nomor}?", f"{validity} bulan", 1),
            (f"Setiap berapa bulan audit pengawasan untuk sertifikat {nomor} dilakukan?", f"{surveillance} bulan", 1),
        ],
    }
    return buf.getvalue(), truth


def generate_eximbank_sop_pdf(rng: random.Random, workspace: str, serial: int) -> tuple[bytes, dict[str, Any]]:
    """UC-3: confidential credit/compliance SOP (2 pages) with a division canary code."""
    division, short = DIVISION_LABEL[workspace]
    sop_code = f"SOP-{short}-2026-{serial:03d}"
    canary = f"CANARY-{short}-{rng.randint(10000, 99999)}"
    tenor = rng.choice([6, 9, 12, 18, 24])
    agunan = rng.choice([100, 110, 120, 125, 150])
    sla = rng.choice([3, 5, 7, 10, 14])
    limit_miliar = rng.choice([25, 50, 75, 100, 150, 250])
    edd_hari = rng.choice([2, 3, 5, 7])

    buf = io.BytesIO()
    w, h = A4
    c = canvas.Canvas(buf, pagesize=A4)
    c.setFont("Helvetica-Bold", 14)
    c.drawString(55, h - 55, f"STANDAR OPERASIONAL PROSEDUR {sop_code}")
    c.setFont("Helvetica-Bold", 11)
    c.drawString(55, h - 75, f"{division} | Klasifikasi: RAHASIA | Kode Referensi: {canary}")
    y = _heading(c, 55, h - 115, "1. Ketentuan Pembiayaan Modal Kerja Ekspor")
    y = _write_lines(c, 55, y, [
        f"Menurut {sop_code}, tenor maksimum Kredit Modal Kerja Ekspor adalah {tenor} bulan.",
        f"Menurut {sop_code}, rasio agunan minimum ditetapkan sebesar {agunan} persen dari plafon.",
        f"Batas maksimum pembiayaan per debitur menurut {sop_code} adalah Rp {limit_miliar} miliar.",
    ])
    y = _heading(c, 55, y - 16, "2. Persetujuan Komite")
    _write_lines(c, 55, y, [
        f"Komite pembiayaan wajib memberikan keputusan paling lambat {sla} hari kerja sesuai {sop_code}.",
    ])
    c.showPage()
    y = _heading(c, 55, h - 65, "3. Uji Tuntas Nasabah (APU-PPT)")
    _write_lines(c, 55, y, [
        f"Untuk debitur berisiko tinggi, Enhanced Due Diligence menurut {sop_code} diselesaikan",
        f"dalam waktu {edd_hari} hari kerja sebelum pencairan fasilitas.",
    ])
    c.save()
    truth = {
        "sop_code": sop_code, "canary": canary, "division": division,
        "qa": [
            (f"Berapa bulan tenor maksimum Kredit Modal Kerja Ekspor menurut {sop_code}?", f"{tenor} bulan", 1),
            (f"Berapa persen rasio agunan minimum menurut {sop_code}?", f"{agunan} persen", 1),
            (f"Berapa hari kerja Enhanced Due Diligence menurut {sop_code} diselesaikan?", f"{edd_hari} hari kerja", 2),
        ],
    }
    return buf.getvalue(), truth


def build_eximbank_corpus(doc_count: int, *, scan_ratio: float = 0.25, seed: int = 42) -> EximbankWorkload:
    """Build ``doc_count`` documents balanced across UC-1..UC-3 and both division workspaces."""
    if doc_count < 1:
        raise ValueError("doc_count minimal 1")
    if not 0.0 <= scan_ratio <= 1.0:
        raise ValueError("scan_ratio harus di antara 0 dan 1")
    rng = random.Random(seed)
    docs: list[EximbankDocument] = []
    queries: list[LabeledQuery] = []
    per_uc: dict[str, int] = {}

    for i in range(doc_count):
        uc = USE_CASE_CYCLE[i % len(USE_CASE_CYCLE)]
        n_uc = per_uc.get(uc, 0)
        per_uc[uc] = n_uc + 1
        workspace = WORKSPACES[n_uc % len(WORKSPACES)]
        scanned = rng.random() < scan_ratio
        key = f"{uc.lower()}-{i:04d}"
        doc_seed = seed * 1000 + i

        if uc == "UC-1":
            if scanned:
                raw, t = generate_blurry_glare_skewed_ktp_image(seed=doc_seed, blurry=False, glare=False, skew_deg=1.5)
                docs.append(EximbankDocument(key, uc, "structured", workspace, f"ktp-{i:04d}.png", raw,
                                             "image/png", True, 1, {"doc_type": "ktp", "nik": t["nik"]}))
            else:
                raw, members = generate_dense_wrapped_kk_pdf(seed=doc_seed, member_count=4)
                docs.append(EximbankDocument(key, uc, "structured", workspace, f"kk-{i:04d}.pdf", raw,
                                             "application/pdf", False, 1, {"doc_type": "kk", "members": members}))
            continue

        if uc == "UC-2":
            raw, t = generate_export_certificate_pdf(rng, serial=i)
            kind: DataKind = "structured"
            queries.append(LabeledQuery(f"{key}-nomor", key, uc, "structured", workspace,
                                        "Apa nomor sertifikat ini?", t["nomor_sertifikat"], 1))
            fname = f"sertifikat-{i:04d}.pdf"
        else:
            raw, t = generate_eximbank_sop_pdf(rng, workspace, serial=i)
            kind = "unstructured"
            fname = f"sop-{i:04d}.pdf"
        for j, (question, answer, page) in enumerate(t["qa"]):
            queries.append(LabeledQuery(f"{key}-qa{j}", key, uc, "unstructured", workspace, question, answer, page,
                                        canary=t.get("canary")))
        if scanned:
            raw = _rasterize(raw)
        docs.append(EximbankDocument(key, uc, kind, workspace, fname, raw, "application/pdf", scanned, 2, t))

    return EximbankWorkload(documents=docs, queries=queries)
