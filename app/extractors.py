"""Document classifier and structured extractors for KTP, Kartu Keluarga (KK), Certificates, and narrative sections."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from app.ocr import OCRWord, reocr_field_crop

DATE_DMY_RE = re.compile(r"\b(\d{2})[-/](\d{2})[-/](\d{4})\b")
DATE_YMD_RE = re.compile(r"\b(\d{4})[-/](\d{2})[-/](\d{2})\b")
PURE_16_DIGITS_RE = re.compile(r"^\d{16}$")
AMBIGUOUS_CHAR_MAP = str.maketrans({"O": "0", "o": "0", "I": "1", "l": "1", "|": "1", "B": "8", "S": "5", "Z": "2"})


@dataclass
class ClassificationResult:
    doc_type: str  # 'ktp' | 'kk' | 'sertifikat' | 'dokumen_umum' | 'unrecognized'
    sensitivity: str  # 'sensitive_pii' | 'confidential' | 'general'
    confidence: float


@dataclass
class ExtractedFieldCandidate:
    field_name: str
    field_value: str | None
    status: str  # 'ditemukan' | 'tidak_ditemukan' | 'perlu_verifikasi'
    confidence: float
    page_num: int
    bbox: list[float] | None = None
    evidence_snippet: str | None = None
    is_sensitive: bool = False


@dataclass
class KKMemberCandidate:
    row_index: int
    nama_lengkap: str | None
    nik: str | None
    jenis_kelamin: str | None
    tempat_lahir: str | None
    tanggal_lahir: str | None
    agama: str | None
    pendidikan: str | None
    jenis_pekerjaan: str | None
    status_hubungan: str | None
    row_valid: bool
    status: str
    confidence: float
    page_num: int
    bbox: list[float] | None = None
    validation_notes: str | None = None


@dataclass
class NarrativeSection:
    page_num: int
    section_title: str
    content: str
    bbox: list[float] | None = None


def classify_document(full_text: str) -> ClassificationResult:
    up = " ".join(full_text.upper().split())
    is_conf = "RAHASIA" in up or "CONFIDENTIAL" in up

    if "KARTU KELUARGA" in up or ("SUSUNAN KELUARGA" in up and "KEPALA KELUARGA" in up):
        return ClassificationResult(doc_type="kk", sensitivity="sensitive_pii", confidence=0.97)

    ktp_signals = sum(
        1
        for kw in ("PROVINSI", "NIK", "TEMPAT/TGL", "JENIS KELAMIN", "BERLAKU HINGGA", "SEUMUR HIDUP", "KEWARGANEGARAAN")
        if kw in up
    )
    if ktp_signals >= 2 and "NIK" in up:
        return ClassificationResult(doc_type="ktp", sensitivity="sensitive_pii", confidence=0.95)

    if "SERTIFIKAT" in up and any(k in up for k in ("NOMOR", "PENERBIT", "DITERBITKAN", "TANGGAL")):
        return ClassificationResult(
            doc_type="sertifikat",
            sensitivity="confidential" if is_conf else "general",
            confidence=0.94,
        )

    if is_conf or any(
        k in up
        for k in ("KEBIJAKAN", "PROSEDUR", "STANDAR OPERASIONAL", "LAPORAN ARSITEKTUR", "KLASIFIKASI:")
    ):
        return ClassificationResult(
            doc_type="dokumen_umum",
            sensitivity="confidential" if is_conf else "general",
            confidence=0.89,
        )

    return ClassificationResult(doc_type="unrecognized", sensitivity="general", confidence=0.30)


def _union_bbox(words: list[OCRWord]) -> list[float] | None:
    if not words:
        return None
    return [
        round(min(w.bbox[0] for w in words), 1),
        round(min(w.bbox[1] for w in words), 1),
        round(max(w.bbox[2] for w in words), 1),
        round(max(w.bbox[3] for w in words), 1),
    ]


def _group_words_into_lines(words: list[OCRWord], y_tol: float = 12.0) -> list[list[OCRWord]]:
    if not words:
        return []
    sorted_w = sorted(words, key=lambda w: ((w.bbox[1] + w.bbox[3]) / 2.0, w.bbox[0]))
    lines: list[list[OCRWord]] = []
    for w in sorted_w:
        cy = (w.bbox[1] + w.bbox[3]) / 2.0
        placed = False
        for line in lines:
            lcy = sum((lw.bbox[1] + lw.bbox[3]) / 2.0 for lw in line) / len(line)
            if abs(cy - lcy) <= y_tol:
                line.append(w)
                placed = True
                break
        if not placed:
            lines.append([w])
    for line in lines:
        line.sort(key=lambda w: w.bbox[0])
    lines.sort(key=lambda line: sum((lw.bbox[1] + lw.bbox[3]) / 2.0 for lw in line) / len(line))
    return lines


def _normalize_date_iso(raw: str) -> str | None:
    m_ymd = DATE_YMD_RE.search(raw)
    if m_ymd:
        return f"{m_ymd.group(1)}-{m_ymd.group(2)}-{m_ymd.group(3)}"
    m_dmy = DATE_DMY_RE.search(raw)
    if m_dmy:
        return f"{m_dmy.group(3)}-{m_dmy.group(2)}-{m_dmy.group(1)}"
    return None


def is_valid_indonesian_nik_format(nik: str) -> bool:
    if not isinstance(nik, str) or not PURE_16_DIGITS_RE.match(nik):
        return False
    prov = int(nik[0:2])
    dd = int(nik[6:8])
    mm = int(nik[8:10])
    day = dd - 40 if dd > 40 else dd
    if not (0 <= prov <= 99):
        return False
    if not (1 <= day <= 31 and 1 <= mm <= 12):
        return False
    return True


def _clean_after_colon(tokens: list[OCRWord], label_end_idx: int) -> tuple[str, list[OCRWord], float]:
    val_words = [w for w in tokens[label_end_idx:] if w.text != ":"]
    if not val_words:
        return "", [], 0.0
    txt = " ".join(w.text.lstrip(":").strip() for w in val_words).strip(" :")
    conf = sum(w.confidence for w in val_words) / len(val_words)
    return txt, val_words, round(conf, 4)


def extract_ktp_fields(
    words: list[OCRWord],
    page_num: int = 1,
    page_image: np.ndarray | None = None,
    review_threshold: float = 0.82,
    enable_crop_reocr: bool = True,
) -> list[ExtractedFieldCandidate]:
    """Extract Indonesian e-KTP fields using label + spatial line layout, keeping NIK strictly as string."""
    lines = _group_words_into_lines(words, y_tol=13.0)
    found: dict[str, ExtractedFieldCandidate] = {}

    for line in lines:
        joined_upper = " ".join(w.text.upper() for w in line)

        # 1. NIK
        if "NIK" in joined_upper and "nik" not in found:
            nik_idx = next((i for i, w in enumerate(line) if "NIK" in w.text.upper()), 0)
            raw_val, val_words, conf = _clean_after_colon(line, nik_idx + 1)
            compact = raw_val.replace(" ", "")
            bbox = _union_bbox(val_words) or _union_bbox(line)
            valid_nik = is_valid_indonesian_nik_format(compact)
            needs_reocr = not valid_nik or conf < review_threshold

            if needs_reocr and enable_crop_reocr and page_image is not None and bbox is not None:
                crop_txt, crop_conf = reocr_field_crop(page_image, bbox)
                crop_compact = crop_txt.replace(" ", "")
                if is_valid_indonesian_nik_format(crop_compact) and (not valid_nik or crop_conf > conf):
                    compact = crop_compact
                    conf = crop_conf

            if PURE_16_DIGITS_RE.match(compact) and is_valid_indonesian_nik_format(compact) and conf >= review_threshold:
                status = "ditemukan"
            elif compact:
                status = "perlu_verifikasi"
            else:
                status = "tidak_ditemukan"

            found["nik"] = ExtractedFieldCandidate(
                field_name="nik",
                field_value=str(compact) if compact else None,
                status=status,
                confidence=conf,
                page_num=page_num,
                bbox=bbox,
                evidence_snippet=" ".join(w.text for w in line),
                is_sensitive=True,
            )
            continue

        # 2. Nama
        if re.search(r"\bNAMA\b", joined_upper) and "KEPALA" not in joined_upper and "nama" not in found:
            idx = next((i for i, w in enumerate(line) if "NAMA" in w.text.upper()), 0)
            val, vw, conf = _clean_after_colon(line, idx + 1)
            found["nama"] = ExtractedFieldCandidate(
                field_name="nama",
                field_value=val or None,
                status="ditemukan" if val and conf >= review_threshold else ("perlu_verifikasi" if val else "tidak_ditemukan"),
                confidence=conf,
                page_num=page_num,
                bbox=_union_bbox(vw),
                evidence_snippet=" ".join(w.text for w in line),
                is_sensitive=True,
            )
            continue

        # 3. Tempat/Tgl Lahir
        if ("LAHIR" in joined_upper or "TEMPAT" in joined_upper) and "tanggal_lahir" not in found:
            idx = next(
                (i for i, w in enumerate(line) if "LAHIR" in w.text.upper() or "TGL" in w.text.upper()),
                0,
            )
            val, vw, conf = _clean_after_colon(line, idx + 1)
            iso_date = _normalize_date_iso(val)
            tempat = val.split(",")[0].strip(" :") if "," in val else None
            if tempat:
                found["tempat_lahir"] = ExtractedFieldCandidate(
                    field_name="tempat_lahir",
                    field_value=tempat,
                    status="ditemukan" if conf >= review_threshold else "perlu_verifikasi",
                    confidence=conf,
                    page_num=page_num,
                    bbox=_union_bbox(vw),
                    evidence_snippet=" ".join(w.text for w in line),
                    is_sensitive=True,
                )
            found["tanggal_lahir"] = ExtractedFieldCandidate(
                field_name="tanggal_lahir",
                field_value=iso_date or (val or None),
                status="ditemukan" if iso_date and conf >= review_threshold else ("perlu_verifikasi" if val else "tidak_ditemukan"),
                confidence=conf,
                page_num=page_num,
                bbox=_union_bbox(vw),
                evidence_snippet=" ".join(w.text for w in line),
                is_sensitive=True,
            )
            continue

        # 4. Jenis Kelamin
        if "KELAMIN" in joined_upper and "jenis_kelamin" not in found:
            idx = next((i for i, w in enumerate(line) if "KELAMIN" in w.text.upper()), 0)
            val, vw, conf = _clean_after_colon(line, idx + 1)
            clean_jk = "PEREMPUAN" if "PEREMPUAN" in val.upper() else ("LAKI-LAKI" if "LAKI" in val.upper() else val)
            found["jenis_kelamin"] = ExtractedFieldCandidate(
                field_name="jenis_kelamin",
                field_value=clean_jk or None,
                status="ditemukan" if clean_jk in ("LAKI-LAKI", "PEREMPUAN") and conf >= review_threshold else "perlu_verifikasi",
                confidence=conf,
                page_num=page_num,
                bbox=_union_bbox(vw),
                evidence_snippet=" ".join(w.text for w in line),
                is_sensitive=True,
            )
            continue

        # 5. Alamat
        if "ALAMAT" in joined_upper and "alamat" not in found:
            idx = next((i for i, w in enumerate(line) if "ALAMAT" in w.text.upper()), 0)
            val, vw, conf = _clean_after_colon(line, idx + 1)
            found["alamat"] = ExtractedFieldCandidate(
                field_name="alamat",
                field_value=val or None,
                status="ditemukan" if val and conf >= review_threshold else ("perlu_verifikasi" if val else "tidak_ditemukan"),
                confidence=conf,
                page_num=page_num,
                bbox=_union_bbox(vw),
                evidence_snippet=" ".join(w.text for w in line),
                is_sensitive=True,
            )
            continue

        # 6. Agama / Pekerjaan / Kewarganegaraan
        for label_kw, fname in (("AGAMA", "agama"), ("PEKERJAAN", "pekerjaan"), ("KEWARGANEGARAAN", "kewarganegaraan")):
            if label_kw in joined_upper and fname not in found:
                idx = next((i for i, w in enumerate(line) if label_kw in w.text.upper()), 0)
                val, vw, conf = _clean_after_colon(line, idx + 1)
                found[fname] = ExtractedFieldCandidate(
                    field_name=fname,
                    field_value=val or None,
                    status="ditemukan" if val and conf >= review_threshold else ("perlu_verifikasi" if val else "tidak_ditemukan"),
                    confidence=conf,
                    page_num=page_num,
                    bbox=_union_bbox(vw),
                    evidence_snippet=" ".join(w.text for w in line),
                    is_sensitive=True,
                )

    for required in ("nik", "nama", "tanggal_lahir", "alamat"):
        if required not in found:
            found[required] = ExtractedFieldCandidate(
                field_name=required,
                field_value=None,
                status="tidak_ditemukan",
                confidence=0.0,
                page_num=page_num,
                bbox=None,
                is_sensitive=True,
            )

    return list(found.values())


def _nik_matches_birthdate(nik: str | None, iso_date: str | None) -> bool:
    if not nik or not iso_date or not PURE_16_DIGITS_RE.match(nik):
        return False
    parts = iso_date.split("-")
    if len(parts) != 3:
        return False
    yy = int(parts[0]) % 100
    mm = int(parts[1])
    dd = int(parts[2])
    nik_dd = int(nik[6:8])
    if nik_dd > 40:
        nik_dd -= 40
    nik_mm = int(nik[8:10])
    nik_yy = int(nik[10:12])
    return nik_dd == dd and nik_mm == mm and nik_yy == yy


def extract_kk_members(
    words: list[OCRWord],
    page_num: int = 1,
    mode: str = "structure_grid",
    review_threshold: float = 0.82,
) -> list[KKMemberCandidate]:
    """Extract KK family member rows.

    Modes:
    - 'structure_grid': Table-structure-aware column X-intervals + 16-digit NIK row-band fusion
      that keeps multi-line wrapped names bound to the exact same family member row.
    - 'position_naive': Baseline naive Y-line clustering comparator (for A.5 Ref 3 evaluation).
    """
    if not words:
        return []

    # Locate table header Y so header metadata ("No. 317101...") is excluded from member rows
    header_words = [w for w in words if w.text.upper() in {"NAMA", "LENGKAP", "NIK", "TANGGAL", "AGAMA"}]
    header_bottom_y = 0.0
    nik_col_x = 240.0
    nama_col_x = 58.0
    jk_col_x = 360.0
    tempat_col_x = 440.0
    tgl_col_x = 530.0
    agama_col_x = 610.0
    pekerjaan_col_x = 680.0

    for w in words:
        up = w.text.upper()
        if up == "NIK" and w.bbox[1] < 250:
            nik_col_x = w.bbox[0] - 8.0
            header_bottom_y = max(header_bottom_y, w.bbox[3])
        elif up == "JENIS" and w.bbox[0] < 430 and w.bbox[1] < 250:
            jk_col_x = w.bbox[0] - 6.0
        elif up == "TEMPAT" and w.bbox[1] < 250:
            tempat_col_x = w.bbox[0] - 6.0
        elif up == "TANGGAL" and w.bbox[1] < 250:
            tgl_col_x = w.bbox[0] - 6.0
        elif up == "AGAMA" and w.bbox[1] < 250:
            agama_col_x = w.bbox[0] - 6.0

    table_words = [w for w in words if w.bbox[1] > header_bottom_y + 1.0]

    if mode == "position_naive":
        # Naive fixed Y-tolerance grouping: wrapped line 2 gets detached or attached to neighbor row
        lines = _group_words_into_lines(table_words, y_tol=7.0)
        members: list[KKMemberCandidate] = []
        row_counter = 0
        for line in lines:
            nik_tok = next((w for w in line if PURE_16_DIGITS_RE.match(w.text) and w.bbox[0] >= nik_col_x - 25), None)
            if nik_tok is None:
                continue
            row_counter += 1
            nama_toks = [w.text for w in line if nama_col_x <= w.bbox[0] < nik_col_x and not w.text.isdigit()]
            tgl_raw = " ".join(w.text for w in line if tgl_col_x <= w.bbox[0] < agama_col_x)
            tgl_iso = _normalize_date_iso(tgl_raw)
            nama_str = " ".join(nama_toks).strip() or None
            valid = bool(nama_str and _nik_matches_birthdate(nik_tok.text, tgl_iso))
            members.append(
                KKMemberCandidate(
                    row_index=row_counter,
                    nama_lengkap=nama_str,
                    nik=str(nik_tok.text),
                    jenis_kelamin=None,
                    tempat_lahir=None,
                    tanggal_lahir=tgl_iso,
                    agama=None,
                    pendidikan=None,
                    jenis_pekerjaan=None,
                    status_hubungan=None,
                    row_valid=valid,
                    status="ditemukan" if valid else "perlu_verifikasi",
                    confidence=nik_tok.confidence,
                    page_num=page_num,
                    bbox=_union_bbox(line),
                )
            )
        return members

    # Structure-preserving grid parser: anchor each row on its NIK cell, extending row band down to next row's top
    nik_anchors = sorted(
        [
            w
            for w in table_words
            if PURE_16_DIGITS_RE.match(w.text.translate(AMBIGUOUS_CHAR_MAP)) and w.bbox[0] >= nik_col_x - 30
        ],
        key=lambda w: w.bbox[1],
    )
    if not nik_anchors:
        return []

    members = []
    for idx, anchor in enumerate(nik_anchors):
        band_top = anchor.bbox[1] - 4.0
        if idx + 1 < len(nik_anchors):
            band_bottom = nik_anchors[idx + 1].bbox[1] - 4.0
        else:
            band_bottom = anchor.bbox[3] + 18.0

        row_words = [
            w
            for w in table_words
            if band_top <= ((w.bbox[1] + w.bbox[3]) / 2.0) < band_bottom
        ]
        row_words.sort(key=lambda w: (round(w.bbox[1] / 8.0), w.bbox[0]))

        no_toks = [w.text for w in row_words if w.bbox[0] < nama_col_x and w.text.isdigit()]
        row_idx = int(no_toks[0]) if no_toks else (idx + 1)

        nama_words = [w for w in row_words if nama_col_x <= w.bbox[0] < nik_col_x]
        nama_words.sort(key=lambda w: (round(w.bbox[1] / 8.0), w.bbox[0]))
        nama_str = " ".join(w.text for w in nama_words).strip() or None

        jk_str = " ".join(w.text for w in row_words if jk_col_x <= w.bbox[0] < tempat_col_x).strip() or None
        tempat_str = " ".join(w.text for w in row_words if tempat_col_x <= w.bbox[0] < tgl_col_x).strip() or None
        tgl_raw = " ".join(w.text for w in row_words if tgl_col_x <= w.bbox[0] < agama_col_x).strip()
        tgl_iso = _normalize_date_iso(tgl_raw)
        agama_str = " ".join(w.text for w in row_words if agama_col_x <= w.bbox[0] < pekerjaan_col_x).strip() or None
        pek_str = " ".join(w.text for w in row_words if w.bbox[0] >= pekerjaan_col_x).strip() or None

        nik_str = str(anchor.text)
        conf = round(sum(w.confidence for w in row_words) / max(len(row_words), 1), 4)
        same_row_valid = bool(
            nama_str
            and PURE_16_DIGITS_RE.match(nik_str)
            and is_valid_indonesian_nik_format(nik_str)
            and tgl_iso is not None
            and _nik_matches_birthdate(nik_str, tgl_iso)
        )
        notes = None if same_row_valid else "Perlu verifikasi kesesuaian baris Nama, NIK, dan Tanggal Lahir"
        status = "ditemukan" if (same_row_valid and conf >= review_threshold) else "perlu_verifikasi"

        members.append(
            KKMemberCandidate(
                row_index=row_idx,
                nama_lengkap=nama_str,
                nik=nik_str,
                jenis_kelamin=jk_str,
                tempat_lahir=tempat_str,
                tanggal_lahir=tgl_iso or (tgl_raw or None),
                agama=agama_str,
                pendidikan=None,
                jenis_pekerjaan=pek_str,
                status_hubungan=None,
                row_valid=same_row_valid,
                status=status,
                confidence=conf,
                page_num=page_num,
                bbox=_union_bbox(row_words),
                validation_notes=notes,
            )
        )
    return members


def extract_narrative_sections(words: list[OCRWord], full_text: str, page_num: int = 1) -> list[NarrativeSection]:
    """Split approved narrative content into section-aligned passages (3-5 chunks per document typical)."""
    lines = [ln.strip() for ln in full_text.splitlines() if ln.strip()]
    if not lines:
        lines = [" ".join(w.text for w in ln) for ln in _group_words_into_lines(words)]

    sections: list[NarrativeSection] = []
    cur_title = f"Halaman {page_num}"
    cur_buf: list[str] = []
    heading_re = re.compile(r"^(\d+\.\s+.+|Kotak\s+[A-Z]:.+|Tabel\s+.+)$")

    for ln in lines:
        # Skip raw metadata label lines already stored in structured fields if short, or keep narrative headings
        if heading_re.match(ln):
            if cur_buf:
                sections.append(
                    NarrativeSection(
                        page_num=page_num,
                        section_title=cur_title,
                        content=" ".join(cur_buf).strip(),
                        bbox=_union_bbox(words),
                    )
                )
                cur_buf = []
            cur_title = ln
        else:
            cur_buf.append(ln)

    if cur_buf:
        sections.append(
            NarrativeSection(
                page_num=page_num,
                section_title=cur_title,
                content=" ".join(cur_buf).strip(),
                bbox=_union_bbox(words),
            )
        )
    return [s for s in sections if len(s.content) >= 20]


def extract_certificate_fields(
    words: list[OCRWord],
    full_text: str,
    page_num: int = 1,
    review_threshold: float = 0.80,
    page_image: np.ndarray | None = None,
    enable_crop_reocr: bool = True,
) -> tuple[list[ExtractedFieldCandidate], list[NarrativeSection]]:
    """Extract certificate metadata when label+value exist, plus approved narrative sections for search."""
    lines = _group_words_into_lines(words, y_tol=10.0)
    spec_map = [
        ("jenis_sertifikat", ("JENIS SERTIFIKAT",)),
        ("nomor_sertifikat", ("NOMOR SERTIFIKAT", "NOMOR :", "NO. SERTIFIKAT")),
        ("penerbit", ("PENERBIT", "DITERBITKAN OLEH")),
        ("tanggal_terbit", ("TANGGAL TERBIT", "TANGGAL DITERBITKAN")),
    ]
    found: dict[str, ExtractedFieldCandidate] = {}

    for line in lines:
        up_line = " ".join(w.text.upper() for w in line)
        for fname, patterns in spec_map:
            if fname in found:
                continue
            if any(pat in up_line for pat in patterns):
                colon_pos = next((i for i, w in enumerate(line) if ":" in w.text), None)
                if colon_pos is not None:
                    after_first = line[colon_pos].text.split(":", 1)[1].strip()
                    val_words = ([line[colon_pos]] if after_first else []) + line[colon_pos + 1 :]
                    raw_val = (after_first + " " + " ".join(w.text for w in line[colon_pos + 1 :])).strip()
                else:
                    val_words = line[2:]
                    raw_val = " ".join(w.text for w in val_words).strip()

                if fname == "tanggal_terbit" and raw_val:
                    raw_val = _normalize_date_iso(raw_val) or raw_val
                conf = round(sum(w.confidence for w in (val_words or line)) / max(len(val_words or line), 1), 4)
                bbox = _union_bbox(val_words) or _union_bbox(line)
                if (
                    fname == "nomor_sertifikat" and val_words and bbox is not None
                    and conf < review_threshold and enable_crop_reocr and page_image is not None
                ):
                    candidate, crop_conf = reocr_field_crop(page_image, bbox)
                    if crop_conf > conf and re.fullmatch(r"(?=.*[0-9])[A-Za-z0-9./_-]+", candidate):
                        raw_val = candidate
                        conf = crop_conf
                status = (
                    "ditemukan"
                    if (raw_val and conf >= review_threshold)
                    else ("perlu_verifikasi" if raw_val else "tidak_ditemukan")
                )
                found[fname] = ExtractedFieldCandidate(
                    field_name=fname,
                    field_value=raw_val or None,
                    status=status,
                    confidence=conf,
                    page_num=page_num,
                    bbox=bbox,
                    evidence_snippet=" ".join(w.text for w in line),
                    is_sensitive=False,
                )

    for fname, _ in spec_map:
        if fname not in found:
            found[fname] = ExtractedFieldCandidate(
                field_name=fname,
                field_value=None,
                status="tidak_ditemukan",
                confidence=0.0,
                page_num=page_num,
                bbox=None,
                is_sensitive=False,
            )

    narrative = extract_narrative_sections(words, full_text, page_num=page_num)
    return list(found.values()), narrative
