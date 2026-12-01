"""The reading benchmark's scoring and tables, checked without any model."""

from __future__ import annotations

from scripts.reading_benchmark.agreement import note_agreement, word_marks
from scripts.reading_benchmark.folder import folder_documents, has_answer_key
from scripts.reading_benchmark.samples import LabelledDocument, TruthValue, labelled_documents, warmup_document
from scripts.reading_benchmark.scoring import ApplicationReading, mask_identity_numbers, score_application, score_text
from scripts.reading_benchmark.summary import by_kind, by_sample_size, examples, sizes_for

KTP = LabelledDocument(
    "KTP uji", "ktp", ".png", b"",
    (
        TruthValue("nik", "3174012501900007", "3174012501900007", is_identity_number=True),
        TruthValue("nama", "SITI RAHMAWATI", "SITI RAHMAWATI"),
        TruthValue("tanggal_lahir", "1990-01-25", "25-01-1990"),
    ),
)
KK = LabelledDocument(
    "KK uji", "kk", ".png", b"",
    tuple(
        TruthValue(name, value, value, row, is_identity_number=name == "nik")
        for row, (nik, nama) in enumerate((("3174012501900007", "BUDI SANTOSO"), ("3174016502920003", "SITI RAHMAWATI")), 1)
        for name, value in (("nik", nik), ("nama_lengkap", nama))
    ),
)


def _outcomes(results):
    return [result.outcome for result in results]


def test_text_scoring_ignores_spacing_and_reports_the_nearest_line_for_a_miss():
    text = "NIK : 3174012501900007\nNama : SITIRAHMAWATI\nTempat/Tgl Lahir : JAKARTA, 25-01-1980"
    results = score_text(KTP, text)

    assert _outcomes(results) == ["terbaca", "terbaca", "tidak_terbaca"]
    assert results[0].expected == results[0].got == "317401******0007"  # never a full identity number
    assert "25-01-1980" in results[2].got


def test_values_that_are_not_printed_are_left_out_of_text_scoring():
    document = LabelledDocument("Sertifikat uji", "sertifikat", ".jpg", b"", (TruthValue("tipe_sertifikat", "iso", None), TruthValue("penerbit", "PT Uji", "PT Uji")))

    assert [result.field for result in score_text(document, "Penerbit: PT Uji")] == ["penerbit"]


def test_application_scoring_separates_accepted_from_held_and_right_from_wrong():
    reading = ApplicationReading(
        "needs_review",
        {"nik": ("3174012501900007", "ditemukan"), "nama": ("SITI RAHMAWATl", "ditemukan"), "tanggal_lahir": ("1990-01-25", "perlu_verifikasi")},
    )

    assert _outcomes(score_application(KTP, reading)) == ["benar_otomatis", "salah_lolos", "benar_dicek"]
    assert _outcomes(score_application(KTP, ApplicationReading("needs_review"))) == ["tertahan"] * 3


def test_family_rows_are_matched_by_number_then_by_position():
    rows = [
        {"row_index": 1, "nik": "3174012501900007", "nama_lengkap": "BUDI SANTOSO", "status": "ditemukan"},
        {"row_index": 2, "nik": "3174016502920008", "nama_lengkap": "SITI RAHMAWATI", "status": "perlu_verifikasi"},  # last digit misread
    ]

    assert _outcomes(score_application(KK, ApplicationReading("needs_review", rows=rows))) == ["benar_otomatis", "benar_otomatis", "tertahan", "benar_dicek"]


def test_a_missing_family_member_passes_unnoticed_only_when_nobody_is_asked_to_look():
    one_row = [{"row_index": 1, "nik": "3174012501900007", "nama_lengkap": "BUDI SANTOSO", "status": "ditemukan"}]

    assert _outcomes(score_application(KK, ApplicationReading("ready", rows=one_row)))[2:] == ["salah_lolos"] * 2
    assert _outcomes(score_application(KK, ApplicationReading("needs_review", rows=one_row)))[2:] == ["tertahan"] * 2


def test_identity_numbers_are_masked_inside_longer_text():
    assert mask_identity_numbers("NIK 3174012501900007 a.n.") == "NIK 317401******0007 a.n."
    assert mask_identity_numbers("25-01-1990") == "25-01-1990"
    assert mask_identity_numbers(None) is None


def test_tables_by_sample_size_and_kind_add_up():
    rows = [
        {"name": f"d{i}", "kind": "ktp" if i % 2 else "kk", "seconds": 2.0, "outcomes": {"terbaca": 2, "tidak_terbaca": i % 2},
         "values": [{"outcome": "tidak_terbaca" if i % 2 else "terbaca"}]}
        for i in range(6)
    ]
    table = by_sample_size(rows, sizes=(3, 5, 10))

    assert [line["documents"] for line in table] == [3, 5]  # a size larger than the run is left out
    assert table[1] == {"documents": 5, "kinds": {"kk": 3, "ktp": 2}, "seconds_total": 10.0, "ms_per_document": 2000, "ms_median_per_document": 2000, "values": 12, "terbaca": 10, "tidak_terbaca": 2}
    assert by_kind(rows)["ktp"]["values"] == 9
    assert [row["name"] for row in examples(rows)] == ["d0", "d1", "d3"]  # kk has only clean rows, ktp only rows with a miss
    assert examples([{**row, "values": []} for row in rows]) == []  # private documents carry no values and are never shown


def test_sample_sizes_follow_the_number_of_documents():
    assert sizes_for(5) == (1, 2, 3, 4, 5)
    assert sizes_for(30) == (3, 5, 7, 10, 15, 20, 30)
    assert sizes_for(45) == (3, 5, 7, 10, 15, 20, 30, 40, 45)


def test_counts_are_added_up_and_give_a_time_per_page():
    rows = [{"name": "a", "kind": "pdf", "seconds": 6.0, "outcomes": {}, "counts": {"halaman": 3, "kata": 100}},
            {"name": "b", "kind": "gambar", "seconds": 2.0, "outcomes": {}, "counts": {"halaman": 1, "kata": 20}}]

    last = by_sample_size(rows)[-1]

    assert (last["documents"], last["counts"], last["ms_per_page"]) == (2, {"halaman": 4, "kata": 120}, 2000)


def test_agreement_counts_shared_words_without_keeping_them():
    secret = b"rahasia-sekali-pakai"
    reference = word_marks("Nama : BUDI SANTOSO\nAlamat JL MAWAR 12", secret)
    other = word_marks("nama BUDI SANT0SO alamat JL. MAWAR", secret)
    rows = [{"counts": {}, "marks": other}]

    note_agreement(rows, [reference])

    assert rows[0]["counts"] == {"kata_sama_dengan_acuan": 4, "kata_acuan": 5}  # nama, budi, alamat, mawar; "JL" and "12" are too short
    assert all("budi" not in mark.lower() for mark in reference)
    assert word_marks("BUDI", secret) != word_marks("BUDI", b"rahasia-lain")


def test_a_folder_becomes_private_documents_with_neutral_names_and_an_optional_key(tmp_path):
    (tmp_path / "KTP Budi Santoso.png").write_bytes(b"gambar")
    (tmp_path / "akta.pdf").write_bytes(b"%PDF-")
    (tmp_path / "catatan.txt").write_text("bukan pindaian")
    assert not has_answer_key(tmp_path)
    (tmp_path / "kunci-jawaban.csv").write_text("berkas,nama_data,nilai\nKTP Budi Santoso.png,nik,3174012501900007\nKTP Budi Santoso.png,nama,BUDI SANTOSO\n", encoding="utf-8")

    documents = folder_documents(tmp_path)

    assert [(d.name, d.kind, d.private) for d in documents] == [("berkas-1", "pdf", True), ("berkas-2", "gambar", True)]  # file-name order, any case
    assert [(v.field, v.is_identity_number) for v in documents[1].values] == [("nik", True), ("nama", False)]
    assert documents[0].values == () and has_answer_key(tmp_path)


def test_the_pool_is_a_fixed_mix_and_the_warmup_document_is_outside_it():
    first, second = labelled_documents(), labelled_documents()

    assert [d.name for d in first] == [d.name for d in second]
    assert [d.payload for d in first[:6]] == [d.payload for d in second[:6]]
    assert [d.kind for d in first[:6]] == ["ktp", "sertifikat", "ktp", "kk", "ktp", "sertifikat"]
    assert {kind: sum(d.kind == kind for d in first) for kind in ("ktp", "kk", "sertifikat")} == {"ktp": 30, "kk": 10, "sertifikat": 20}
    assert warmup_document().payload not in {d.payload for d in first}
