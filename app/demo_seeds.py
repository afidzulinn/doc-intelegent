"""Idempotent demo account and Eximbank DATA DEMO documents (synthetic, no real person)."""

from __future__ import annotations

import io
from collections.abc import Callable
from typing import Any

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
from sqlalchemy import text

from app.accounts import DOCS_EDIT, DOCS_VIEW, retire_accounts, upsert_account
from app.db import DatabaseManager
from app.ingest import IngestService
from app.ingest_worker import IngestWorker
from app.security import EncryptedFileStore
from app.synthetic import generate_blurry_glare_skewed_ktp_image, generate_dense_wrapped_kk_pdf

DEFAULT_DEMO_PASSWORD = "EximDemo2026!"
# One account does everything: upload, check each value against the page, correct, export.
# The permission checks stay in the API, so narrower accounts can be added later without code changes.
DEMO_USERNAME = "admin"
DEMO_PERMISSIONS = (
    "doc:upload", "doc:read", "doc:review", "doc:delete",
    "pii:read_sensitive", "pii:read_unmasked", "confidential:read",
    DOCS_VIEW, DOCS_EDIT,
)
LEGACY_DEMO_USERNAMES = ("klien-demo", "reviewer-demo", "evaluator-admin", "tamu-cabang")
DEMO_TENANT = "exim-demo"


def _make_trade_finance_sop_pdf(*, edition: str, sla_hours: int, discrepancy_pct: int, approval_billion: int) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    _, h = A4
    c.setFont("Helvetica-Bold", 13)
    c.drawString(50, h - 55, f"STANDAR OPERASIONAL PROSEDUR TRADE FINANCE ({edition})")
    c.setFont("Helvetica-Bold", 10)
    c.drawString(50, h - 73, "KLASIFIKASI: RAHASIA INTERNAL INDONESIA EXIMBANK (DATA DEMO SINTETIS)")

    c.setFont("Helvetica-Bold", 11)
    c.drawString(50, h - 105, "1. Pemeriksaan Dokumen Letter of Credit (L/C) Ekspor")
    c.setFont("Helvetica", 10)
    c.drawString(
        50,
        h - 123,
        f"Pemeriksaan kelengkapan dokumen L/C ekspor wajib diselesaikan paling lambat {sla_hours} jam kerja sejak berkas diterima.",
    )
    c.drawString(
        50,
        h - 140,
        f"Batas toleransi diskrepansi nilai invoice komersial pada edisi {edition} ditetapkan maksimal {discrepancy_pct} persen.",
    )

    c.setFont("Helvetica-Bold", 11)
    c.drawString(50, h - 175, "2. Kewenangan Persetujuan dan Dokumen Pengapalan")
    c.setFont("Helvetica", 10)
    c.drawString(
        50,
        h - 193,
        f"Fasilitas pembiayaan ekspor di atas Rp {approval_billion} miliar wajib memperoleh persetujuan Komite Pembiayaan Ekspor.",
    )
    c.drawString(
        50,
        h - 210,
        "Dokumen pengapalan wajib melampirkan Bill of Lading asli dan Surat Keterangan Asal (SKA) yang masih berlaku.",
    )
    c.showPage()
    c.save()
    return buf.getvalue()


def _make_ska_certificate_pdf() -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    _, h = A4
    c.setFont("Helvetica-Bold", 14)
    c.drawString(50, h - 55, "SERTIFIKAT SURAT KETERANGAN ASAL EKSPOR")
    c.setFont("Helvetica", 10.5)
    c.drawString(50, h - 82, "JENIS SERTIFIKAT : Surat Keterangan Asal (SKA) Form E")
    c.drawString(50, h - 98, "NOMOR SERTIFIKAT : EXIM-SKA-2026-0108")
    c.drawString(50, h - 114, "PENERBIT : Kementerian Perdagangan Republik Indonesia")
    c.drawString(50, h - 130, "TANGGAL TERBIT : 2026-02-14")
    c.drawString(50, h - 146, "EKSPORTIR : PT Kopi Nusantara Demo")
    c.drawString(50, h - 162, "NEGARA ASAL : Indonesia")
    c.drawString(50, h - 178, "NEGARA TUJUAN : Jepang")

    c.setFont("Helvetica-Bold", 11)
    c.drawString(50, h - 213, "1. Masa Berlaku dan Pengawasan Kepatuhan")
    c.setFont("Helvetica", 10)
    c.drawString(
        50,
        h - 231,
        "Sertifikat SKA Form E nomor EXIM-SKA-2026-0108 berlaku 12 bulan untuk pengapalan kopi arabika.",
    )
    c.drawString(
        50,
        h - 248,
        "Audit verifikasi asal barang dilaksanakan setiap 6 bulan; telat lapor lebih dari 10 hari kerja membekukan fasilitas.",
    )
    c.showPage()
    c.save()
    return buf.getvalue()


def seed_demo_environment(
    db: DatabaseManager,
    store: EncryptedFileStore,
    *,
    password: str = DEFAULT_DEMO_PASSWORD,
    include_ocr_demo: bool = True,
) -> dict[str, Any]:
    """Create the single demo account and the DATA DEMO documents. Running it again adds nothing twice."""
    accounts = {
        DEMO_USERNAME: upsert_account(
            db, username=DEMO_USERNAME, password=password, tenant_id=DEMO_TENANT, role="admin", permissions=list(DEMO_PERMISSIONS)
        )
    }
    retire_accounts(db, LEGACY_DEMO_USERNAMES, new_owner_id=accounts[DEMO_USERNAME])
    owner_uid = accounts[DEMO_USERNAME]

    with db.owner_session() as s:
        existing = {
            row.filename: row.id
            for row in s.execute(
                text("SELECT id, filename FROM documents WHERE tenant_id = :t AND is_demo_data = true"), {"t": DEMO_TENANT}
            ).all()
        }

    ingest = IngestService(db=db, store=store)
    for filename, make in _demo_documents(include_ocr_demo):
        if filename not in existing:
            existing[filename] = ingest.enqueue_upload(filename, make(), DEMO_TENANT, owner_uid, is_demo_data=True).document_id

    worker = IngestWorker(db=db, store=store, worker_id="demo-seed-worker")
    while worker.process_next_job():
        pass
    return {"default_password": password, "accounts": accounts, "demo_documents": existing}


def _demo_documents(include_ocr_demo: bool) -> list[tuple[str, Callable[[], bytes]]]:
    """Filename and a maker for each DATA DEMO document: a free-text procedure, a certificate, a KK, a KTP scan."""
    documents: list[tuple[str, Callable[[], bytes]]] = [
        ("SOP-Trade-Finance-2026-v2.pdf", lambda: _make_trade_finance_sop_pdf(edition="2026-V2", sla_hours=4, discrepancy_pct=2, approval_billion=25)),
        ("Sertifikat-SKA-Form-E-Kopi.pdf", _make_ska_certificate_pdf),
        ("KK-Debitur-Demo.pdf", lambda: generate_dense_wrapped_kk_pdf(seed=21, member_count=4, multi_page=False)[0]),
    ]
    if include_ocr_demo:
        documents.append(
            ("KTP-Debitur-Review-Demo.png", lambda: generate_blurry_glare_skewed_ktp_image(seed=21, blurry=True, glare=True, ambiguous_nik=True)[0])
        )
    return documents
