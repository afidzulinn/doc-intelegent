"""Fictional Kartu Keluarga fixtures with full ground truth, image variants and leakage-safe splits.

Every name, number and date is generated from a seed: no real person's data. Each source document
is one household. Its variants (scan, photo, rotation, blur, compression, low resolution) keep the
source_document_id and household_id and always land in the split of their source. The split of a
household is a function of its id only, so threshold tuning on train or validation never moves a
test document. `metadata/test_lock.json` freezes the test ground truth: a later build that changes
it fails unless the lock is rewritten on purpose.
"""

from __future__ import annotations

import copy
import hashlib
import io
import json
import random
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import cv2
import fitz
import numpy as np
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas

from scripts.evaluation import GT_SCHEMA
from scripts.evaluation.entities import MEMBER_FIELDS
from scripts.evaluation.geometry import normalise, project, union

GENERATOR_VERSION = "kk-synthetic-1"
PAGE = (1100.0, 780.0)  # landscape points
SLOTS = 10
FIRST = ["ANDI", "BUDI", "CITRA", "DEWI", "EKO", "FITRI", "GILANG", "HANA", "INDRA", "JOKO", "KARTIKA", "LESTARI",
         "MAYA", "NUGROHO", "OKTA", "PUTRI", "RIZKY", "SARI", "TEGUH", "WULAN", "YOGA", "ZAHRA"]
LAST = ["SAPUTRA", "WIJAYA", "PRATAMA", "KUSUMA", "HIDAYAT", "SANTOSO", "LESTARI", "PURNAMA", "SETIAWAN", "MAHARANI",
        "NUGRAHA", "RAHAYU", "SUSANTO", "WIBOWO", "HALIM", "SIREGAR"]
LONG = ["KUSUMAWARDHANA", "PRAMESWARI", "ADIWIJAYA", "NUGRAHANINGSIH", "PURBANEGARA"]
CITIES = ["BANDUNG", "SURABAYA", "SEMARANG", "YOGYAKARTA", "MEDAN", "MAKASSAR", "PADANG", "MALANG", "BOGOR", "DENPASAR"]
STREETS = ["JL. MELATI", "JL. KENANGA", "JL. MAWAR", "JL. CEMPAKA", "JL. ANGGREK", "GG. DAMAI", "JL. MERPATI"]
VILLAGES = ["SUKAMAJU", "MEKARSARI", "CIPTAMULYA", "SIDOREJO", "MARGAHAYU", "TAMANSARI"]
DISTRICTS = ["CIBEUNYING", "TEGALSARI", "GAJAHMUNGKUR", "UMBULHARJO", "MEDAN BARU", "RAPPOCINI"]
REGENCIES = ["KOTA BANDUNG", "KOTA SURABAYA", "KOTA SEMARANG", "KOTA YOGYAKARTA", "KOTA MEDAN", "KOTA MAKASSAR"]
PROVINCES = ["JAWA BARAT", "JAWA TIMUR", "JAWA TENGAH", "DI YOGYAKARTA", "SUMATERA UTARA", "SULAWESI SELATAN"]
SCHOOL = ["DIPLOMA IV/STRATA I", "SLTA/SEDERAJAT", "SLTP/SEDERAJAT", "TAMAT SD/SEDERAJAT", "DIPLOMA III"]
JOBS = ["KARYAWAN SWASTA", "WIRASWASTA", "PEGAWAI NEGERI SIPIL", "GURU", "PEDAGANG", "PETANI/PEKEBUN"]
RELIGION = ["ISLAM", "KRISTEN", "KATHOLIK", "HINDU", "BUDHA"]
BLOOD = ["A", "B", "AB", "O", "TIDAK TAHU"]

# Scenario name -> options. Every scenario is built for both templates and SEEDS_PER_SCENARIO seeds.
SCENARIOS: dict[str, dict] = {
    "members_1": {"members": 1}, "members_2": {"members": 2}, "members_3": {"members": 3},
    "members_5": {"members": 5}, "members_8": {"members": 8}, "members_10": {"members": 10},
    "long_name": {"members": 4, "long_name": True}, "similar_names": {"members": 5, "similar_names": True},
    "missing_optional": {"members": 4, "missing_optional": True}, "partial_rows": {"members": 3, "partial_rows": True},
    "missing_row_number": {"members": 4, "missing_row_number": True},
    "duplicate_row_number": {"members": 4, "duplicate_row_number": True},
    "missing_table_b_row": {"members": 4, "missing_b_row": True},
    "numbered_empty_rows": {"members": 3, "numbered_empty": True}, "broken_lines": {"members": 5, "broken_lines": True},
    "multi_page": {"members": 6, "multi_page": True},
}
TEMPLATES = ("kk-2016", "kk-2010")
SEEDS_PER_SCENARIO = 2
# Variant name -> (input_source, quality tag). "digital" is the clean PDF.
VARIANTS = {
    "digital": ("digital_pdf", "clean"), "scan": ("scanned_pdf", "scanned"), "low_resolution": ("scanned_image", "low_resolution"),
    "photo": ("smartphone_photo", "perspective_shadow_glare_blur"), "rotated": ("scanned_image", "rotated_4deg"),
    "rotated_90": ("scanned_image", "rotated_90deg"), "blur": ("scanned_image", "blur"), "compression": ("scanned_image", "jpeg_q20"),
}
SPLIT_SHARES = (("test", 0.25), ("validation", 0.15), ("train", 0.60))


def split_of(household_id: str) -> str:
    """Stable split from the household id alone."""
    u = int(hashlib.sha256(household_id.encode()).hexdigest()[:8], 16) / 0xFFFFFFFF
    edge = 0.0
    for name, share in SPLIT_SHARES:
        edge += share
        if u < edge:
            return name
    return SPLIT_SHARES[-1][0]


# ---- people -------------------------------------------------------------------------------------

def _nik(rng: random.Random, iso: str, female: bool, region: str) -> str:
    y, m, d = iso.split("-")
    day = int(d) + (40 if female else 0)
    return f"{region}{day:02d}{m}{y[2:]}{rng.randint(1, 60):04d}"


def _date(rng: random.Random, start: int, end: int) -> str:
    return f"{rng.randint(start, end)}-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}"


def _family(rng: random.Random, opts: dict) -> tuple[dict, list[dict]]:
    region = f"{rng.choice([32, 33, 34, 35, 12, 73])}{rng.randint(1, 79):02d}{rng.randint(1, 30):02d}"
    surname = rng.choice(LAST)
    father, mother = f"{rng.choice(FIRST)} {surname}", f"{rng.choice(FIRST)} {rng.choice(LAST)}"
    married = _date(rng, 1995, 2012)
    members = []
    n = opts["members"]
    for k in range(n):
        if k == 0:
            name, female, born, role = father, False, _date(rng, 1960, 1985), "KEPALA KELUARGA"
        elif k == 1:
            name, female, born, role = mother, True, _date(rng, 1962, 1988), "ISTRI"
        else:
            female = rng.random() < 0.5
            name = f"{rng.choice(FIRST)} {surname}"
            born, role = _date(rng, 1996, 2022), "ANAK"
        if opts.get("similar_names") and k >= 2:
            name = f"ANDI {surname}" + ("A" if k % 2 else "I") if k < 4 else name
        if opts.get("long_name") and k == 2:
            name = f"{rng.choice(FIRST)} {rng.choice(LONG)} {rng.choice(LONG)} {surname}"
        adult = k < 2
        m = {
            "nama_lengkap": name, "nik": _nik(rng, born, female, region), "jenis_kelamin": "PEREMPUAN" if female else "LAKI-LAKI",
            "tempat_lahir": rng.choice(CITIES), "tanggal_lahir": born, "agama": rng.choice(RELIGION),
            "pendidikan": rng.choice(SCHOOL), "jenis_pekerjaan": rng.choice(JOBS) if adult else "PELAJAR/MAHASISWA",
            "golongan_darah": rng.choice(BLOOD), "status_perkawinan": "KAWIN TERCATAT" if adult else "BELUM KAWIN",
            "tanggal_perkawinan": married if adult and n > 1 else None, "status_hubungan": role,
            "kewarganegaraan": "WNI", "no_paspor": None, "no_kitap": None,
            "nama_ayah": f"{rng.choice(FIRST)} {rng.choice(LAST)}" if adult else father,
            "nama_ibu": f"{rng.choice(FIRST)} {rng.choice(LAST)}" if adult else mother,
        }
        if n == 1:
            m["status_perkawinan"], m["tanggal_perkawinan"] = "BELUM KAWIN", None
        if opts.get("missing_optional") and k % 2:
            m["golongan_darah"] = None
        if opts.get("partial_rows") and k == n - 1:
            m["agama"], m["pendidikan"] = None, None
        members.append(m)
    issued = _date(rng, 2016, 2024)
    rt, rw = f"{rng.randint(1, 20):03d}", f"{rng.randint(1, 15):03d}"
    header = {
        "nomor_kk": f"{region}{issued[8:10]}{issued[5:7]}{issued[2:4]}{rng.randint(1, 9999):04d}",
        "nama_kepala_keluarga": father, "alamat": f"{rng.choice(STREETS)} NO. {rng.randint(1, 120)}", "rt": rt, "rw": rw,
        "desa_kelurahan": rng.choice(VILLAGES), "kecamatan": rng.choice(DISTRICTS), "kabupaten_kota": rng.choice(REGENCIES),
        "kode_pos": f"{rng.randint(10, 99)}{rng.randint(100, 999)}", "provinsi": rng.choice(PROVINCES),
    }
    return {**header, "tanggal_terbit": issued}, members


def _printed(field_name: str, value: str | None) -> str:
    if value is None:
        return "-"
    if field_name.startswith("tanggal"):
        y, m, d = value.split("-")
        return f"{d}-{m}-{y}"
    return value


# ---- layout -------------------------------------------------------------------------------------

COLUMNS = {
    "kk-2016": {"A": [30, 55, 250, 372, 452, 560, 640, 712, 850, 990, 1070],
                "B": [30, 55, 180, 280, 420, 510, 600, 690, 880, 1070]},
    "kk-2010": {"A": [30, 58, 262, 384, 460, 566, 646, 716, 846, 984, 1070],
                "B": [30, 58, 186, 288, 424, 512, 598, 686, 878, 1070]},
}
TITLES = {
    "A": ["No", "Nama Lengkap", "NIK", "Jenis Kelamin", "Tempat Lahir", "Tanggal Lahir", "Agama", "Pendidikan",
          "Jenis Pekerjaan", "Golongan Darah"],
    "B": ["No", "Status Perkawinan", "Tanggal Perkawinan", "Status Hubungan", "Kewarganegaraan", "No. Paspor",
          "No. KITAP", "Nama Ayah", "Nama Ibu"],
}


@dataclass
class _Page:
    number: int
    lines: list = field(default_factory=list)


class _Sheet:
    """Draws on a reportlab canvas with top-left coordinates and records every string's box."""

    def __init__(self, broken: bool, rng: random.Random):
        self.buffer = io.BytesIO()
        self.c = canvas.Canvas(self.buffer, pagesize=PAGE, invariant=1)
        self.pages = [_Page(1)]
        self.broken, self.rng = broken, rng

    def new_page(self) -> None:
        self.c.showPage()
        self.pages.append(_Page(len(self.pages) + 1))

    def text(self, s: str, x: float, base: float, size: float = 8.0, bold: bool = False, centre: bool = False) -> list[float]:
        font = "Helvetica-Bold" if bold else "Helvetica"
        width = stringWidth(s, font, size)
        if centre:
            x -= width / 2
        self.c.setFont(font, size)
        self.c.drawString(x, PAGE[1] - base, s)
        box = [x, base - 0.78 * size, x + width, base + 0.22 * size]
        self.pages[-1].lines.append({"page": self.pages[-1].number, "bbox": normalise(box, PAGE), "text": s})
        return box

    def line(self, x1: float, y1: float, x2: float, y2: float) -> None:
        if self.broken and self.rng.random() < 0.35:  # a gap in the printed grid
            mx, my = (x1 + x2) / 2, (y1 + y2) / 2
            gx, gy = (x2 - x1) * 0.18, (y2 - y1) * 0.18
            self.c.line(x1, PAGE[1] - y1, mx - gx, PAGE[1] - (my - gy))
            self.c.line(mx + gx, PAGE[1] - (my + gy), x2, PAGE[1] - y2)
        else:
            self.c.line(x1, PAGE[1] - y1, x2, PAGE[1] - y2)


def _labelled(sheet: _Sheet, label: str, value: str, x: float, base: float, colon_x: float, attach: bool) -> list[float]:
    if attach:
        sheet.text(label + " :", x, base)
    else:
        sheet.text(label, x, base)
        sheet.text(":", colon_x, base)
    return sheet.text(value, colon_x + 10, base)


def _table(sheet: _Sheet, tid: str, top: float, xs: list[int], members: list[dict | None], opts: dict,
           evidence: dict, owners: list[str | None]) -> dict:
    """Draw one numbered table with SLOTS rows. members[i] is the member printed in slot i (or None)."""
    page = sheet.pages[-1].number
    fields = MEMBER_FIELDS[:9] if tid == "A" else MEMBER_FIELDS[9:]
    first_col = 1 if tid == "A" else 10
    for i, title in enumerate(TITLES[tid]):
        sheet.text(title, xs[i] + 3, top + 12, 6.5, bold=True)
    for i in range(len(fields)):
        sheet.text(f"({first_col + i})", (xs[i + 1] + xs[i + 2]) / 2, top + 26, 6.5, centre=True)
    body = top + 30
    heights = [26 if (m and tid == "A" and opts.get("long_name") and len(m["nama_lengkap"]) > 24) else 17 for m in members]
    bottom = body + sum(heights)
    for x in xs:
        sheet.line(x, top, x, bottom)
    sheet.line(xs[0], top, xs[-1], top)
    sheet.line(xs[0], body, xs[-1], body)
    rows, y = [], body
    for slot, (member, h) in enumerate(zip(members, heights), start=1):
        sheet.line(xs[0], y + h, xs[-1], y + h)
        base = y + 12
        number = None
        if member is not None:
            number = str(slot)
            if opts.get("missing_row_number") and tid == "A" and slot == 3:
                number = None
            if opts.get("duplicate_row_number") and tid == "A" and slot == 3:
                number = "2"
        elif opts.get("numbered_empty"):
            number = str(slot)
        if number:
            sheet.text(number, xs[0] + 4, base)
        cells = [{"column": 0, "field": "no", "bbox": normalise([xs[0], y, xs[1], y + h], PAGE), "text": number or "",
                  "row_span": 1, "col_span": 1}]
        for i, name in enumerate(fields):
            box = normalise([xs[i + 1], y, xs[i + 2], y + h], PAGE)
            value = member.get(name) if member else None
            printed = _printed(name, value) if member else ""
            if member is not None:
                if name == "nama_lengkap" and h > 17:
                    words = printed.split()
                    half = (len(words) + 1) // 2
                    sheet.text(" ".join(words[:half]), xs[i + 1] + 3, base)
                    sheet.text(" ".join(words[half:]), xs[i + 1] + 3, base + 10)
                elif printed and not (opts.get("partial_rows") and value is None and name in ("agama", "pendidikan")):
                    sheet.text(printed, xs[i + 1] + 3, base)
            cells.append({"column": first_col + i, "field": name, "bbox": box, "text": value or "", "printed": printed,
                          "row_span": 1, "col_span": 1})
            if member is not None and value is not None:
                evidence[f"{owners[slot - 1]}.{name}"] = {"page": page, "bbox": box, "printed": printed}
        rows.append({"row_id": f"{tid}{slot}", "physical_index": slot, "printed_number": number, "empty": member is None,
                     "bbox": normalise([xs[0], y, xs[-1], y + h], PAGE), "cells": cells})
        y += h
    return {"table_id": tid, "page": page, "bbox": normalise([xs[0], top, xs[-1], bottom], PAGE),
            "columns": {str(first_col + i): f for i, f in enumerate(fields)}, "rows": rows}


def _box(boxes: list) -> list[float]:
    """Union of boxes that are known to be non-empty."""
    out = union(boxes)
    assert out is not None
    return out


def render_source(source_id: str, scenario: str, template: str, seed: int) -> tuple[bytes, dict]:
    """One clean digital KK PDF and its ground truth."""
    opts = SCENARIOS[scenario]
    rng = random.Random(f"{GENERATOR_VERSION}:{source_id}:{seed}")
    values, members = _family(rng, opts)
    sheet = _Sheet(bool(opts.get("broken_lines")), rng)
    xs = COLUMNS[template]
    attach = template == "kk-2010"
    evidence, regions = {}, []
    t1 = sheet.text("KARTU KELUARGA", PAGE[0] / 2, 46, 16, bold=True, centre=True)
    box = sheet.text(f"No. {values['nomor_kk']}", PAGE[0] / 2, 66, 12, bold=True, centre=True)
    no_w = stringWidth("No. ", "Helvetica-Bold", 12)
    evidence["header.nomor_kk"] = {"page": 1, "bbox": normalise([box[0] + no_w, box[1], box[2], box[3]], PAGE),
                                   "printed": values["nomor_kk"]}
    left = (("Nama Kepala Keluarga", "nama_kepala_keluarga"), ("Alamat", "alamat"), ("RT/RW", "rt_rw"),
            ("Desa/Kelurahan", "desa_kelurahan"))
    right = (("Kecamatan", "kecamatan"), ("Kabupaten/Kota", "kabupaten_kota"), ("Kode Pos", "kode_pos"), ("Provinsi", "provinsi"))
    boxes = [t1, box]
    for column, (x, colon) in ((left, (40, 160)), (right, (640, 745))):
        for row, (label, name) in enumerate(column):
            printed = f"{values['rt']}/{values['rw']}" if name == "rt_rw" else values[name]
            vbox = _labelled(sheet, label, printed, x, 96 + 16 * row, colon, attach)
            boxes.append(vbox)
            for key in (("rt", "rw") if name == "rt_rw" else (name,)):
                evidence[f"header.{key}"] = {"page": 1, "bbox": normalise(vbox, PAGE), "printed": printed}
    regions.append({"class": "header", "page": 1, "bbox": normalise(_box([[30, 26, 1070, 152], *boxes]), PAGE)})
    ids = [f"M{k + 1}" for k in range(len(members))]
    slots_a = members + [None] * (SLOTS - len(members))
    table_a = _table(sheet, "A", 165, xs["A"], slots_a, opts, evidence, ids + [None] * (SLOTS - len(members)))
    regions.append({"class": "identity_table", "page": 1, "bbox": table_a["bbox"]})
    if opts.get("multi_page"):
        sheet.new_page()
        top_b = 40
    else:
        top_b = table_a["rows"][-1]["bbox"][3] * PAGE[1] + 18
    b_members = list(members)
    b_owners = list(ids)
    if opts.get("missing_b_row"):
        b_members.pop(2)
        b_owners.pop(2)
    slots_b = b_members + [None] * (SLOTS - len(b_members))
    table_b = _table(sheet, "B", top_b, xs["B"], slots_b, opts, evidence, b_owners + [None] * (SLOTS - len(b_members)))
    page_b = sheet.pages[-1].number
    regions.append({"class": "relationship_table", "page": page_b, "bbox": table_b["bbox"]})
    foot = table_b["rows"][-1]["bbox"][3] * PAGE[1] + 22
    label = "Dikeluarkan Pada Tanggal" if template == "kk-2016" else "Dikeluarkan Tanggal"
    fbox = _labelled(sheet, label, _printed("tanggal_terbit", values["tanggal_terbit"]), 40, foot, 190, attach)
    evidence["footer.tanggal_terbit"] = {"page": page_b, "bbox": normalise(fbox, PAGE),
                                         "printed": _printed("tanggal_terbit", values["tanggal_terbit"])}
    regions.append({"class": "footer", "page": page_b, "bbox": normalise([30, foot - 12, fbox[2] + 6, foot + 6], PAGE)})
    sig = [sheet.text("KEPALA DINAS KEPENDUDUKAN DAN", 800, foot, 7), sheet.text("PENCATATAN SIPIL", 800, foot + 11, 7)]
    sheet.c.bezier(820, PAGE[1] - (foot + 40), 850, PAGE[1] - (foot + 18), 880, PAGE[1] - (foot + 52), 930, PAGE[1] - (foot + 30))
    official = f"{rng.choice(FIRST)} {rng.choice(LAST)}"
    sig.append(sheet.text(official, 800, foot + 62, 7, bold=True))
    sig.append(sheet.text(f"NIP. {rng.randint(10**17, 10**18 - 1)}", 800, foot + 73, 7))
    regions.append({"class": "signature", "page": page_b, "bbox": normalise(_box([*sig, [815, foot + 14, 935, foot + 56]]), PAGE)})
    if template == "kk-2016":  # an invented module pattern, not an encoded QR
        qx, qy, cell = 600, foot - 8, 3
        for i in range(21):
            for j in range(21):
                if rng.random() < 0.5 or i in (0, 20) or j in (0, 20):
                    sheet.c.rect(qx + i * cell, PAGE[1] - (qy + (j + 1) * cell), cell, cell, fill=1, stroke=0)
        regions.append({"class": "qr_code", "page": page_b, "bbox": normalise([qx, qy, qx + 21 * cell, qy + 21 * cell], PAGE)})
    sheet.c.save()
    truth: dict[str, Any] = {
        "schema": GT_SCHEMA, "generator_version": GENERATOR_VERSION, "document_id": source_id, "source_document_id": source_id,
        "household_id": source_id.replace("kk-", "hh-"), "document_type": "kk", "template_version": template,
        "input_source": "digital_pdf", "document_quality": "clean", "scenarios": [scenario], "variant": "digital",
        "page_count": len(sheet.pages), "expected_member_count": len(members),
        "header": {k: values[k] for k in ("nomor_kk", "nama_kepala_keluarga", "alamat", "rt", "rw", "desa_kelurahan",
                                           "kecamatan", "kabupaten_kota", "kode_pos", "provinsi")},
        "footer": {"tanggal_terbit": values["tanggal_terbit"]}, "evidence": evidence, "regions": regions,
        "text_lines": [line for p in sheet.pages for line in p.lines], "tables": [table_a, table_b],
        "members": [{"member_id": ids[k], "rows": {"A": f"A{k + 1}",
                     "B": f"B{b_owners.index(ids[k]) + 1}" if ids[k] in b_owners else None},
                     "fields": members[k]} for k in range(len(members))],
    }
    truth["links"] = [[m["rows"]["A"], m["rows"]["B"]] for m in truth["members"] if m["rows"]["B"]]
    truth["split"] = split_of(truth["household_id"])
    return sheet.buffer.getvalue(), truth


# ---- image variants -----------------------------------------------------------------------------

def _render(pdf: bytes, page: int, dpi: int) -> np.ndarray:
    with fitz.open(stream=pdf, filetype="pdf") as doc:
        pix = doc[page].get_pixmap(dpi=dpi)
    img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
    return cv2.cvtColor(img, cv2.COLOR_RGB2BGR) if pix.n == 3 else cv2.cvtColor(img, cv2.COLOR_RGBA2BGR)


def _jpeg(img: np.ndarray, quality: int) -> np.ndarray:
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, quality])
    if not ok:
        raise ValueError("JPEG encoding failed")
    return cv2.imdecode(buf, cv2.IMREAD_COLOR)


def _variant_image(img: np.ndarray, name: str, rng: np.random.Generator) -> tuple[np.ndarray, np.ndarray]:
    """Degraded image and the 3x3 matrix from source pixels to output pixels."""
    h, w = img.shape[:2]
    eye = np.eye(3)
    if name in ("scan", "low_resolution"):
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.float32) + rng.normal(0, 6, (h, w))
        out = cv2.cvtColor(np.clip(gray, 0, 255).astype(np.uint8), cv2.COLOR_GRAY2BGR)
        return _jpeg(out, 80 if name == "scan" else 70), eye
    if name == "blur":
        return cv2.GaussianBlur(img, (0, 0), 1.8), eye
    if name == "compression":
        return _jpeg(img, 20), eye
    if name in ("rotated", "rotated_90"):
        angle = 4.0 if name == "rotated" else -90.0
        m = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
        cos, sin = abs(m[0, 0]), abs(m[0, 1])
        nw, nh = int(h * sin + w * cos), int(h * cos + w * sin)
        m[0, 2] += nw / 2 - w / 2
        m[1, 2] += nh / 2 - h / 2
        out = cv2.warpAffine(img, m, (nw, nh), borderValue=(255, 255, 255))
        return out, np.vstack([m, [0, 0, 1]])
    if name == "photo":
        margin = 0.06
        cw, ch = int(w * (1 + 2 * margin)), int(h * (1 + 2 * margin))
        jitter = lambda: rng.uniform(0, 0.035)
        dst = np.float32([[w * (margin + jitter()), h * (margin + jitter())], [w * (1 + margin - jitter()), h * (margin + jitter())],
                          [w * (1 + margin - jitter()), h * (1 + margin - jitter())], [w * (margin + jitter()), h * (1 + margin - jitter())]])
        src = np.float32([[0, 0], [w, 0], [w, h], [0, h]])
        m = cv2.getPerspectiveTransform(src, dst)
        out = cv2.warpPerspective(img, m, (cw, ch), borderValue=(96, 110, 120)).astype(np.float32)
        ramp = np.linspace(0.72, 1.0, cw, dtype=np.float32)[None, :, None]  # shadow from the left
        yy, xx = np.mgrid[0:ch, 0:cw]
        gx, gy = rng.uniform(0.55, 0.8) * cw, rng.uniform(0.2, 0.5) * ch
        glare = 70 * np.exp(-(((xx - gx) / (0.09 * cw)) ** 2 + ((yy - gy) / (0.07 * ch)) ** 2))[..., None]
        out = np.clip(out * ramp + glare, 0, 255).astype(np.uint8)
        return _jpeg(cv2.GaussianBlur(out, (0, 0), 1.0), 78), m
    raise ValueError(name)


def _map_truth(truth: dict, m: np.ndarray, src: tuple[int, int], dst: tuple[int, int]) -> dict:
    """Move every box of page 1 into the variant image (normalised to its size)."""
    t = copy.deepcopy(truth)

    def move(box):
        px = [box[0] * src[0], box[1] * src[1], box[2] * src[0], box[3] * src[1]]
        return normalise(project(px, m), dst)

    for coll in (t["regions"], t["text_lines"], list(t["evidence"].values())):
        for item in coll:
            item["bbox"] = move(item["bbox"])
    for table in t["tables"]:
        table["bbox"] = move(table["bbox"])
        for row in table["rows"]:
            row["bbox"] = move(row["bbox"])
            for cell in row["cells"]:
                cell["bbox"] = move(cell["bbox"])
    return t


def make_variant(pdf: bytes, truth: dict, name: str) -> tuple[bytes, str, dict]:
    """Bytes, file suffix and ground truth of one variant of a source document."""
    source, quality = VARIANTS[name]
    t = copy.deepcopy(truth)
    rng = np.random.default_rng(int(hashlib.sha256(f"{truth['document_id']}:{name}".encode()).hexdigest()[:8], 16))
    if name == "digital":
        return pdf, ".pdf", t
    dpi = {"low_resolution": 90, "compression": 150}.get(name, 200)
    if name == "scan":  # every page, rasterised into a PDF without a text layer
        out = fitz.open()
        for page in range(truth["page_count"]):
            img, _ = _variant_image(_render(pdf, page, dpi), name, rng)
            ok, jpg = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 85])
            sheet = out.new_page(width=PAGE[0], height=PAGE[1])
            sheet.insert_image(sheet.rect, stream=jpg.tobytes())
        raw = out.tobytes(garbage=3, deflate=True)
        out.close()
        suffix = ".pdf"
    else:
        if truth["page_count"] != 1:
            raise ValueError("image variants are single page")
        src_img = _render(pdf, 0, dpi)
        img, m = _variant_image(src_img, name, rng)
        t = _map_truth(t, m, (src_img.shape[1], src_img.shape[0]), (img.shape[1], img.shape[0]))
        suffix = ".jpg" if name in ("photo", "compression") else ".png"
        ok, buf = cv2.imencode(suffix, img, [cv2.IMWRITE_JPEG_QUALITY, 95] if suffix == ".jpg" else [])
        if not ok:
            raise ValueError(f"{suffix} encoding failed")
        raw = buf.tobytes()
    t.update(document_id=f"{truth['document_id']}-{name}", input_source=source, document_quality=quality, variant=name)
    return raw, suffix, t


# ---- build --------------------------------------------------------------------------------------

def sources() -> list[tuple[str, str, str, int]]:
    out = []
    for scenario in SCENARIOS:
        for template in TEMPLATES:
            for seed in range(SEEDS_PER_SCENARIO):
                out.append((f"kk-{scenario.replace('_', '-')}-{template[3:]}-{seed}", scenario, template, seed))
    return out


def variants_for(truth: dict, wanted: tuple[str, ...]) -> list[str]:
    multi = truth["page_count"] > 1
    return [v for v in wanted if not (multi and v not in ("digital", "scan"))]


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical(obj: dict) -> bytes:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()


def build(root: Path, wanted: tuple[str, ...] = tuple(VARIANTS), splits: tuple[str, ...] = ("train", "validation", "test"),
          relock: bool = False) -> dict:
    """Write fixtures under root (datasets/kk). Returns the manifest."""
    for sub in ("synthetic", "processed", "ground_truth", "annotations", "splits", "metadata"):
        (root / sub).mkdir(parents=True, exist_ok=True)
    docs = []
    for source_id, scenario, template, seed in sources():
        pdf, truth = render_source(source_id, scenario, template, seed)
        if truth["split"] not in splits:
            continue
        (root / "synthetic" / f"{source_id}.pdf").write_bytes(pdf)
        for name in variants_for(truth, wanted):
            raw, suffix, t = make_variant(pdf, truth, name)
            folder = "synthetic" if name == "digital" else "processed"
            path = root / folder / f"{t['document_id']}{suffix}"
            path.write_bytes(raw)
            gt_bytes = canonical(t)
            (root / "ground_truth" / f"{t['document_id']}.json").write_bytes(gt_bytes)
            docs.append({"document_id": t["document_id"], "source_document_id": t["source_document_id"],
                         "household_id": t["household_id"], "split": t["split"], "file": path.relative_to(root).as_posix(),
                         "ground_truth": f"ground_truth/{t['document_id']}.json", "sha256_file": sha256(raw),
                         "sha256_ground_truth": sha256(gt_bytes), "input_source": t["input_source"],
                         "document_quality": t["document_quality"], "template_version": template, "scenarios": t["scenarios"],
                         "members": t["expected_member_count"], "pages": t["page_count"], "variant": name})
    leaks = leakage(docs, root)
    if leaks:
        raise ValueError(f"split leakage: {leaks[:5]}")
    version = sha256(canonical({"generator": GENERATOR_VERSION, "docs": [(d["document_id"], d["sha256_ground_truth"]) for d in docs]}))[:16]
    manifest = {"dataset": "kk-synthetic", "generator_version": GENERATOR_VERSION, "dataset_version": version,
                "data_kind": "synthetic (fictional values)", "documents": docs, "variants": list(wanted)}
    for split in ("train", "validation", "test"):
        ids = sorted(d["document_id"] for d in docs if d["split"] == split)
        (root / "splits" / f"{split}.json").write_text(json.dumps(ids, indent=1) + "\n", encoding="utf-8")
    _check_lock(root, docs, relock)
    _coco(root, docs)
    (root / "metadata" / "dataset_manifest.json").write_text(json.dumps(manifest, indent=1) + "\n", encoding="utf-8")
    return manifest


def leakage(docs: list[dict], root: Path) -> list[str]:
    """Households, sources, card numbers or member NIK sets that occur in two splits."""
    seen: dict[tuple[str, str], str] = {}
    problems = []
    for d in docs:
        truth = json.loads((root / d["ground_truth"]).read_text(encoding="utf-8"))
        keys = [("household", d["household_id"]), ("source", d["source_document_id"]), ("nomor_kk", truth["header"]["nomor_kk"]),
                ("members", ",".join(sorted(m["fields"]["nik"] for m in truth["members"])))]
        keys += [("nik", m["fields"]["nik"]) for m in truth["members"]]
        for key in keys:
            if seen.setdefault(key, d["split"]) != d["split"]:
                problems.append(f"{key[0]} of {d['document_id']} in {seen[key]} and {d['split']}")
    return problems


def _check_lock(root: Path, docs: list[dict], relock: bool) -> None:
    lock = root / "metadata" / "test_lock.json"
    current = {d["document_id"]: d["sha256_ground_truth"] for d in docs if d["split"] == "test"}
    if relock or not lock.exists():
        lock.write_text(json.dumps({"generator_version": GENERATOR_VERSION, "test": current}, indent=1, sort_keys=True) + "\n",
                        encoding="utf-8")
        return
    frozen = json.loads(lock.read_text(encoding="utf-8"))["test"]
    changed = [k for k in current if k in frozen and frozen[k] != current[k]]
    if changed:
        raise ValueError(f"frozen test ground truth changed for {len(changed)} documents, e.g. {changed[0]}; "
                         "rebuild with relock=True only on purpose")


def _coco(root: Path, docs: list[dict]) -> None:
    """Region annotations of page 1 in COCO form (normalised boxes scaled to 1000 x 1000)."""
    from scripts.evaluation.layout import CLASSES
    images: list[dict] = []
    annotations: list[dict] = []
    for i, d in enumerate(docs):
        truth = json.loads((root / d["ground_truth"]).read_text(encoding="utf-8"))
        images.append({"id": i, "file_name": d["file"], "width": 1000, "height": 1000})
        for region in truth["regions"]:
            x1, y1, x2, y2 = (v * 1000 for v in region["bbox"])
            annotations.append({"id": len(annotations), "image_id": i, "category_id": CLASSES.index(region["class"]),
                                "bbox": [x1, y1, x2 - x1, y2 - y1], "page": region["page"], "area": (x2 - x1) * (y2 - y1), "iscrowd": 0})
    (root / "annotations" / "regions_coco.json").write_text(json.dumps(
        {"images": images, "annotations": annotations, "categories": [{"id": i, "name": c} for i, c in enumerate(CLASSES)]}),
        encoding="utf-8")
