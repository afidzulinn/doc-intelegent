"""Offline intake normalization: DOCX and XLSX uploads become text PDFs before validation.

The rest of the pipeline (page inspection, evidence bbox, page preview, RLS) only knows PDF and
images, so Office files are converted once at the door instead of teaching every stage a new format.
Parsing uses only the standard library on the OOXML zip container; no macro, formula, or external
link is ever evaluated.
"""

from __future__ import annotations

import io
import re
import zipfile
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from reportlab.platypus.doctemplate import LayoutError

from app.security import ValidationError

ZIP_MAGIC = b"PK\x03\x04"
MAX_UNCOMPRESSED_BYTES = 60 * 1024 * 1024
MAX_XML_PART_BYTES = 25 * 1024 * 1024
MAX_BLOCKS = 6000
MAX_SHEET_ROWS = 2000
MAX_SHEET_COLS = 12
MAX_CELL_CHARS = 400
TABLE_LIMIT = "Tabel Office melebihi batas konversi. Bagi tabel atau unggah PDF."
INVALID_OFFICE = "Berkas Office rusak atau bukan arsip OOXML yang valid"

W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
S_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
R_NS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"

# A block is ("heading" | "text", str) or ("table", list[list[str]]).
Block = tuple[str, object]


def _read_xml_part(archive: zipfile.ZipFile, name: str) -> ET.Element:
    info = archive.getinfo(name)
    if info.file_size > MAX_XML_PART_BYTES:
        raise ValidationError("Bagian XML Office terlalu besar. Bagi berkas atau unggah PDF.")
    data = archive.read(name)
    if b"<!DOCTYPE" in data or b"<!ENTITY" in data:
        raise ValidationError("Berkas Office memuat deklarasi DTD/entitas yang tidak diizinkan")
    try:
        return ET.fromstring(data)
    except ET.ParseError as exc:
        raise ValidationError(INVALID_OFFICE) from exc


def _open_archive(raw_bytes: bytes) -> zipfile.ZipFile:
    try:
        archive = zipfile.ZipFile(io.BytesIO(raw_bytes))
    except zipfile.BadZipFile as exc:
        raise ValidationError(INVALID_OFFICE) from exc
    if sum(i.file_size for i in archive.infolist()) > MAX_UNCOMPRESSED_BYTES:
        archive.close()
        raise ValidationError("Berkas Office melebihi batas ukuran setelah diekstrak")
    return archive


def _docx_paragraph_text(par: ET.Element) -> str:
    parts: list[str] = []
    for node in par.iter():
        if node.tag == f"{W_NS}t" and node.text:
            parts.append(node.text)
        elif node.tag in (f"{W_NS}tab", f"{W_NS}br"):
            parts.append(" ")
    return "".join(parts).strip()


def _docx_blocks(archive: zipfile.ZipFile) -> list[Block]:
    body = _read_xml_part(archive, "word/document.xml").find(f"{W_NS}body")
    blocks: list[Block] = []
    for child in list(body) if body is not None else []:
        if child.tag == f"{W_NS}p":
            text = _docx_paragraph_text(child)
            if not text:
                continue
            style = child.find(f"{W_NS}pPr/{W_NS}pStyle")
            style_name = (style.get(f"{W_NS}val") or "") if style is not None else ""
            kind = "heading" if re.match(r"(?i)(heading|judul|title)", style_name) else "text"
            blocks.append((kind, text))
        elif child.tag == f"{W_NS}tbl":
            rows = [
                [" ".join(filter(None, (_docx_paragraph_text(p) for p in cell.iter(f"{W_NS}p")))) for cell in row.findall(f"{W_NS}tc")]
                for row in child.findall(f"{W_NS}tr")
            ]
            rows = [r for r in rows if any(r)]
            if rows:
                if len(rows) > MAX_SHEET_ROWS or any(len(row) > MAX_SHEET_COLS for row in rows):
                    raise ValidationError(TABLE_LIMIT)
                blocks.append(("table", rows))
        if len(blocks) > MAX_BLOCKS:
            raise ValidationError("Dokumen Word terlalu panjang. Bagi berkas atau unggah PDF.")
    return blocks


def _column_index(cell_ref: str) -> int:
    letters = re.match(r"[A-Z]+", cell_ref or "A")
    idx = 0
    for ch in letters.group(0) if letters else "A":
        idx = idx * 26 + (ord(ch) - 64)
    return idx - 1


def _xlsx_blocks(archive: zipfile.ZipFile) -> list[Block]:
    names = set(archive.namelist())
    shared: list[str] = []
    if "xl/sharedStrings.xml" in names:
        for si in _read_xml_part(archive, "xl/sharedStrings.xml").findall(f"{S_NS}si"):
            shared.append("".join(t.text or "" for t in si.iter(f"{S_NS}t")))

    workbook = _read_xml_part(archive, "xl/workbook.xml")
    rels: dict[str, str] = {}
    if "xl/_rels/workbook.xml.rels" in names:
        for rel in _read_xml_part(archive, "xl/_rels/workbook.xml.rels"):
            rels[rel.get("Id", "")] = rel.get("Target", "")

    blocks: list[Block] = []
    for order, sheet in enumerate(workbook.iter(f"{S_NS}sheet"), start=1):
        target = rels.get(sheet.get(f"{R_NS}id", ""), f"worksheets/sheet{order}.xml").lstrip("/")
        part = target if target.startswith("xl/") else f"xl/{target}"
        if part not in names:
            raise ValidationError(INVALID_OFFICE)
        rows: list[list[str]] = []
        for row in _read_xml_part(archive, part).iter(f"{S_NS}row"):
            cells: dict[int, str] = {}
            next_col = 0
            for cell in row.findall(f"{S_NS}c"):
                col = _column_index(cell.get("r", "")) if cell.get("r") else next_col
                next_col = col + 1
                value_node = cell.find(f"{S_NS}v")
                if cell.find(f"{S_NS}f") is not None and (value_node is None or not value_node.text):
                    raise ValidationError("Rumus Excel belum memiliki hasil tersimpan. Hitung ulang dan simpan berkas atau unggah PDF.")
                if cell.get("t") == "s":
                    index = value_node.text if value_node is not None else None
                    if not index or not index.isdecimal() or len(index) > 10 or int(index) >= len(shared):
                        raise ValidationError(INVALID_OFFICE)
                    value = shared[int(index)]
                elif cell.get("t") == "inlineStr":
                    value = "".join(t.text or "" for t in cell.iter(f"{S_NS}t"))
                else:
                    value = (value_node.text or "") if value_node is not None else ""
                if value.strip():
                    if col >= MAX_SHEET_COLS or len(rows) >= MAX_SHEET_ROWS or len(value.strip()) > MAX_CELL_CHARS:
                        raise ValidationError(TABLE_LIMIT)
                    if col in cells:
                        raise ValidationError(INVALID_OFFICE)
                    cells[col] = value.strip()
            if cells:
                rows.append([cells.get(i, "") for i in range(max(cells) + 1)])
        if rows:
            blocks.append(("heading", f"Lembar: {sheet.get('name', f'Sheet{order}')}"))
            blocks.append(("table", rows))
    return blocks


def _render_blocks_to_pdf(title: str, blocks: list[Block], *, wide: bool) -> bytes:
    styles = getSampleStyleSheet()
    body = ParagraphStyle("body", parent=styles["BodyText"], fontSize=10, leading=13.5)
    heading = ParagraphStyle("heading", parent=styles["Heading3"], fontSize=12, leading=15, spaceBefore=8)
    cell_style = ParagraphStyle("cell", parent=body, fontSize=8, leading=10)
    page_size = landscape(A4) if wide else A4
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=page_size, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm, bottomMargin=16 * mm, title=title)
    usable_width = page_size[0] - 36 * mm

    flow: list[object] = []
    for kind, payload in blocks:
        if kind == "table":
            rows = payload  # type: ignore[assignment]
            n_cols = max(len(r) for r in rows)  # type: ignore[union-attr]
            data = [[Paragraph(escape(str(c)), cell_style) for c in r + [""] * (n_cols - len(r))] for r in rows]  # type: ignore[union-attr]
            table = Table(data, colWidths=[usable_width / n_cols] * n_cols, repeatRows=1)
            table.setStyle(
                TableStyle(
                    [
                        ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
                        ("BACKGROUND", (0, 0), (-1, 0), colors.whitesmoke),
                        ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ]
                )
            )
            flow.extend([table, Spacer(1, 8)])
        else:
            flow.append(Paragraph(escape(str(payload)), heading if kind == "heading" else body))
    if not flow:
        raise ValidationError("Berkas Office tidak memuat teks yang dapat diproses")
    try:
        doc.build(flow)
    except LayoutError as exc:
        raise ValidationError(TABLE_LIMIT) from exc
    return buf.getvalue()


def normalize_office_upload(filename: str, raw_bytes: bytes) -> tuple[str, bytes]:
    """Return (filename, bytes) unchanged for PDF/images, or a rendered PDF for DOCX/XLSX.

    Other zip containers (PPTX, plain ZIP, macro-enabled or encrypted Office files) are left
    untouched and are rejected by the magic-byte validation that follows.
    """
    if not raw_bytes.startswith(ZIP_MAGIC):
        return filename, raw_bytes
    try:
        with _open_archive(raw_bytes) as archive:
            names = set(archive.namelist())
            if any(n.lower().endswith("/vbaproject.bin") for n in names):
                return filename, raw_bytes
            if "word/document.xml" in names:
                blocks, wide = _docx_blocks(archive), False
            elif "xl/workbook.xml" in names:
                blocks, wide = _xlsx_blocks(archive), True
            else:
                return filename, raw_bytes
    except (zipfile.BadZipFile, KeyError, RuntimeError, OSError) as exc:
        raise ValidationError(INVALID_OFFICE) from exc
    return f"{filename}.pdf", _render_blocks_to_pdf(filename, blocks, wide=wide)
