"""Readers for birth certificates and health invoices. All names and numbers are fictional."""
from __future__ import annotations

from app.extractors import classify_document
from app.ocr import OCRWord, PageInspectionResult
from app.readers.akta_lahir import extract_akta_lahir_fields
from app.readers.invoice import extract_invoice_fields, has_total_line
from app.readers.number_words import words_date_iso, words_to_int

CHAR = 8.0


def cells_page(rows: list[list[tuple[float, str]]]) -> PageInspectionResult:
    """One row per list. Each cell starts at its x position, words 6 points apart."""
    words: list[OCRWord] = []
    lines = []
    for r, row in enumerate(rows):
        y = 40.0 + 30.0 * r
        for x, cell in row:
            for token in cell.split():
                words.append(OCRWord(token, [x, y, x + CHAR * len(token), y + 12.0], 0.98))
                x += CHAR * len(token) + 6.0
        lines.append(" ".join(cell for _, cell in row))
    return PageInspectionResult(1, "digital_text", 1.0, words=words, full_text="\n".join(lines),
                                page_size=(600.0, 900.0))


def by_name(fields):
    return {f.field_name: f for f in fields}


def test_indonesian_number_words() -> None:
    assert words_to_int("dua ribu lima belas") == 2015
    assert words_to_int("seribu sembilan ratus sembilan puluh delapan") == 1998
    assert words_to_int("SATU") == 1
    assert words_to_int("sebelas") == 11
    assert words_to_int("dua puluh lima") == 25
    assert words_to_int("lima kucing") is None
    assert words_date_iso("dua belas januari dua ribu lima belas") == "2015-01-12"
    assert words_date_iso("tanggal tiga puluh satu bulan Desember tahun dua ribu") == "2000-12-31"
    assert words_date_iso("12 Januari 2015") == "2015-01-12"
    assert words_date_iso("tiga puluh dua januari dua ribu") is None


AKTA_ROWS = [
    [(150, "KUTIPAN AKTA KELAHIRAN")],
    [(40, "Berdasarkan Akta Kelahiran Nomor 3374-LT-15012015-0007")],
    [(40, "bahwa di SEMARANG")],
    [(40, "pada tanggal DUA BELAS JANUARI DUA RIBU LIMA BELAS")],
    [(40, "telah lahir ANAK CONTOH")],
    [(40, "anak ke SATU, PEREMPUAN, dari ayah AYAH CONTOH dan ibu IBU CONTOH")],
    [(40, "Kutipan ini dikeluarkan di SEMARANG, pada tanggal 15 Januari 2015")],
    [(300, "KEPALA DINAS")],
]


def test_birth_certificate_sentences_become_fields_with_evidence() -> None:
    fields = by_name(extract_akta_lahir_fields(cells_page(AKTA_ROWS), review_threshold=0.82))
    expected = {
        "nomor_akta": "3374-LT-15012015-0007", "nama": "ANAK CONTOH", "tempat_lahir": "SEMARANG",
        "tanggal_lahir": "2015-01-12", "anak_ke": "1", "jenis_kelamin": "PEREMPUAN",
        "nama_ayah": "AYAH CONTOH", "nama_ibu": "IBU CONTOH", "tempat_terbit": "SEMARANG",
        "tanggal_terbit": "2015-01-15",
    }
    assert {k: fields[k].field_value for k in expected} == expected
    assert all(fields[k].status == "ditemukan" for k in expected)
    assert fields["nama"].bbox is not None and fields["nama"].is_sensitive


def test_missing_required_birth_fields_go_to_review_without_a_value() -> None:
    fields = by_name(extract_akta_lahir_fields(cells_page(AKTA_ROWS[:1]), review_threshold=0.82))
    assert fields["nomor_akta"].field_value is None and fields["nomor_akta"].status == "perlu_verifikasi"
    assert fields["nama_ayah"].status == "tidak_ditemukan"


RECEIPT_ROWS = [
    [(200, "DETAIL PESANAN")],
    [(20, "NAMA BARANG"), (340, "JUMLAH"), (450, "HARGA")],
    [(20, "SINGLE VISION ILLUSTRO"), (360, "1"), (440, "537,000")],
    [(20, "Diskon"), (430, "(177,000)")],
    [(20, "F TED BAKER"), (360, "1"), (430, "2,025,000")],
    [(20, "Diskon"), (430, "(202,500)")],
    [(20, "CASE TED BAKER"), (360, "1"), (470, "0")],
    [(20, "SHOPPING BAG"), (360, "1"), (470, "0")],
    [(300, "Total Belanja"), (430, "2,182,500")],
    [(20, "Cashless"), (430, "2,182,500")],
]


def test_receipt_rows_follow_the_document_columns_and_add_up_to_the_total() -> None:
    page = cells_page(RECEIPT_ROWS)
    assert has_total_line(page)
    fields = by_name(extract_invoice_fields(page, review_threshold=0.82))
    assert fields["total"].field_value == "2182500.00" and fields["total"].status == "ditemukan"
    assert fields["jumlah_rincian"].field_value == "6"
    assert fields["rincian.1.uraian"].field_value == "SINGLE VISION ILLUSTRO"
    assert fields["rincian.1.jumlah"].field_value == "1"
    assert fields["rincian.1.nominal"].field_value == "537000.00"
    assert fields["rincian.2.nominal"].field_value == "-177000.00"
    assert fields["ringkasan.cashless"].field_value == "2182500.00"
    assert fields["penyedia"].field_value is None and fields["penyedia"].status == "tidak_ditemukan"
    assert fields["mata_uang"].field_value is None


def test_rows_that_do_not_add_up_hold_the_total_for_review() -> None:
    rows = [list(row) for row in RECEIPT_ROWS]
    rows[4] = [(20, "F TED BAKER"), (360, "1"), (430, "2,000,000")]
    fields = by_name(extract_invoice_fields(cells_page(rows), review_threshold=0.82))
    assert fields["total"].field_value == "2182500.00"
    assert fields["total"].status == "perlu_verifikasi"
    assert "2157500.00" in fields["total"].evidence_snippet


STATEMENT_ROWS = [
    [(20, "Klinik Contoh Sehat")],
    [(20, "Statement Date:"), (150, "05/22/2026"), (330, "Primary Insurance:"), (480, "Asuransi Contoh")],
    [(20, "Patient Name:"), (150, "PASIEN CONTOH")],
    [(20, "Date"), (110, "CPT"), (180, "Description"), (450, "Charges")],
    [(20, "05/22/2026"), (110, "92250"), (180, "Retinal Exam"), (440, "$234.00")],
    [(20, "05/22/2026"), (110, "0120"), (180, "Room and Board"), (440, "$955.00")],
    [(20, "05/22/2026"), (110, "0250"), (180, "Pharmacy Services"), (450, "$77.00")],
    [(20, "05/22/2026"), (110, "0270"), (180, "Medical Supplies"), (450, "$35.00")],
    [(20, "Total Billed Charges:"), (440, "$1301.00")],
    [(20, "Insurance Adjustments:"), (440, "-$883.00")],
    [(20, "PATIENT AMOUNT DUE:"), (440, "$418.00")],
]


def test_statement_keeps_fixed_fields_dynamic_labels_and_checks_the_amount_due() -> None:
    fields = by_name(extract_invoice_fields(cells_page(STATEMENT_ROWS), review_threshold=0.82))
    assert fields["penyedia"].field_value == "Klinik Contoh Sehat"
    assert fields["nama_pasien"].field_value == "PASIEN CONTOH" and fields["nama_pasien"].is_sensitive
    assert fields["total"].field_value == "1301.00" and fields["total"].status == "ditemukan"
    assert fields["ringkasan.patient_amount_due"].field_value == "418.00"
    assert fields["ringkasan.patient_amount_due"].status == "ditemukan"
    assert fields["ringkasan.insurance_adjustments"].field_value == "-883.00"
    assert fields["rincian.2.kode"].field_value == "0120"
    assert fields["rincian.2.tanggal"].field_value == "05/22/2026"
    assert fields["lain.primary_insurance"].field_value == "Asuransi Contoh"
    # Month 22 does not exist: the date stays as printed and a person checks it.
    assert fields["tanggal_invoice"].field_value == "05/22/2026"
    assert fields["tanggal_invoice"].status == "perlu_verifikasi"
    # A dollar sign is not one currency.
    assert fields["mata_uang"].field_value == "USD" and fields["mata_uang"].status == "perlu_verifikasi"


def test_new_types_are_classified_and_a_service_standard_stays_general() -> None:
    akta = "\n".join(" ".join(c for _, c in row) for row in AKTA_ROWS)
    assert classify_document(akta).doc_type == "akta_lahir"
    assert classify_document(akta).sensitivity == "sensitive_pii"
    statement = "\n".join(" ".join(c for _, c in row) for row in STATEMENT_ROWS)
    assert classify_document(statement).doc_type == "invoice_kesehatan"
    assert classify_document("STANDAR PELAYANAN PENERBITAN AKTA KELAHIRAN").doc_type == "dokumen_umum"
