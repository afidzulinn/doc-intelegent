"""Unit tests for PaddleOCR-VL-1.6 / 1.5 adapter, table parser, and loop detection."""

from __future__ import annotations

from app.vlm_adapter import (
    parse_vlm_tables,
    repeated_line_share,
    resolve_vlm_artifacts,
)


def test_resolve_vlm_artifacts_paths() -> None:
    vl16 = resolve_vlm_artifacts("1.6")
    assert vl16.model_path.name == "PaddleOCR-VL-1.6-GGUF.gguf"
    assert vl16.mmproj_path.name == "PaddleOCR-VL-1.6-GGUF-mmproj.gguf"
    vl15 = resolve_vlm_artifacts("1.5")
    assert vl15.model_path.name == "PaddleOCR-VL-1.5.gguf"


def test_parse_html_table_with_colspan_and_rowspan() -> None:
    html_out = (
        "<table>"
        "<tr><th rowspan='2'>No</th><th colspan='2'>Ekspor</th></tr>"
        "<tr><th>Komoditas</th><th>Nilai</th></tr>"
        "<tr><td>1</td><td>Kopi Arabika</td><td>USD 120.000</td></tr>"
        "<tr><td>2</td><td>Kakao</td><td>USD 85.500</td></tr>"
        "</table>"
    )
    tables = parse_vlm_tables(html_out, page_num=1, page_size=(1000.0, 800.0))
    assert len(tables) == 1
    tbl = tables[0]
    assert tbl.n_rows == 4
    assert tbl.n_cols == 3
    matrix = tbl.to_matrix()
    assert matrix[0][0] == "No"
    assert matrix[0][1] == "Ekspor"
    assert matrix[1][1] == "Komoditas"
    assert matrix[2] == ["1", "Kopi Arabika", "USD 120.000"]
    assert matrix[3] == ["2", "Kakao", "USD 85.500"]


def test_parse_markdown_table_fallback() -> None:
    md_out = (
        "| No | Nama | NIK |\n"
        "| --- | --- | --- |\n"
        "| 1 | BUDI SANTOSO | 3201011205850001 |\n"
        "| 2 | SITI AMINAH | 3201015407880002 |\n"
    )
    tables = parse_vlm_tables(md_out, page_num=2, page_size=(1200.0, 900.0))
    assert len(tables) == 1
    assert tables[0].n_rows == 3
    assert tables[0].n_cols == 3
    assert tables[0].headers == ["No", "Nama", "NIK"]
    assert tables[0].to_matrix()[1] == ["1", "BUDI SANTOSO", "3201011205850001"]


def test_parse_otsl_table_with_colspan_and_rowspan() -> None:
    otsl = (
        "<fcel>No<fcel>Ekspor<lcel><nl>"
        "<ucel><fcel>Komoditas<fcel>Nilai (USD)<nl>"
        "<fcel>1<fcel>Kopi Arabika<fcel>120.000<nl>"
        "<fcel>2<fcel>Kakao Olahan<fcel>85.500<nl>"
    )
    tables = parse_vlm_tables(otsl, page_num=1, page_size=(880.0, 420.0))
    assert len(tables) == 1
    tbl = tables[0]
    assert tbl.n_rows == 4
    assert tbl.n_cols == 3
    by_rc = {(c.row, c.col): c for c in tbl.cells}
    assert by_rc[(0, 0)].row_span == 2
    assert by_rc[(0, 1)].col_span == 2
    assert tbl.to_matrix()[2] == ["1", "Kopi Arabika", "120.000"]
    assert tbl.to_matrix()[3] == ["2", "Kakao Olahan", "85.500"]


def test_repeated_line_share_detects_runaway_loop() -> None:
    clean = "Baris satu\nBaris dua\nBaris tiga\nBaris empat"
    assert repeated_line_share(clean) == 0.0
    looped = "\n".join(["1 | A | B"] * 12 + ["Header"])
    assert repeated_line_share(looped) > 0.8
