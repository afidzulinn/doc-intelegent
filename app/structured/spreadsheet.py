"""In-memory exports. Inputs must already have passed version, review and masking checks."""
from __future__ import annotations

import csv
import io
import json
import re
from xml.sax.saxutils import escape
from zipfile import ZIP_DEFLATED, ZipFile

XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
_PACKAGE = "http://schemas.openxmlformats.org/package/2006"
_SHEET = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_RELS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_BAD_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")


def _rows(detail: dict):
    yield ("section", "field_or_row", "value", "status", "confidence", "page_num", "bbox")
    for item in detail["fields"]:
        yield ("field", item["field_name"], item["field_value"], item["status"], item["confidence"],
               item["page_num"], json.dumps(item["bbox"]) if item["bbox"] is not None else "")
    for member in detail["kk_members"]:
        summary = " | ".join(v for v in (member.get("nama_lengkap"), member.get("nik"), member.get("tanggal_lahir")) if v)
        yield ("kk_member", f"baris_{member['row_index']}", summary, member["status"], member["confidence"],
               member["page_num"], json.dumps(member["bbox"]) if member.get("bbox") is not None else "")
    for pair in detail["generic_pairs"]:
        yield ("generic_pair", pair["label"], pair["value"], "ditemukan", "", pair["page_num"], "")
    for table in detail["detected_tables"]:
        for index, row in enumerate(table.get("rows", []), 1):
            yield ("table", f"{table['table_id']}:row_{index}", " | ".join(map(str, row)),
                   "ditemukan", "", table["page_num"], "")


def csv_bytes(detail: dict) -> bytes:
    def literal(value):
        if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
            return "'" + value
        return value

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerows([literal(cell) for cell in row] for row in _rows(detail))
    return buf.getvalue().encode("utf-8-sig")


def _relationship(kind: str, target: str) -> str:
    return (f'<Relationships xmlns="{_PACKAGE}/relationships">'
            f'<Relationship Id="rId1" Type="{_RELS}/{kind}" Target="{target}"/></Relationships>')


def xlsx_bytes(detail: dict) -> bytes:
    """Write inline text cells so leading zeroes and source strings can never become Excel formulas."""
    buf = io.BytesIO()
    with ZipFile(buf, "w", ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", f'<Types xmlns="{_PACKAGE}/content-types">'
                         '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                         '<Default Extension="xml" ContentType="application/xml"/>'
                         f'<Override PartName="/xl/workbook.xml" ContentType="{XLSX_TYPE}.main+xml"/>'
                         '<Override PartName="/xl/worksheets/sheet1.xml" '
                         'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>')
        archive.writestr("_rels/.rels", _relationship("officeDocument", "xl/workbook.xml"))
        archive.writestr("xl/_rels/workbook.xml.rels", _relationship("worksheet", "worksheets/sheet1.xml"))
        archive.writestr("xl/workbook.xml", f'<workbook xmlns="{_SHEET}" xmlns:r="{_RELS}">'
                         '<sheets><sheet name="Ekstraksi" sheetId="1" r:id="rId1"/></sheets></workbook>')
        with archive.open("xl/worksheets/sheet1.xml", "w") as sheet:
            sheet.write((f'<worksheet xmlns="{_SHEET}"><sheetViews><sheetView workbookViewId="0">'
                         '<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>'
                         '</sheetView></sheetViews><cols>').encode())
            for i, width in enumerate((18, 28, 50, 22, 14, 14, 45), 1):
                sheet.write(f'<col min="{i}" max="{i}" width="{width}" customWidth="1"/>'.encode())
            sheet.write(b'</cols><sheetData>')
            for index, row in enumerate(_rows(detail), 1):
                cells = []
                for col, value in zip("ABCDEFG", row, strict=True):
                    if value is None:
                        continue
                    text = escape(_BAD_XML.sub("", str(value)))
                    if len(str(value)) > 32767 or index > 1048576:
                        raise ValueError("xlsx_limit")
                    cells.append(f'<c r="{col}{index}" t="inlineStr"><is><t xml:space="preserve">{text}</t></is></c>')
                sheet.write(f'<row r="{index}">{"".join(cells)}</row>'.encode())
            sheet.write(f'</sheetData><autoFilter ref="A1:G{index}"/></worksheet>'.encode())
    return buf.getvalue()
