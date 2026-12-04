"""PP-OCRv6 drops spaces and swaps I for l more often than PP-OCRv5.

Every case below is a real PP-OCRv6 small reading of a synthetic certificate scan
(scripts.evaluate_certificate_schemas). None of them may become a silent wrong value.
"""

from __future__ import annotations

import pytest

from app.certificate_fields import normalize_field_value
from app.certificate_schemas import FieldSpec
from app.extractors import _normalize_date_iso, extract_certificate_fields
from app.ocr import OCRWord


def _page(*lines: str) -> tuple[list[OCRWord], str]:
    words: list[OCRWord] = []
    for row, line in enumerate(lines):
        x = 10.0
        for token in line.split():
            words.append(OCRWord(token, [x, 20.0 + 30 * row, x + 12 * len(token), 40.0 + 30 * row]))
            x += 12 * len(token) + 8
    return words, "\n".join(lines)


def _read(*lines: str) -> dict:
    words, text = _page(*lines)
    return {f.field_name: f for f in extract_certificate_fields(words, text, enable_crop_reocr=False)}


@pytest.mark.parametrize(
    ("raw", "iso"),
    [
        ("19Februari 2024", "2024-02-19"),
        ("19 Februari2024", "2024-02-19"),
        ("November27, 2019", "2019-11-27"),
    ],
)
def test_month_name_dates_read_without_spaces(raw: str, iso: str) -> None:
    assert _normalize_date_iso(raw) == iso


def test_a_label_glued_to_its_next_word_and_value_still_finds_the_value() -> None:
    got = _read(
        "SERTIPIKAT HAK GUNA BANGUNAN",
        "Nomor Hak : 01234",
        "Tanggal Penerbitan Sertipikat : November 27, 2019",
        "Kantor Pertanahan : Kantor Pertanahan Kabupaten Bekasi",
        "Nama Pemegang Hak : Budi Contoh Santoso",
        "Luas Tanah : 1.250 m2",
        "Letak Tanah : Desa Sukamaju, Kecamatan Cikarang, Kabupaten Bekasi",
        "Nomor Identifikasi BidangTanah:09.02.01.05.01234",
    )
    assert got["nib_bidang"].field_value == "09.02.01.05.01234"


def test_an_issue_date_that_cannot_be_parsed_is_not_accepted() -> None:
    got = _read("SERTIFIKAT", "Nomor Sertifikat : ABC-123/2024", "Penerbit : PT Contoh Mutu", "Tanggal Terbit : Februari 2024")
    assert got["tanggal_terbit"].status != "ditemukan"


def test_a_glued_issuer_name_goes_to_review_unchanged() -> None:
    got = _read("SERTIFIKAT", "Nomor Sertifikat : ABC-123/2024", "Penerbit : PT MutuAgung Lestari", "Tanggal Terbit : 19 Februari 2024")
    assert got["penerbit"].field_value == "PT MutuAgung Lestari"
    assert got["penerbit"].status == "perlu_verifikasi"


def test_a_lowercase_l_inside_an_acronym_is_read_as_capital_i() -> None:
    got = _read("SERTIFIKAT", "Nomor Sertifikat : ABC-123/2024", "Penerbit : Indonesia Eximbank (LPEl)", "Tanggal Terbit : 19 Februari 2024")
    assert got["penerbit"].field_value == "Indonesia Eximbank (LPEI)"
    assert got["penerbit"].status == "ditemukan"


def test_schema_text_fields_get_the_same_checks() -> None:
    spec = FieldSpec("pemegang", "Pemegang", ("PEMEGANG",))
    assert normalize_field_value(spec, "PT MutuAgung Lestari") == ("PT MutuAgung Lestari", False)
    assert normalize_field_value(spec, "DKl Jakarta") == ("DKI Jakarta", True)
    assert normalize_field_value(spec, "Jl. Sudirman") == ("Jl. Sudirman", True)  # one capital: not an acronym
