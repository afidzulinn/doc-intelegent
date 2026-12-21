"""Messy-document handling: default-deny sensitivity, OCR name review, English certificates,
Office intake, and per-page typing of bundled scans."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import fitz
import pytest
from sqlalchemy import text

from app.db import DatabaseManager
from app.extractors import (
    _normalize_date_iso,
    classify_document,
    extract_certificate_fields,
    extract_ktp_fields,
    name_needs_review,
)
from app.ingest import IngestService
from app.ingest_worker import IngestWorker
from app.normalize import normalize_office_upload
from app.ocr import OCRWord
from app.security import EncryptedFileStore, ValidationError
from scripts.prepare_messy_package import distort_ktp, make_docx, make_xlsx

CT = '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>'


def _zip(parts: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", CT)
        for name, body in parts.items():
            z.writestr(name, body)
    return buf.getvalue()


def _line(texts: list[str], y: float, conf: float = 0.97) -> list[OCRWord]:
    return [OCRWord(text=t, bbox=[40.0 + i * 120, y, 150.0 + i * 120, y + 22], confidence=conf) for i, t in enumerate(texts)]


def test_default_deny_sensitivity_without_rahasia_stamp() -> None:
    memo = classify_document("MEMO KREDIT PT Maju Ekspor, usulan plafon Rp 5 miliar, agunan gudang.")
    assert (memo.doc_type, memo.sensitivity) == ("unrecognized", "confidential")
    assert classify_document("KEBIJAKAN pembiayaan ekspor segmen UKM").sensitivity == "confidential"
    assert classify_document("STANDAR PELAYANAN penerbitan akta kematian").sensitivity == "general"
    assert classify_document("PROSEDUR pencairan. NPWP 01.234.567.8-901.000").sensitivity == "sensitive_pii"
    assert classify_document("PERJANJIAN kredit. No. Rekening: 123 456 7890").sensitivity == "sensitive_pii"
    assert classify_document("PROSEDUR. NIK debitur 3208111303687480").sensitivity == "sensitive_pii"
    # 16 digits that are not a valid NIK (invoice number) do not escalate
    assert classify_document("PROSEDUR. Nomor faktur 0000000000000000").sensitivity == "confidential"


@pytest.mark.parametrize(
    ("name", "flagged"),
    [
        ("PARMAN-HALIM", True),
        ("SETYAANGGRIAWAN", True),
        ("USYISAFITRI", True),
        ("WINDAASTUTI", True),
        ("BUD1 SANTOSO", True),
        ("BUDI SANTOSO", False),
        ("SUHARTO", False),
        ("SITI NUR'AINI", False),
        ("Drs. H. AHMAD FAUZI, S.E.", False),
    ],
)
def test_name_review_rule(name: str, flagged: bool) -> None:
    assert name_needs_review(name) is flagged


def test_ktp_merged_name_goes_to_review_even_at_high_ocr_confidence() -> None:
    words = _line(["NIK", ":", "3208111303687480"], 60) + _line(["Nama", ":", "WINDAASTUTI"], 100)
    fields = {f.field_name: f for f in extract_ktp_fields(words, enable_crop_reocr=False)}
    assert fields["nama"].field_value == "WINDAASTUTI"
    assert fields["nama"].status == "perlu_verifikasi"

    ok = _line(["NIK", ":", "3208111303687480"], 60) + _line(["Nama", ":", "WINDA", "ASTUTI"], 100)
    assert {f.field_name: f for f in extract_ktp_fields(ok, enable_crop_reocr=False)}["nama"].status == "ditemukan"


def test_english_certificate_labels_and_month_name_dates() -> None:
    assert _normalize_date_iso("conducted on October 2, 2026.") == "2026-10-02"
    assert _normalize_date_iso("Jakarta, 17 Agustus 2025") == "2025-08-17"
    words = (
        _line(["CERTIFICATE", "OF", "COMPLETION"], 40)
        + _line(["Alexander", "Wright"], 120)
        + _line(["Certificate", "Number:", "CERT-2026-001"], 200)
        + _line(["training", "program", "conducted", "on", "October", "2,", "2026."], 280)
    )
    full_text = "CERTIFICATE OF COMPLETION\nAlexander Wright\nCertificate Number: CERT-2026-001\ntraining program conducted on October 2, 2026."
    assert classify_document(full_text).doc_type == "sertifikat"
    fields = {f.field_name: f for f in extract_certificate_fields(words, full_text, enable_crop_reocr=False)}
    assert (fields["nomor_sertifikat"].field_value, fields["nomor_sertifikat"].status) == ("CERT-2026-001", "ditemukan")
    # Inferred from running text, never auto-approved
    assert (fields["jenis_sertifikat"].field_value, fields["jenis_sertifikat"].status) == ("Certificate of Completion", "perlu_verifikasi")
    assert (fields["tanggal_terbit"].field_value, fields["tanggal_terbit"].status) == ("2026-10-02", "perlu_verifikasi")


def test_office_files_are_normalized_to_searchable_pdf() -> None:
    name, pdf = normalize_office_upload(
        "memo-kredit.docx",
        make_docx(["MEMO KREDIT PT Maju Ekspor", "Plafon diusulkan Rp 5 miliar."], table=[["Agunan", "Nilai"], ["Gudang", "Rp 7 miliar"]]),
    )
    assert name == "memo-kredit.docx.pdf" and pdf.startswith(b"%PDF-")
    text_out = "".join(page.get_text() for page in fitz.open(stream=pdf, filetype="pdf"))
    assert "Plafon diusulkan Rp 5 miliar." in text_out and "Gudang" in text_out and "Rp 7 miliar" in text_out

    name, pdf = normalize_office_upload("neraca.xlsx", make_xlsx([["Akun", "Saldo"], ["Kas", "1250000000"]]))
    assert name == "neraca.xlsx.pdf"
    text_out = "".join(page.get_text() for page in fitz.open(stream=pdf, filetype="pdf"))
    assert "Lembar: Neraca" in text_out and "Kas" in text_out and "1250000000" in text_out

    # PDF passes through untouched; unknown zip is left for magic-byte rejection; DTD is refused
    assert normalize_office_upload("a.pdf", b"%PDF-1.4 x") == ("a.pdf", b"%PDF-1.4 x")
    plain_zip = _zip({"readme.txt": "x"})
    assert normalize_office_upload("a.zip", plain_zip) == ("a.zip", plain_zip)
    with pytest.raises(ValidationError):
        normalize_office_upload("x.docx", _zip({"word/document.xml": '<!DOCTYPE d [<!ENTITY a "b">]><d/>'}))


@pytest.mark.parametrize("rows", [
    [["column"] * 13],
    [["a" * 401]],
    [["item"]] * 2001,
])
def test_office_conversion_never_truncates_oversized_tables(rows):
    with pytest.raises(ValidationError, match="Tabel Office"):
        normalize_office_upload("sheet.xlsx", make_xlsx(rows))


def test_xlsx_formula_requires_cached_value_and_never_evaluates():
    ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    parts = {
        "xl/workbook.xml": f'<workbook xmlns="{ns}"><sheets><sheet name="Totals"/></sheets></workbook>',
        "xl/worksheets/sheet1.xml": f'<worksheet xmlns="{ns}"><sheetData><row><c r="A1"><f>1+2</f></c></row></sheetData></worksheet>',
    }
    with pytest.raises(ValidationError, match="hasil tersimpan"):
        normalize_office_upload("amounts.xlsx", _zip(parts))
    sheet = "xl/worksheets/sheet1.xml"
    parts[sheet] = parts[sheet].replace("</f>", "</f><v>3</v>")
    assert normalize_office_upload("amounts.xlsx", _zip(parts))[1].startswith(b"%PDF-")


def _bundle_pdf() -> bytes:
    doc = fitz.open()
    p1 = doc.new_page()
    p1.insert_text((50, 70), "PERJANJIAN KREDIT EKSPOR", fontsize=13)
    p1.insert_text((50, 100), "Debitur wajib menyerahkan laporan keuangan audit setiap 6 bulan.", fontsize=10)
    p2 = doc.new_page()
    ktp_lines = [
        "PROVINSI JAWA BARAT",
        "NIK : 3208111303687480",
        "Nama : WINDA ASTUTI",
        "Tempat/Tgl Lahir : CIREBON, 13-03-1968",
        "Jenis Kelamin : PEREMPUAN",
        "Kewarganegaraan : WNI",
    ]
    for i, line in enumerate(ktp_lines):
        p2.insert_text((50, 70 + i * 24), line, fontsize=11)
    return doc.tobytes()


def test_bundled_scan_and_office_upload_end_to_end(pg_db: DatabaseManager, tmp_path: Path) -> None:
    store = EncryptedFileStore(tmp_path)
    service = IngestService(db=pg_db, store=store)
    worker = IngestWorker(db=pg_db, store=store, worker_id="messy-worker")

    bundle = service.enqueue_upload("bundel-debitur.pdf", _bundle_pdf(), "tenant-m", "user-m")
    memo = service.enqueue_upload(
        "memo-kredit.docx",
        make_docx(["MEMO KREDIT PT Maju Ekspor", "Plafon diusulkan Rp 5 miliar untuk modal kerja."]),
        "tenant-m",
        "user-m",
    )
    while worker.process_next_job():
        pass

    with pg_db.owner_session() as s:
        b = s.execute(text("SELECT doc_type, status, sensitivity FROM documents WHERE id = :d"), {"d": bundle.document_id}).one()
        page_types = {
            row.page_num: row.page_doc_type
            for row in s.execute(
                text("SELECT page_num, page_doc_type FROM document_pages WHERE document_id = :d"), {"d": bundle.document_id}
            ).all()
        }
        children = s.execute(
            text("SELECT doc_type, source_pages FROM documents WHERE parent_id = :d ORDER BY source_pages[1]"),
            {"d": bundle.document_id},
        ).all()
        nik = s.execute(
            text("""SELECT f.field_value FROM extracted_fields f JOIN documents d ON d.id = f.document_id
                    WHERE d.parent_id = :d AND d.doc_type = 'ktp' AND f.field_name = 'nik' AND f.is_active"""),
            {"d": bundle.document_id},
        ).scalar_one()
        m = s.execute(text("SELECT filename, mime_type, sensitivity FROM documents WHERE id = :d"), {"d": memo.document_id}).one()

    # The agreement page and the KTP page are typed separately and each becomes its own document;
    # the KTP child lifts the bundle to sensitive_pii and holds the NIK.
    assert page_types == {1: "dokumen_umum", 2: "ktp"}
    assert (b.doc_type, b.status, b.sensitivity) == ("campuran", "split", "sensitive_pii")
    assert [(c.doc_type, list(c.source_pages)) for c in children] == [("dokumen_umum", [1]), ("ktp", [2])]
    assert nik == "3208111303687480"
    # DOCX without any RAHASIA stamp is stored as PDF and denied by default
    assert (m.filename, m.mime_type, m.sensitivity) == ("memo-kredit.docx.pdf", "application/pdf", "confidential")


def test_ktp_distortion_variants_change_the_image_but_keep_it_readable_size() -> None:
    import random

    import numpy as np

    img = np.full((451, 725, 3), 200, np.uint8)
    for variant in ("foto_perspektif", "miring", "buram", "silau", "terpotong", "resolusi_rendah"):
        out = distort_ktp(img.copy(), variant, random.Random(1))
        assert out.ndim == 3 and min(out.shape[:2]) >= 200
        assert out.shape != img.shape or not np.array_equal(out, img) or variant == "buram"


def test_low_resolution_image_is_flagged_for_review() -> None:
    import numpy as np

    from app.ocr import preprocess_document_image

    assert preprocess_document_image(np.full((248, 398, 3), 220, np.uint8)).low_resolution is True
    assert preprocess_document_image(np.full((451, 725, 3), 220, np.uint8)).low_resolution is False


def test_requirements_page_that_mentions_nik_does_not_turn_a_narrative_into_an_identity_file(pg_db: DatabaseManager, tmp_path: Path) -> None:
    doc = fitz.open()
    p1 = doc.new_page()
    p1.insert_text((50, 70), "STANDAR PELAYANAN PENERBITAN AKTA KELAHIRAN", fontsize=13)
    p1.insert_text((50, 100), "Setiap kelahiran wajib dilaporkan paling lambat 60 hari sejak kelahiran.", fontsize=10)
    p2 = doc.new_page()
    for i, line in enumerate(["Persyaratan pemohon:", "1. KTP-el dengan NIK yang masih berlaku", "2. Jenis kelamin dan kewarganegaraan sesuai KTP", "3. Provinsi domisili pemohon"]):
        p2.insert_text((50, 70 + i * 24), line, fontsize=11)

    store = EncryptedFileStore(tmp_path)
    queued = IngestService(db=pg_db, store=store).enqueue_upload("standar-pelayanan.pdf", doc.tobytes(), "tenant-sp", "user-sp")
    worker = IngestWorker(db=pg_db, store=store, worker_id="sp-worker")
    while worker.process_next_job():
        pass
    with pg_db.owner_session() as s:
        row = s.execute(text("SELECT doc_type, status FROM documents WHERE id = :d"), {"d": queued.document_id}).one()
        types = {r.page_doc_type for r in s.execute(text("SELECT page_doc_type FROM document_pages WHERE document_id = :d"), {"d": queued.document_id})}
        fields = s.execute(text("SELECT count(*) FROM extracted_fields WHERE document_id = :d"), {"d": queued.document_id}).scalar_one()
    # No 16-digit number on the page, so it stays narrative: searchable, and no junk KTP fields
    assert (row.doc_type, row.status) == ("dokumen_umum", "ready")
    assert types == {"dokumen_umum"} and fields == 0
