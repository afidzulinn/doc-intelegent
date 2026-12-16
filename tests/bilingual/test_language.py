from decimal import Decimal

import pytest

from app.agentic.language import combine_languages, detect_language, identify_label
from app.agentic.normalization import canonical_fields, parse_amount, parse_date
from app.canonical.models import CanonicalPage


@pytest.mark.parametrize("text,language", [
    ("Nama lengkap dan tanggal lahir pemegang kartu", "id"),
    ("The company issued this invoice for payment", "en"),
    ("Nomor rekening dan nama perusahaan / Company name and account number", "mixed"),
    ("NIK 00009", "unknown"), ("Full Name", "unknown"), ("Alamat", "unknown"), ("", "unknown"),
])
def test_languages(text, language):
    assert detect_language(text) == language
    assert combine_languages(["id", "en", "unknown"]) == "mixed"


@pytest.mark.parametrize("raw,expected", [
    ("17 Agustus 2026", "2026-08-17"), ("August 17, 2026", "2026-08-17"),
    ("17 August 2026", "2026-08-17"), ("15 Desember 2026", "2026-12-15"),
    ("03/04/2026", None), ("29 Februari 2025", None), ("2026-08-35", None),
])
def test_dates(raw, expected):
    assert parse_date(raw) == expected
    assert parse_date("03/04/2026", "id") == "2026-04-03"


@pytest.mark.parametrize("raw,amount,code", [
    ("Rp1.500.000,00", "1500000.00", "IDR"), ("IDR 1,500,000.00", "1500000.00", "IDR"),
    ("USD 1,250.50", "1250.50", "USD"), ("(USD 1,250.50)", "-1250.50", "USD"),
    ("-Rp2,10", "-2.10", "IDR"),
])
def test_financial_values(raw, amount, code):
    assert parse_amount(raw) == (Decimal(amount), code)
    assert parse_amount("EUR 1.234") is None
    assert parse_amount("12.3.4,5") is None


def test_aliases_identifiers_and_conflicting_values():
    page = CanonicalPage(page_num=1, width=30, height=30, extraction_method="digital_text", ocr_engine="pdf_text_layer",
                         full_text="Account Number: 00045\nDOB: 03/04/2026\nJumlah: Rp10,00\nAmount: USD 10.00")
    account, dob, a, b = canonical_fields(page)
    assert account.normalized == "00045"
    assert dob.normalized is None and dob.status == "ambiguous"
    assert a.status == b.status == "conflicting"
    assert identify_label("NIK")[0] != identify_label("Passport No.")[0]
    assert identify_label("NPWP")[0] != identify_label("TIN")[0]
    assert identify_label("Tanggal Lahri") is None
    assert identify_label("Tanggal Lahit") == ("date_of_birth", "id", True)


def test_physical_units_are_not_ambiguous_currency():
    page = CanonicalPage(page_num=1, width=30, height=30, extraction_method="digital_text", ocr_engine="pdf_text_layer",
                         full_text="Jumlah: 2.500 ton")
    item, = canonical_fields(page)
    assert item.field_name == "quantity" and item.normalized == "2.500 ton" and item.currency is None
    assert detect_language("Polis penjaminan kredit ekspor") == "id"
