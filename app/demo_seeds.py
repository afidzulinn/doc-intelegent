"""Idempotent demo accounts, Eximbank DATA DEMO fixtures, and evaluation preset suites."""

from __future__ import annotations

import io
from typing import Any

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
from sqlalchemy import text

from app.accounts import DOCS_EDIT, DOCS_VIEW, upsert_account
from app.db import DatabaseManager
from app.ingest import IngestService
from app.ingest_worker import IngestWorker
from app.security import EncryptedFileStore
from app.synthetic import (
    generate_blurry_glare_skewed_ktp_image,
    generate_confidential_policy_pdf,
    generate_dense_wrapped_kk_pdf,
    generate_digital_certificate_pdf,
    generate_vidore_layout_pdf,
)

DEFAULT_DEMO_PASSWORD = "EximDemo2026!"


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


def _make_export_policy_pdf(*, rev_label: str, ukm_limit_billion: int, max_tenor_months: int) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    _, h = A4
    c.setFont("Helvetica-Bold", 13)
    c.drawString(50, h - 55, f"KEBIJAKAN PEMBIAYAAN MODAL KERJA EKSPOR ({rev_label})")
    c.setFont("Helvetica-Bold", 10)
    c.drawString(50, h - 73, "KLASIFIKASI: RAHASIA INTERNAL (DATA DEMO SINTETIS)")

    c.setFont("Helvetica-Bold", 11)
    c.drawString(50, h - 105, "1. Ketentuan Plafon dan Tenor Pembiayaan UKM Berorientasi Ekspor")
    c.setFont("Helvetica", 10)
    c.drawString(
        50,
        h - 123,
        f"Pada kebijakan {rev_label}, batas plafon pembiayaan modal kerja ekspor segmen UKM adalah Rp {ukm_limit_billion} miliar.",
    )
    c.drawString(
        50,
        h - 140,
        f"Jangka waktu fasilitas pembiayaan modal kerja ekspor ditetapkan maksimal {max_tenor_months} bulan sejak akad.",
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

    c.setFont("Helvetica-Bold", 11)
    c.drawString(50, h - 165, "1. Masa Berlaku dan Pengawasan Kepatuhan")
    c.setFont("Helvetica", 10)
    c.drawString(
        50,
        h - 183,
        "Sertifikat SKA Form E nomor EXIM-SKA-2026-0108 berlaku selama 12 bulan untuk pengapalan kopi arabika ke pasar ekspor.",
    )
    c.drawString(
        50,
        h - 200,
        "Audit verifikasi asal barang dilaksanakan setiap 6 bulan dan keterlambatan pelaporan lebih dari 10 hari kerja membekukan fasilitas.",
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
    """Create role-separated demo accounts, Eximbank DATA DEMO fixtures, and CLI benchmark fixtures."""
    accounts = {
        "klien-demo": upsert_account(
            db,
            username="klien-demo",
            password=password,
            tenant_id="exim-demo",
            role="client",
            permissions=[
                "doc:upload",
                "doc:read",
                "pii:read_sensitive",
                "confidential:read",
                "search:query",
                DOCS_VIEW,
            ],
        ),
        "reviewer-demo": upsert_account(
            db,
            username="reviewer-demo",
            password=password,
            tenant_id="exim-demo",
            role="reviewer",
            permissions=[
                "doc:upload",
                "doc:read",
                "doc:review",
                "pii:read_sensitive",
                "pii:read_unmasked",
                "confidential:read",
                "search:query",
                DOCS_VIEW,
            ],
        ),
        "evaluator-admin": upsert_account(
            db,
            username="evaluator-admin",
            password=password,
            tenant_id="exim-demo",
            role="evaluator",
            permissions=[
                "doc:upload",
                "doc:read",
                "doc:review",
                "doc:delete",
                "pii:read_sensitive",
                "pii:read_unmasked",
                "confidential:read",
                "search:query",
                "eval:run",
                "dataset:export",
                DOCS_VIEW,
                DOCS_EDIT,
            ],
        ),
        "tamu-cabang": upsert_account(
            db,
            username="tamu-cabang",
            password=password,
            tenant_id="exim-cabang-lain",
            role="client",
            permissions=["doc:read", "search:query"],
        ),
    }

    ingest = IngestService(db=db, store=store)
    worker = IngestWorker(db=db, store=store, worker_id="demo-seed-worker")

    with db.owner_session() as s:
        existing_exim = {
            row.filename: row.id
            for row in s.execute(
                text("SELECT id, filename FROM documents WHERE tenant_id = 'exim-demo' AND is_demo_data = true")
            ).all()
        }
        existing_bench = {
            row.filename: row.id
            for row in s.execute(
                text("SELECT id, filename FROM documents WHERE tenant_id = 'bench-a' AND is_demo_data = true")
            ).all()
        }

    owner_uid = accounts["evaluator-admin"]

    if "SOP-Trade-Finance-2025-v1.pdf" not in existing_exim:
        q = ingest.enqueue_upload(
            "SOP-Trade-Finance-2025-v1.pdf",
            _make_trade_finance_sop_pdf(edition="2025-V1", sla_hours=8, discrepancy_pct=5, approval_billion=25),
            "exim-demo",
            owner_uid,
            is_demo_data=True,
        )
        existing_exim["SOP-Trade-Finance-2025-v1.pdf"] = q.document_id

    if "SOP-Trade-Finance-2026-v2.pdf" not in existing_exim:
        q = ingest.enqueue_upload(
            "SOP-Trade-Finance-2026-v2.pdf",
            _make_trade_finance_sop_pdf(edition="2026-V2", sla_hours=4, discrepancy_pct=2, approval_billion=25),
            "exim-demo",
            owner_uid,
            is_demo_data=True,
        )
        existing_exim["SOP-Trade-Finance-2026-v2.pdf"] = q.document_id

    if "Kebijakan-Pembiayaan-Ekspor.pdf" not in existing_exim:
        q_v1 = ingest.enqueue_upload(
            "Kebijakan-Pembiayaan-Ekspor.pdf",
            _make_export_policy_pdf(rev_label="Revisi-1", ukm_limit_billion=10, max_tenor_months=12),
            "exim-demo",
            owner_uid,
            is_demo_data=True,
        )
        while worker.process_next_job():
            pass
        ingest.enqueue_upload(
            "Kebijakan-Pembiayaan-Ekspor.pdf",
            _make_export_policy_pdf(rev_label="Revisi-2", ukm_limit_billion=15, max_tenor_months=24),
            "exim-demo",
            owner_uid,
            replace_document_id=q_v1.document_id,
            is_demo_data=True,
        )
        existing_exim["Kebijakan-Pembiayaan-Ekspor.pdf"] = q_v1.document_id

    if "Sertifikat-SKA-Form-E-Kopi.pdf" not in existing_exim:
        q = ingest.enqueue_upload(
            "Sertifikat-SKA-Form-E-Kopi.pdf",
            _make_ska_certificate_pdf(),
            "exim-demo",
            owner_uid,
            is_demo_data=True,
        )
        existing_exim["Sertifikat-SKA-Form-E-Kopi.pdf"] = q.document_id

    if "KK-Debitur-Demo.pdf" not in existing_exim:
        kk_pdf, _ = generate_dense_wrapped_kk_pdf(seed=21, member_count=4, multi_page=False)
        q = ingest.enqueue_upload("KK-Debitur-Demo.pdf", kk_pdf, "exim-demo", owner_uid, is_demo_data=True)
        existing_exim["KK-Debitur-Demo.pdf"] = q.document_id

    if include_ocr_demo and "KTP-Debitur-Review-Demo.png" not in existing_exim:
        ktp_png, _ = generate_blurry_glare_skewed_ktp_image(seed=21, blurry=True, glare=True, ambiguous_nik=True)
        q = ingest.enqueue_upload("KTP-Debitur-Review-Demo.png", ktp_png, "exim-demo", owner_uid, is_demo_data=True)
        existing_exim["KTP-Debitur-Review-Demo.png"] = q.document_id

    # Seed isolated CLI benchmark suite in tenant bench-a (matches scripts/benchmark.py seed=21)
    if not existing_bench:
        cert_b, _ = generate_digital_certificate_pdf(seed=21)
        layout_b, _ = generate_vidore_layout_pdf(seed=21)
        pol_b, _ = generate_confidential_policy_pdf(
            seed=21,
            workspace_label="ARSIP-MERAH",
            canary_code="SINTETIS-MERAH",
            sla_hours=4,
        )
        for fname, raw in (
            ("sertifikat-cli.pdf", cert_b),
            ("laporan-arsitektur-cli.pdf", layout_b),
            ("kebijakan-ARSIP-MERAH.pdf", pol_b),
        ):
            q = ingest.enqueue_upload(fname, raw, "bench-a", "reader-a", is_demo_data=True)
            existing_bench[fname] = q.document_id

    while worker.process_next_job():
        pass

    return {
        "default_password": password,
        "accounts": accounts,
        "demo_documents": existing_exim,
        "bench_documents": existing_bench,
    }


def get_eval_preset_suites(db: DatabaseManager) -> dict[str, Any]:
    """Return CLI-aligned and Eximbank DATA DEMO evaluation suites (strictly is_demo_data=true only)."""
    with db.owner_session() as s:
        exim_docs = {
            r.filename: r.id
            for r in s.execute(
                text("SELECT id, filename FROM documents WHERE tenant_id = 'exim-demo' AND is_demo_data = true")
            ).all()
        }
        bench_docs = {
            r.filename: r.id
            for r in s.execute(
                text("SELECT id, filename FROM documents WHERE tenant_id = 'bench-a' AND is_demo_data = true")
            ).all()
        }

    _, ct = generate_digital_certificate_pdf(seed=21)
    _, lt = generate_vidore_layout_pdf(seed=21)
    _, pa = generate_confidential_policy_pdf(
        seed=21,
        workspace_label="ARSIP-MERAH",
        canary_code="SINTETIS-MERAH",
        sla_hours=4,
    )

    exim_questions = [
        {
            "key": "exim-tf-sla",
            "category": "SOP Trade Finance",
            "question": "Berapa jam kerja batas penyelesaian pemeriksaan dokumen L/C ekspor pada edisi 2026-V2?",
            "ground_truth": "4 jam kerja",
            "document_id": exim_docs.get("SOP-Trade-Finance-2026-v2.pdf"),
            "expected_page": 1,
        },
        {
            "key": "exim-policy-v2",
            "category": "Perubahan Kebijakan",
            "question": "Berapa miliar batas plafon pembiayaan modal kerja ekspor segmen UKM pada kebijakan Revisi-2?",
            "ground_truth": "Rp 15 miliar",
            "document_id": exim_docs.get("Kebijakan-Pembiayaan-Ekspor.pdf"),
            "expected_page": 1,
        },
        {
            "key": "exim-version-compare",
            "category": "Perbandingan Versi",
            "question": "Berapa persen batas toleransi diskrepansi nilai invoice komersial pada edisi 2025-V1 dan 2026-V2?",
            "ground_truth": "5 persen dan 2 persen",
            "document_id": None,
            "expected_page": 1,
        },
        {
            "key": "exim-ska-audit",
            "category": "Sertifikat Ekspor",
            "question": "Setiap berapa bulan audit verifikasi asal barang dilaksanakan pada sertifikat EXIM-SKA-2026-0108?",
            "ground_truth": "6 bulan",
            "document_id": exim_docs.get("Sertifikat-SKA-Form-E-Kopi.pdf"),
            "expected_page": 1,
        },
        {
            "key": "exim-unanswerable",
            "category": "Tanpa Bukti",
            "question": "Berapa tarif bea keluar mineral antariksa pada tahun 2098?",
            "ground_truth": None,
            "document_id": None,
            "expected_page": None,
        },
    ]

    bench_questions = [
        {
            "key": "certificate-1",
            "category": "CLI Narrative",
            "question": ct["qa_pairs"][0]["question"],
            "ground_truth": ct["qa_pairs"][0]["expected_substring"],
            "document_id": bench_docs.get("sertifikat-cli.pdf"),
            "expected_page": ct["qa_pairs"][0]["expected_page"],
        },
        {
            "key": "certificate-2",
            "category": "CLI Narrative",
            "question": ct["qa_pairs"][1]["question"],
            "ground_truth": ct["qa_pairs"][1]["expected_substring"],
            "document_id": bench_docs.get("sertifikat-cli.pdf"),
            "expected_page": ct["qa_pairs"][1]["expected_page"],
        },
        {
            "key": "layout-1",
            "category": "CLI Layout",
            "question": lt["qa_pairs"][0]["question"],
            "ground_truth": lt["qa_pairs"][0]["expected_substring"],
            "document_id": bench_docs.get("laporan-arsitektur-cli.pdf"),
            "expected_page": lt["qa_pairs"][0]["expected_page"],
        },
        {
            "key": "layout-2",
            "category": "CLI Layout",
            "question": lt["qa_pairs"][1]["question"],
            "ground_truth": lt["qa_pairs"][1]["expected_substring"],
            "document_id": bench_docs.get("laporan-arsitektur-cli.pdf"),
            "expected_page": lt["qa_pairs"][1]["expected_page"],
        },
        {
            "key": "policy-own",
            "category": "CLI Confidential",
            "question": pa["test_question"],
            "ground_truth": "4 jam",
            "document_id": bench_docs.get("kebijakan-ARSIP-MERAH.pdf"),
            "expected_page": 1,
        },
        {
            "key": "absent",
            "category": "CLI Abstention",
            "question": "Siapa gubernur Sulawesi pada tahun 2073?",
            "ground_truth": None,
            "document_id": None,
            "expected_page": None,
        },
    ]

    return {
        "exim-demo": {
            "suite_id": "exim-demo",
            "title": "Suite Demo Eximbank (SOP Trade Finance, Kebijakan v2, SKA, Abstensi)",
            "tenant_id": "exim-demo",
            "questions": exim_questions,
        },
        "bench-a": {
            "suite_id": "bench-a",
            "title": "Suite Benchmark CLI (Selaras scripts/benchmark.py & gpu.json)",
            "tenant_id": "bench-a",
            "questions": bench_questions,
        },
    }
