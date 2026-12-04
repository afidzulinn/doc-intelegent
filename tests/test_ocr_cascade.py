"""PP-OCR reads every page; hard scanned pages get a second reading by a vision reader (MLDP ch. 3, Cascade).

The vision reader here is a stand-in that returns fixed text, so nothing needs a graphics card.
All names and numbers are synthetic.
"""

from __future__ import annotations

import numpy as np
import pytest

from app.extractors import ExtractedFieldCandidate
from app.ingest_pipeline import extract_version
from app.ocr import OCRWord, PageInspectionResult
from app.ocr_cascade import combine_fields, route_page, text_to_words, vl_second_reader
from app.security import EncryptedFileStore

NIK_A = "3208111303687480"
NIK_B = "3208115203907481"


def _scan(page_num: int, *lines: str, method: str = "paddleocr_ppocrv5") -> PageInspectionResult:
    words = text_to_words("\n".join(lines))
    return PageInspectionResult(
        page_num=page_num,
        extraction_method=method,
        text_quality_score=1.0,
        words=words,
        full_text="\n".join(lines),
        rendered_image=np.full((400, 800, 3), 255, dtype=np.uint8),
    )


KTP_WITHOUT_NIK = ("PROVINSI JAWA BARAT", "KABUPATEN BEKASI", "NIK :", "Nama : WINDA ASTUTI", "Jenis Kelamin : PEREMPUAN")
KTP_FULL = ("PROVINSI JAWA BARAT", "KABUPATEN BEKASI", f"NIK : {NIK_A}", "Nama : WINDA ASTUTI", "Jenis Kelamin : PEREMPUAN")


class _FakeReader:
    def __init__(self, text: str | None) -> None:
        self.text = text
        self.calls: list[str] = []

    def __call__(self, image: np.ndarray, page_type: str) -> str | None:
        self.calls.append(page_type)
        return self.text


@pytest.fixture()
def store(tmp_path) -> EncryptedFileStore:
    return EncryptedFileStore(tmp_path / "store")


def _field(name: str, value: str | None, status: str, engine: str) -> ExtractedFieldCandidate:
    return ExtractedFieldCandidate(name, value, status, 0.9, 1, bbox=[1.0, 2.0, 3.0, 4.0], ocr_engine=engine)


# --- router -------------------------------------------------------------------------------------


def test_a_text_layer_page_is_never_routed() -> None:
    page = _scan(1, *KTP_WITHOUT_NIK, method="digital_text")
    assert route_page(page, "ktp", [], []) == ()


def test_a_clean_scanned_page_is_not_routed() -> None:
    page = _scan(1, *KTP_FULL, "Alamat : JL CONTOH NO 1 RT 001 RW 002 KEL SUKAMAJU KEC CIKARANG", "Agama : ISLAM Pekerjaan : KARYAWAN SWASTA")
    fields = [_field("nik", NIK_A, "ditemukan", "ppocrv6_small")]
    assert route_page(page, "ktp", fields, []) == ()


def test_router_names_every_reason() -> None:
    few = _scan(1, "PROVINSI", "NIK :")
    reasons = route_page(few, "ktp", [_field("nik", None, "tidak_ditemukan", "x"), _field("nama", "A B", "perlu_verifikasi", "x")], [])
    assert set(reasons) == {"sedikit_kata", "field_wajib_hilang", "perlu_verifikasi"}
    assert "tabel_kk" in route_page(_scan(1, "KARTU KELUARGA"), "kk", [], [])


# --- combiner -----------------------------------------------------------------------------------


def test_two_readers_that_agree_make_the_value_found() -> None:
    (got,) = combine_fields([_field("nama", "WINDA ASTUTI", "perlu_verifikasi", "ppocrv6_small")], [_field("nama", "Winda  Astuti", "ditemukan", "vl")], "vl")
    assert (got.field_value, got.status, got.ocr_engine) == ("WINDA ASTUTI", "ditemukan", "ppocrv6_small+vl")
    assert got.bbox == [1.0, 2.0, 3.0, 4.0]


def test_two_readers_that_disagree_send_the_value_to_review_with_both_readings() -> None:
    (got,) = combine_fields([_field("nama", "WINDAASTUTI", "ditemukan", "ppocrv6_small")], [_field("nama", "WINDA ASTUTI", "ditemukan", "vl")], "vl")
    assert got.field_value == "WINDAASTUTI"
    assert got.status == "perlu_verifikasi"
    assert "WINDA ASTUTI" in (got.evidence_snippet or "")


def test_a_value_only_the_vision_reader_saw_goes_to_review_without_a_box() -> None:
    (got,) = combine_fields([_field("nik", None, "tidak_ditemukan", "ppocrv6_small")], [_field("nik", NIK_A, "ditemukan", "vl")], "vl")
    assert (got.field_value, got.status, got.bbox, got.ocr_engine) == (NIK_A, "perlu_verifikasi", None, "vl")


# --- whole document -----------------------------------------------------------------------------


def test_without_a_vision_reader_the_result_is_unchanged_but_the_route_is_recorded(store) -> None:
    doc = extract_version([_scan(1, *KTP_WITHOUT_NIK)], store, "t/d/v")
    assert doc.fields["nik"][0].field_value is None
    assert "field_wajib_hilang" in doc.routed_pages[1]


def test_a_routed_ktp_page_gets_the_missing_nik_from_the_vision_reader_for_review(store) -> None:
    reader = _FakeReader("\n".join(KTP_FULL))
    doc = extract_version([_scan(1, *KTP_WITHOUT_NIK)], store, "t/d/v", second_reader=reader)
    nik = doc.fields["nik"][0]
    assert (nik.field_value, nik.status, nik.ocr_engine) == (NIK_A, "perlu_verifikasi", "paddleocr_vl_1_6")
    assert doc.fields["nama"][0].status == "ditemukan"
    assert doc.status == "needs_review"
    assert reader.calls == ["ktp"]


def test_clean_pages_do_not_call_the_vision_reader(store) -> None:
    reader = _FakeReader("unused")
    page = _scan(1, *KTP_FULL, "Alamat : JL CONTOH NO 1 RT 001 RW 002 KEL SUKAMAJU KEC CIKARANG", "Agama : ISLAM Pekerjaan : KARYAWAN SWASTA")
    doc = extract_version([page], store, "t/d/v", second_reader=reader)
    assert reader.calls == [] and doc.routed_pages == {}


def test_a_failed_second_reading_keeps_the_first_reading(store) -> None:
    doc = extract_version([_scan(1, *KTP_WITHOUT_NIK)], store, "t/d/v", second_reader=_FakeReader(None))
    assert doc.fields["nik"][0].field_value is None and doc.status == "needs_review"


def test_kk_rows_from_a_vision_table_go_to_review(store) -> None:
    table = (
        "<fcel>No<fcel>Nama Lengkap<fcel>NIK<fcel>Jenis Kelamin<nl>"
        f"<fcel>1<fcel>BUDI CONTOH<fcel>{NIK_A}<fcel>LAKI-LAKI<nl>"
        f"<fcel>2<fcel>SITI CONTOH<fcel>{NIK_B}<fcel>PEREMPUAN<nl>"
    )
    page = _scan(1, "KARTU KELUARGA", "No. 3208110101010001", "Nama Kepala Keluarga : BUDI CONTOH")
    reader = _FakeReader(table)
    doc = extract_version([page], store, "t/d/v", second_reader=reader)
    assert reader.calls == ["kk"]
    # The first reader took the KK number for a member; that row stays, and both readers' rows go to review.
    vision_rows = [m for m, _ in doc.members if m.ocr_engine == "paddleocr_vl_1_6"]
    assert [m.nik for m in vision_rows] == [NIK_A, NIK_B]
    assert all(m.status == "perlu_verifikasi" for m, _ in doc.members)
    assert [m.row_index for m, _ in doc.members] == list(range(1, len(doc.members) + 1))
    assert doc.status == "needs_review"


# --- the real reader ----------------------------------------------------------------------------


def test_the_vision_reader_only_talks_to_this_computer() -> None:
    with pytest.raises(ValueError):
        vl_second_reader("http://10.0.0.5:8097")
    assert callable(vl_second_reader("http://127.0.0.1:8097"))


def test_a_table_becomes_words_in_separate_columns() -> None:
    words = text_to_words(f"<fcel>Nama<fcel>NIK<nl><fcel>BUDI CONTOH<fcel>{NIK_A}<nl>")
    by_text = {w.text: w for w in words}
    assert by_text["CONTOH"].bbox[2] < by_text[NIK_A].bbox[0]
    assert by_text["NIK"].bbox[1] < by_text[NIK_A].bbox[1]
    assert all(isinstance(w, OCRWord) for w in words)
