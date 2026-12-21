"""Dynamic reading: numbered KK tables, reading coverage, open fields and grounded model proposals.

All names and numbers are fictional.
"""
from __future__ import annotations

import json

from app.extractors import ClassificationResult, ExtractedFieldCandidate, KKMemberCandidate
from app.ingest_pipeline import ExtractedVersion
from app.ocr import OCRWord, PageInspectionResult
from app.readers.dynamic import page_coverage, read_dynamic
from app.readers.kk_table import read_kk_table
from app.structured.v1 import MEMBER_COLUMNS

CHAR = 8.0


def rows_page(rows: list[list[tuple[float, str]]], num: int = 1) -> PageInspectionResult:
    """One row per list, 30 points apart. Each cell starts at its x, its words 6 points apart."""
    words: list[OCRWord] = []
    lines = []
    for r, row in enumerate(rows):
        y = 40.0 + 30.0 * r
        for x, cell in row:
            for token in cell.split():
                words.append(OCRWord(token, [x, y, x + CHAR * len(token), y + 12.0], 0.98))
                x += CHAR * len(token) + 6.0
        lines.append(" ".join(cell for _, cell in row))
    return PageInspectionResult(num, "digital_text", 1.0, words=words, full_text="\n".join(lines),
                                page_size=(1200.0, 40.0 + 30.0 * len(rows) + 40.0))


T1 = [(130, "(1)"), (310, "(2)"), (420, "(3)"), (500, "(4)"), (600, "(5)"), (700, "(6)"), (800, "(7)"),
      (920, "(8)"), (1040, "(9)")]
T2 = [(100, "(10)"), (230, "(11)"), (360, "(12)"), (500, "(13)"), (600, "(14)"), (700, "(15)"),
      (850, "(16)"), (1000, "(17)")]
KK_ROWS = [
    [(400, "KARTU KELUARGA")],
    [(20, "No"), (120, "Nama Lengkap"), (300, "NIK"), (420, "Kelamin"), (500, "Tempat Lahir")],
    T1,
    [(20, "1"), (60, "BUDI CONTOH"), (280, "3301010101900001"), (420, "LAKI-LAKI"), (500, "CONTOH"),
     (590, "01-01-1990"), (690, "ISLAM"), (780, "SLTA/SEDERAJAT"), (900, "WIRASWASTA"), (1030, "O")],
    [(20, "2"), (60, "SITI CONTOH"), (280, "3301014101920002"), (420, "PEREMPUAN"), (500, "CONTOH"),
     (590, "01-01-1992"), (690, "ISLAM"), (780, "SARJANA"), (900, "GURU"), (1030, "TIDAK TAHU")],
    [(20, "3"), (60, "-"), (280, "-"), (420, "-")],
    [(40, "Status Perkawinan"), (330, "Status Hubungan"), (480, "Kewarganegaraan")],
    T2,
    [(20, "1"), (40, "KAWIN"), (330, "KEPALA KELUARGA"), (480, "WNI"), (580, "-"), (680, "-"),
     (800, "AYAH BUDI"), (960, "IBU BUDI")],
    [(20, "2"), (40, "KAWIN"), (330, "ISTERI"), (480, "WNI"), (580, "-"), (680, "-"),
     (800, "AYAH SITI"), (960, "IBU SITI")],
    [(20, "3"), (40, "-"), (330, "-")],
    [(40, "Dikeluarkan Tanggal"), (200, "01-02-2020")],
]


def member(nik: str, name: str, page: int = 1) -> KKMemberCandidate:
    values = dict.fromkeys(MEMBER_COLUMNS)
    values.update(nik=nik, nama_lengkap=name, tanggal_lahir="1990-01-01")
    return KKMemberCandidate(row_index=1, **values, row_valid=True, status="ditemukan", confidence=0.98,
                             page_num=page, bbox=[20.0, 130.0, 1060.0, 142.0])


def test_numbered_kk_tables_fill_all_member_columns_joined_by_row_number() -> None:
    page = rows_page(KK_ROWS)
    known = member("3301010101900001", "BUDI DARI OCR")
    members, boxes = read_kk_table(page, [known], review_threshold=0.82)
    assert len(members) == 2
    first, second = members
    assert first is known and first.nama_lengkap == "BUDI DARI OCR"  # existing values are not replaced
    assert (first.pendidikan, first.golongan_darah, first.status_hubungan) == ("SLTA/SEDERAJAT", "O", "KEPALA KELUARGA")
    assert (first.status_perkawinan, first.kewarganegaraan, first.no_paspor) == ("KAWIN", "WNI", None)
    assert (first.nama_ayah, first.nama_ibu, first.jenis_pekerjaan) == ("AYAH BUDI", "IBU BUDI", "WIRASWASTA")
    # The second row had no member from the first reader: it is added for review.
    assert second.nik == "3301014101920002" and second.status == "perlu_verifikasi"
    assert (second.tanggal_lahir, second.jenis_kelamin, second.golongan_darah) == ("1992-01-01", "PEREMPUAN", "TIDAK TAHU")
    assert (second.status_hubungan, second.nama_ibu) == ("ISTERI", "IBU SITI")
    assert len(boxes) == 8  # two numbering rows and three data rows per table, empty rows included


def test_short_left_aligned_text_in_a_wide_column_does_not_fall_into_an_empty_narrow_one() -> None:
    # Column 11 is narrow and empty; column 12 is wide, so its label sits far right of where its text starts.
    numbering = [(60, "(10)"), (180, "(11)"), (330, "(12)"), (470, "(13)")]
    page = rows_page([numbering, [(20, "1"), (40, "KAWIN"), (215, "ANAK"), (440, "WNI")],
                      [(20, "2"), (40, "KAWIN"), (215, "KEPALA KELUARGA"), (440, "WNI")]])
    members, _ = read_kk_table(page, [member("3301010101900001", "A"), member("3301014101920002", "B")],
                               review_threshold=0.82)
    assert [(m.tanggal_perkawinan, m.status_hubungan) for m in members] == [(None, "ANAK"), (None, "KEPALA KELUARGA")]


def test_a_page_without_numbered_columns_is_left_alone() -> None:
    known = member("3301010101900001", "BUDI")
    assert read_kk_table(rows_page([[(20, "Nama"), (200, "BUDI")]]), [known], review_threshold=0.82) == ([known], [])


def test_coverage_counts_lines_with_evidence() -> None:
    page = rows_page([[(20, "JUDUL")], [(20, "Nama :"), (120, "BUDI")], [(20, "catatan bebas")], [(20, "-")]])
    nama = [w for w in page.words if w.text == "BUDI"][0]
    cov = page_coverage(page, [nama.bbox])
    assert (cov.lines, cov.covered) == (3, 1)  # the "-" line has no letters or digits
    assert [" ".join(w.text for w in row) for row in cov.uncovered] == ["JUDUL", "catatan bebas"]


def general_document(page: PageInspectionResult, kind: str = "dokumen_umum") -> ExtractedVersion:
    return ExtractedVersion(ClassificationResult(kind, "confidential", 0.9), {}, [], "ready", {page.page_num: kind})


def test_unknown_documents_keep_their_own_labels_and_tables() -> None:
    page = rows_page([
        [(20, "SURAT PENGIRIMAN")],
        [(20, "Nomor Polis :"), (160, "PL-0042")],
        [(20, "Barang"), (300, "Jumlah"), (500, "Berat")],
        [(20, "Kopi bubuk"), (300, "12"), (500, "6 kg")],
        [(20, "Teh hijau"), (300, "4"), (500, "2 kg")],
    ])
    doc = general_document(page)
    report = read_dynamic(doc, [page], review_threshold=0.82, target=0.85)
    values = {name: item.field_value for name, (item, _) in doc.fields.items()}
    assert values["lain.nomor_polis"] == "PL-0042"
    assert values["tabel.1.1.barang"] == "Kopi bubuk" and values["tabel.1.2.berat"] == "2 kg"
    assert all(item.bbox and item.status == "ditemukan" for item, _ in doc.fields.values())
    page_report = report["1"]
    assert page_report["rules"] == len(values) == 7
    assert page_report["before"] == 0.0 and page_report["ratio"] == 0.8  # only the title stays unread
    assert len(page_report["uncovered"]) == 1


def test_known_types_only_gain_labelled_pairs_not_tables() -> None:
    page = rows_page([[(20, "Kode arsip :"), (160, "AR-1")], [(20, "Barang"), (300, "Jumlah"), (500, "Berat")],
                      [(20, "Kopi"), (300, "1"), (500, "2")], [(20, "Teh"), (300, "3"), (500, "4")]])
    doc = general_document(page, "ktp")
    read_dynamic(doc, [page], review_threshold=0.82, target=0.85)
    assert set(doc.fields) == {"lain.kode_arsip"}


def test_a_printed_label_of_the_types_own_column_fills_that_column_once() -> None:
    page = rows_page([[(20, "Nama Kepala Keluarga :"), (260, "BUDI CONTOH"), (600, "Desa/Kelurahan :"), (800, "SUKAMAJU")],
                      [(20, "Kecamatan :"), (260, "CIBEBER")]])
    doc = general_document(page, "kk")
    head = [w for w in page.words if w.text == "BUDI"][0]
    doc.fields["nama_kepala_keluarga"] = (ExtractedFieldCandidate(
        "nama_kepala_keluarga", "BUDI CONTOH", "ditemukan", 0.98, 1, bbox=head.bbox), None)
    doc.fields["kecamatan"] = (ExtractedFieldCandidate("kecamatan", "LAIN", "ditemukan", 0.98, 1, bbox=[1, 1, 2, 2]), None)
    read_dynamic(doc, [page], review_threshold=0.82, target=0.85)
    found = {name: (item.field_value, item.status) for name, (item, _) in doc.fields.items()}
    assert found["desa_kelurahan"] == ("SUKAMAJU", "perlu_verifikasi")  # missing column filled, for review
    assert "lain.nama_kepala_keluarga" not in found  # same value as the fixed reader: no duplicate
    assert found["kecamatan"][0] == "LAIN" and found["lain.kecamatan"][0] == "CIBEBER"  # a conflict stays visible


def test_a_signature_caption_is_not_the_head_of_family_label() -> None:
    from app.structured.evidence import labelled

    page = rows_page([[(20, "Nama Kepala Keluarga :"), (260, "BUDI CONTOH"), (600, "Desa/Kelurahan :"), (800, "SUKAMAJU")],
                      [(20, "Alamat :"), (260, "JL CONTOH 1")], [(20, "RT/RW :"), (260, "001/002")],
                      [(20, "KEPALA KELUARGA"), (700, "RINA PEJABAT")]])
    found = labelled(page, "kk")
    assert "nama_kepala_keluarga" not in found
    assert found["alamat"].value == "JL CONTOH 1" and found["rt_rw"].value == "001/002"  # neighbours still read


def test_model_proposals_are_kept_only_when_found_in_unread_lines() -> None:
    page = rows_page([[(20, "Nama :"), (120, "BUDI")], [(20, "Pejabat"), (200, "RINA CONTOH")],
                      [(20, "Kode arsip"), (200, "AR-77")]])
    doc = general_document(page, "ktp")
    nama = [w for w in page.words if w.text == "BUDI"][0]
    doc.fields["nama"] = (ExtractedFieldCandidate("nama", "BUDI", "ditemukan", 0.98, 1, bbox=nama.bbox), None)
    seen = []

    def reader(target, rows, kind):
        seen.append([" ".join(w.text for w in row) for row in rows])
        return [("Pejabat", "RINA CONTOH"), ("Kode arsip", "AR-77"), ("Nama", "BUDI"), ("Gelar", "DOKTOR"),
                ("NIK", "AR-77")]

    report = read_dynamic(doc, [page], review_threshold=0.82, target=0.85, open_reader=reader, max_model_pages=1)
    assert seen == [["Pejabat RINA CONTOH", "Kode arsip AR-77"]]  # the model only sees unread lines
    assert doc.fields["lain.pejabat"][0].field_value == "RINA CONTOH"
    assert doc.fields["lain.pejabat"][0].status == "perlu_verifikasi"
    assert doc.fields["lain.kode_arsip"][0].bbox is not None
    assert "lain.gelar" not in doc.fields and "lain.nama" not in doc.fields
    assert (report["1"]["model"], report["1"]["rejected"], report["1"]["ratio"]) == (2, 3, 1.0)
    assert "lain.nik" not in doc.fields  # identifiers never come from a model label
    assert doc.status == "needs_review"


def test_the_model_is_not_called_when_rules_already_cover_the_page() -> None:
    page = rows_page([[(20, "Nomor :"), (120, "A-1")]])
    doc = general_document(page)

    def reader(*_):
        raise AssertionError("not needed")

    assert read_dynamic(doc, [page], review_threshold=0.82, target=0.85, open_reader=reader, max_model_pages=1)["1"]["model"] == 0


def test_a_digital_kk_keeps_all_seventeen_columns_and_reports_coverage(pg_db, tmp_path, monkeypatch) -> None:
    import fitz
    from sqlalchemy import text

    from app.config import settings
    from app.ingest import IngestService, IngestWorker
    from app.security import EncryptedFileStore

    monkeypatch.setattr(settings, "ocr_device", "cpu")
    monkeypatch.setattr(settings, "workflow_enabled", True)
    with fitz.open() as pdf:
        sheet = pdf.new_page(width=1200, height=500)
        for r, row in enumerate(KK_ROWS):
            for x, cell in row:
                sheet.insert_text((x, 52 + 30 * r), cell, fontsize=10)
        raw = pdf.tobytes()
    store = EncryptedFileStore(tmp_path / "private")
    queued = IngestService(db=pg_db, store=store).enqueue_upload("kk.pdf", raw, "corp-a", "u-1", requested_types=("kk",))
    worker = IngestWorker(db=pg_db, store=store, worker_id="w-1")
    while worker.process_next_job():
        pass
    with pg_db.owner_session() as s:
        rows = s.execute(text("SELECT * FROM kk_members WHERE version_id = :v ORDER BY nik"), {"v": queued.version_id}).mappings().all()
        summary = s.scalar(text("SELECT summary FROM workflow_runs WHERE version_id = :v"), {"v": queued.version_id})
    assert [r["nik"] for r in rows] == ["3301010101900001", "3301014101920002"]
    assert [(r["pendidikan"], r["golongan_darah"], r["status_hubungan"], r["nama_ayah"]) for r in rows] == [
        ("SLTA/SEDERAJAT", "O", "KEPALA KELUARGA", "AYAH BUDI"), ("SARJANA", "TIDAK TAHU", "ISTERI", "AYAH SITI")]
    page = summary["coverage"]["1"]
    assert page["covered"] > page["lines"] // 2 and page["model"] == 0


def test_one_overlong_label_drops_that_item_not_the_whole_answer() -> None:
    from app.structured.qwen import decode_open

    items = [{"label": "Kecamatan", "value": "CIBEBER"}, {"label": "L" * 84, "value": "X"},
             {"label": "Provinsi", "value": "V" * 241}, {"label": "Kode Pos", "value": "40000"}]
    reply = {"choices": [{"finish_reason": "stop", "message": {"content": json.dumps({"items": items})}}]}
    assert decode_open(reply) == [("Kecamatan", "CIBEBER"), ("Kode Pos", "40000")]


def test_dash_placeholders_in_empty_rows_do_not_become_members() -> None:
    # OCR reads the printed "-" of an empty row as other dash-like symbols.
    page = rows_page([T1, [(20, "1"), (60, "BUDI"), (240, "3301010101900001")],
                      [(20, "5"), (60, "\u2022"), (240, "="), (500, "--"), (600, "\u2014")]])
    members, _ = read_kk_table(page, [member("3301010101900001", "BUDI")], review_threshold=0.82)
    assert len(members) == 1


def test_a_gap_reaching_the_next_label_is_inside_that_column_not_its_border() -> None:
    # Sex and place of birth nearly touch; the short place name leaves room before label (4).
    numbering = [(88, "(3)"), (288, "(4)"), (488, "(5)")]
    page = rows_page([numbering, [(20, "1"), (40, "PEREMPUAN"), (116, "BANDUNG"), (420, "12-06-2019")],
                      [(20, "2"), (40, "LAKI-LAKI"), (118, "BOGOR"), (420, "11-09-1989")]])
    members, _ = read_kk_table(page, [member("3301010101900001", "A"), member("3301014101920002", "B")],
                               review_threshold=0.82)
    assert [m.tempat_lahir for m in members] == ["BANDUNG", "BOGOR"]


def test_a_label_value_stops_where_the_line_jumps_to_the_next_column() -> None:
    from app.structured.evidence import labelled

    # OCR lost the colon of the right column, so the line reads on into its label and value.
    page = rows_page([[(20, "Alamat :"), (120, "JL CONTOH"), (700, "Kecamatan"), (850, "CIBEBER")]])
    assert labelled(page, "kk")["alamat"].value == "JL CONTOH"


def test_the_card_number_is_the_only_sixteen_digit_value_on_a_no_line() -> None:
    from app.structured.evidence import labelled

    # Table headers also start with "No"; only the card number has sixteen digits.
    page = rows_page([[(400, "KARTU KELUARGA")], [(380, "No. 3201010101200001")],
                      [(20, "No"), (60, "Nama Lengkap"), (300, "NIK")], [(20, "No."), (60, "Nama Ayah")],
                      [(20, "1"), (60, "BUDI"), (300, "3301010101900001")]])
    assert labelled(page, "kk")["nomor_kk"].value == "3201010101200001"
