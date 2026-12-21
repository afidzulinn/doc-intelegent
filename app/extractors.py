"""Document classifier and structured extractors for KTP, Kartu Keluarga (KK), Certificates, and narrative sections."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from app.doc_catalog import BILL_MARKERS, HEALTH_MARKERS, TOTAL_MARKERS
from app.ktp_row import GENDER_ROW, normalized_gender
from app.ocr import OCRWord, reocr_field_crop

DATE_DMY_RE = re.compile(r"\b(\d{2})[-/](\d{2})[-/](\d{4})\b")
DATE_YMD_RE = re.compile(r"\b(\d{4})[-/](\d{2})[-/](\d{2})\b")
from app.certificate_schemas import MIN_LABELLED_FIELDS, classify_as_certificate, detect_certificate_schema, labelled_field_count

PURE_16_DIGITS_RE = re.compile(r"^\d{16}$")
EXTRACTOR_SCHEMA_VERSION = "extractor-2026.11-v2"
MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "mei": 5, "may": 5, "jun": 6, "jul": 7,
    "agu": 8, "aug": 8, "sep": 9, "okt": 10, "oct": 10, "nov": 11, "des": 12, "dec": 12,
}
_MONTH_WORD = (
    r"(?:jan(?:uar[iy])?|feb(?:ruar[iy])?|mar(?:et|ch)?|apr(?:il)?|mei|may|jun[ie]?|jul[iy]?|"
    r"agu(?:stus)?|aug(?:ust)?|sep(?:tember)?|okt(?:ober)?|oct(?:ober)?|nov(?:ember)?|des(?:ember)?|dec(?:ember)?)"
)
# "2 Oktober 2026" (day first) or "October 2, 2026" (month first)
MONTH_NAME_DATE_RE = re.compile(
    rf"\b(?:(?P<d1>\d{{1,2}})\s+(?P<m1>{_MONTH_WORD})\s+(?P<y1>\d{{4}})"
    rf"|(?P<m2>{_MONTH_WORD})\s+(?P<d2>\d{{1,2}})\s*,?\s*(?P<y2>\d{{4}}))\b",
    re.IGNORECASE,
)
AMBIGUOUS_CHAR_MAP = str.maketrans({"O": "0", "o": "0", "I": "1", "l": "1", "|": "1", "B": "8", "S": "5", "Z": "2"})


@dataclass
class ClassificationResult:
    doc_type: str  # 'ktp' | 'kk' | 'npwp' | 'sertifikat' | 'dokumen_umum' | 'unrecognized'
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
    schema_version: str | None = None
    ocr_engine: str | None = None
    region_reads: int = 0
    identifier_inferred: bool = False
    identifier_conflict: bool = False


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
    schema_version: str | None = None
    ocr_engine: str | None = None
    identifier_inferred: bool = False
    golongan_darah: str | None = None
    status_perkawinan: str | None = None
    tanggal_perkawinan: str | None = None
    kewarganegaraan: str | None = None
    no_paspor: str | None = None
    no_kitap: str | None = None
    nama_ayah: str | None = None
    nama_ibu: str | None = None
    # Table rows the member's columns came from: {"table": "A"|"B", "page", "box", "cells": {column: box}}.
    # Evaluation matches members by this geometry, never by the values being scored.
    source_rows: list[dict] = field(default_factory=list)


PUBLIC_MARKERS = (
    "STANDAR PELAYANAN",
    "PELAYANAN PUBLIK",
    "INFORMASI PUBLIK",
    "DINAS KEPENDUDUKAN",
    "KLASIFIKASI: PUBLIK",
    "KLASIFIKASI: UMUM",
    "UNTUK PUBLIK",
)
NPWP_FORMATTED_RE = re.compile(r"\b\d{2}\.\d{3}\.\d{3}\.\d-\d{3}\.\d{3}\b")
NPWP_LOOSE_15_RE = re.compile(r"(?<!\d)\d{2}[\s.]\d{3}[\s.]\d{3}[\s.]\d[\s.-]\d{3}[\s.]\d{3}(?!\d)")
NPWP_RE = re.compile(r"\b\d{2}\.\d{3}\.\d{3}\.\d-\d{3}\.\d{3}\b|\bNPWP\b\W{0,4}\d{15,16}\b")
ACCOUNT_RE = re.compile(r"\b(?:NO\.?|NOMOR)\s*REK(?:ENING)?\b\.?\W{0,4}\d[\d -]{7,}")
_KTP_EXCLUSIVE_MARKERS = ("TEMPAT/TGL", "JENIS KELAMIN", "BERLAKU HINGGA", "SEUMUR HIDUP", "KEWARGANEGARAAN", "GOL. DARAH")


def _has_npwp_number(text_upper: str) -> bool:
    """True when text contains a 15-digit formatted/compact NPWP or a 16-digit NPWP number."""
    if NPWP_FORMATTED_RE.search(text_upper) or NPWP_LOOSE_15_RE.search(text_upper):
        return True
    return bool(re.search(r"(?<!\d)\d{15,16}(?!\d)", text_upper))


def contains_personal_identifiers(full_text: str) -> bool:
    """True when the text carries a valid-format NIK, an NPWP, or a labelled bank account number."""
    up = full_text.upper()
    if NPWP_RE.search(up) or ACCOUNT_RE.search(up):
        return True
    return any(is_valid_indonesian_nik_format(m) for m in re.findall(r"(?<!\d)\d{16}(?!\d)", up))


def classify_document(full_text: str) -> ClassificationResult:
    """Classify, then apply default-deny: only explicitly public text stays 'general'.

    A narrative or unknown document without a public marker is 'confidential' even when it
    carries no RAHASIA stamp, and any personal identifier raises it to 'sensitive_pii'.
    """
    result = _classify_by_rules(full_text)
    up = " ".join(full_text.upper().split())
    sensitivity = result.sensitivity
    if result.doc_type in ("dokumen_umum", "unrecognized") and sensitivity == "general":
        if not any(marker in up for marker in PUBLIC_MARKERS):
            sensitivity = "confidential"
    if sensitivity != "sensitive_pii" and contains_personal_identifiers(full_text):
        sensitivity = "sensitive_pii"
    if sensitivity == result.sensitivity:
        return result
    return ClassificationResult(doc_type=result.doc_type, sensitivity=sensitivity, confidence=result.confidence)


def _classify_by_rules(full_text: str) -> ClassificationResult:
    up = " ".join(full_text.upper().split())
    is_conf = "RAHASIA" in up or "CONFIDENTIAL" in up

    if any(k in up for k in ("STANDAR PELAYANAN", "DAFTAR ISI", "KATA PENGANTAR")):
        return ClassificationResult(
            doc_type="dokumen_umum",
            sensitivity="confidential" if is_conf else "general",
            confidence=0.93,
        )

    if (
        "KARTU KELUARGA" in up
        and any(k in up for k in ("KEPALA KELUARGA", "SUSUNAN KELUARGA", "F-1.09", "STATUS HUBUNGAN", "NO."))
    ) or ("SUSUNAN KELUARGA" in up and "KEPALA KELUARGA" in up):
        return ClassificationResult(doc_type="kk", sensitivity="sensitive_pii", confidence=0.97)

    # A photocopied KK often loses its title to the scanner. Several distinct 16-digit numbers next to
    # the family-table column names still mark it as a KK rather than a KTP, which carries one NIK.
    kk_columns = sum(1 for k in ("KEPALA KELUARGA", "STATUS HUBUNGAN", "NAMA LENGKAP", "PENDIDIKAN", "NAMA ORANG TUA") if k in up)
    if kk_columns >= 2 and len(set(re.findall(r"(?<!\d)\d{16}(?!\d)", up))) >= 2:
        return ClassificationResult(doc_type="kk", sensitivity="sensitive_pii", confidence=0.85)

    # A land title or insurance policy also prints "Provinsi" and sometimes "NIK", so a clearly
    # recognised certificate type is decided before the KTP/NPWP signals are counted.
    schema = classify_as_certificate(full_text)
    if schema is not None:
        return ClassificationResult(
            doc_type="sertifikat",
            sensitivity="confidential" if is_conf else schema.default_sensitivity,
            confidence=0.9,
        )

    is_generic_cert = (
        "SERTIFIKAT" in up and any(k in up for k in ("NOMOR", "PENERBIT", "DITERBITKAN", "TANGGAL"))
    ) or (
        "CERTIFICATE" in up and any(k in up for k in ("ISSUED", "DATE", "AWARDED", "CERTIFY", "COMPLETION", "ACHIEVEMENT", "NUMBER"))
    )
    has_ktp_exclusive = any(kw in up for kw in _KTP_EXCLUSIVE_MARKERS)
    has_npwp_marker = any(k in up for k in ("NOMOR POKOK WAJIB PAJAK", "DIREKTORAT JENDERAL PAJAK", "NPWP"))
    if has_npwp_marker and _has_npwp_number(up) and not has_ktp_exclusive and not is_generic_cert:
        return ClassificationResult(doc_type="npwp", sensitivity="sensitive_pii", confidence=0.95)

    ktp_signals = sum(
        1
        for kw in ("PROVINSI", "NIK", "TEMPAT/TGL", "JENIS KELAMIN", "BERLAKU HINGGA", "SEUMUR HIDUP", "KEWARGANEGARAAN")
        if kw in up
    )
    if ktp_signals >= 2 and "NIK" in up:
        return ClassificationResult(doc_type="ktp", sensitivity="sensitive_pii", confidence=0.95)

    # A service standard about birth certificates was decided above as a general document.
    if "AKTA KELAHIRAN" in up and ("TELAH LAHIR" in up or re.search(r"\d{4}-LT-\d{8}", up)):
        return ClassificationResult(doc_type="akta_lahir", sensitivity="sensitive_pii", confidence=0.93)

    # Health data is specific personal data. A bill needs a provider word, a bill word and a total.
    if re.search(HEALTH_MARKERS, up) and re.search(BILL_MARKERS, up) and re.search(TOTAL_MARKERS, up):
        return ClassificationResult(doc_type="invoice_kesehatan", sensitivity="sensitive_pii", confidence=0.85)

    if is_generic_cert:
        return ClassificationResult(
            doc_type="sertifikat",
            sensitivity="confidential" if is_conf else "general",
            confidence=0.94,
        )

    if is_conf or any(
        k in up
        for k in (
            "KEBIJAKAN",
            "PROSEDUR",
            "STANDAR OPERASIONAL",
            "STANDAR PELAYANAN",
            "PELAYANAN PUBLIK",
            "DINAS KEPENDUDUKAN",
            "PERJANJIAN",
            "LAPORAN ARSITEKTUR",
            "KLASIFIKASI:",
        )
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
    m_name = MONTH_NAME_DATE_RE.search(raw)
    if m_name:
        day, month_name, year = (
            (m_name.group("d1"), m_name.group("m1"), m_name.group("y1"))
            if m_name.group("m1")
            else (m_name.group("d2"), m_name.group("m2"), m_name.group("y2"))
        )
        month = MONTHS[month_name.lower()[:3]]
        if 1 <= int(day) <= 31:
            return f"{year}-{month:02d}-{int(day):02d}"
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


def name_needs_review(name: str) -> bool:
    """Flag names OCR most likely damaged: merged words, stray punctuation, or digits.

    OCR that drops the space between words still returns high confidence, so confidence alone
    lets 'WINDAASTUTI' through. A single-word name of 10+ letters, any word above 14 letters,
    or a character outside letters, space, apostrophe, period and comma goes to human review.
    """
    cleaned = name.strip()
    if not cleaned:
        return False
    if re.search(r"[^A-Za-z\s'.,]", cleaned):
        return True
    tokens = cleaned.split()
    if any(len(t) > 14 for t in tokens):
        return True
    return len(tokens) == 1 and len(tokens[0]) >= 10


def _clean_after_colon(tokens: list[OCRWord], label_end_idx: int) -> tuple[str, list[OCRWord], float]:
    val_words = [w for w in tokens[label_end_idx:] if w.text != ":"]
    if not val_words:
        return "", [], 0.0
    txt = " ".join(w.text.lstrip(":").strip() for w in val_words).strip(" :")
    conf = sum(w.confidence for w in val_words) / len(val_words)
    return txt, val_words, round(conf, 4)


def _gender_candidate(line: list[OCRWord], page_num: int, threshold: float) -> ExtractedFieldCandidate | None:
    row = GENDER_ROW.match(" ".join(w.text for w in line))
    if not row:
        return None
    raw = row["gender"].strip()
    value = normalized_gender(raw)
    # The smallest reliable source box is a complete OCR token, even when it contains two cells.
    start = row.start("gender")
    offset = 0
    evidence = []
    for word in line:
        end = offset + len(word.text)
        if raw and offset < start + len(raw) and end > start:
            evidence.append(word)
        offset = end + 1
    confidence = min((w.confidence for w in evidence), default=0.0)
    return ExtractedFieldCandidate(
        field_name="jenis_kelamin", field_value=value or raw or None,
        status="ditemukan" if value and confidence >= threshold else "perlu_verifikasi",
        confidence=confidence, page_num=page_num, bbox=_union_bbox(evidence),
        evidence_snippet=raw or None, is_sensitive=True,
    )


def extract_ktp_fields(
    words: list[OCRWord],
    page_num: int = 1,
    page_image: np.ndarray | None = None,
    review_threshold: float = 0.82,
    enable_crop_reocr: bool = True,
) -> list[ExtractedFieldCandidate]:
    """Extract Indonesian e-KTP fields using label + spatial line layout, keeping NIK strictly as string."""
    heights = sorted((w.bbox[3] - w.bbox[1]) for w in words if (w.bbox[3] - w.bbox[1]) > 2.0)
    median_h = heights[len(heights) // 2] if heights else 18.0
    line_y_tol = max(13.0, round(median_h * 0.72, 1))
    max_x = max((w.bbox[2] for w in words), default=1000.0)
    lines = _group_words_into_lines(words, y_tol=line_y_tol)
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
            conflicting_read = False

            if needs_reocr and enable_crop_reocr and page_image is not None and bbox is not None:
                crop_txt, crop_conf = reocr_field_crop(page_image, bbox)
                crop_compact = crop_txt.replace(" ", "")
                conflicting_read = valid_nik and is_valid_indonesian_nik_format(crop_compact) and compact != crop_compact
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
                region_reads=int(needs_reocr and enable_crop_reocr and page_image is not None and bbox is not None),
                identifier_conflict=conflicting_read,
            )
            continue

        # 2. Nama
        if re.search(r"\bNAMA\b", joined_upper) and "KEPALA" not in joined_upper and "nama" not in found:
            idx = next((i for i, w in enumerate(line) if "NAMA" in w.text.upper()), 0)
            val, vw, conf = _clean_after_colon(line, idx + 1)
            found["nama"] = ExtractedFieldCandidate(
                field_name="nama",
                field_value=val or None,
                status=(
                    "ditemukan"
                    if val and conf >= review_threshold and not name_needs_review(val)
                    else ("perlu_verifikasi" if val else "tidak_ditemukan")
                ),
                confidence=conf,
                page_num=page_num,
                bbox=_union_bbox(vw),
                evidence_snippet=" ".join(w.text for w in line),
                is_sensitive=True,
            )
            continue

        # 3. Tempat/Tgl Lahir
        if ("LAHIR" in joined_upper or "TEMPAT" in joined_upper) and "tanggal_lahir" not in found:
            label_indices = [
                i
                for i, w in enumerate(line)
                if any(k in w.text.upper() for k in ("TEMPAT", "TGL", "LAHIR")) and w.bbox[0] < max_x * 0.36
            ]
            idx = max(label_indices) if label_indices else 0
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
            if candidate := _gender_candidate(line, page_num, review_threshold):
                found["jenis_kelamin"] = candidate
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
                left_tokens = [
                    w
                    for w in line
                    if w.bbox[0] < max_x * 0.72 and not (fname == "pekerjaan" and DATE_DMY_RE.search(w.text))
                ]
                if idx < len(left_tokens):
                    val, vw, conf = _clean_after_colon(left_tokens, idx + 1)
                else:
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

    # Bidirectional cross-check between NIK DDMMYY and tanggal_lahir; re-OCR whichever crop is inconsistent
    nik_cand = found.get("nik")
    tgl_cand = found.get("tanggal_lahir")
    if nik_cand is not None and tgl_cand is not None and nik_cand.field_value:
        tgl_is_iso = bool(tgl_cand.field_value and DATE_YMD_RE.match(tgl_cand.field_value))
        consistent = tgl_is_iso and _nik_matches_birthdate(nik_cand.field_value, tgl_cand.field_value)
        if not consistent:
            recovered = False
            if tgl_is_iso and enable_crop_reocr and page_image is not None and nik_cand.bbox is not None:
                crop_txt, crop_conf = reocr_field_crop(page_image, nik_cand.bbox)
                nik_cand.region_reads += 1
                crop_compact = crop_txt.replace(" ", "").translate(AMBIGUOUS_CHAR_MAP)
                if is_valid_indonesian_nik_format(crop_compact) and _nik_matches_birthdate(crop_compact, tgl_cand.field_value):
                    nik_cand.identifier_inferred = crop_compact != crop_txt.replace(" ", "")
                    nik_cand.identifier_conflict |= is_valid_indonesian_nik_format(nik_cand.field_value) and crop_compact != nik_cand.field_value
                    nik_cand.field_value = str(crop_compact)
                    nik_cand.confidence = crop_conf
                    nik_cand.status = "ditemukan" if crop_conf >= review_threshold else "perlu_verifikasi"
                    recovered = True
            if (
                not recovered
                and is_valid_indonesian_nik_format(nik_cand.field_value)
                and enable_crop_reocr
                and page_image is not None
                and tgl_cand.bbox is not None
            ):
                crop_txt, crop_conf = reocr_field_crop(page_image, tgl_cand.bbox)
                crop_iso = _normalize_date_iso(crop_txt)
                if crop_iso and _nik_matches_birthdate(nik_cand.field_value, crop_iso):
                    tgl_cand.field_value = crop_iso
                    tgl_cand.confidence = crop_conf
                    tgl_cand.status = "ditemukan" if crop_conf >= review_threshold else "perlu_verifikasi"
                    recovered = True
            if not recovered and tgl_is_iso:
                nik_cand.status = "perlu_verifikasi"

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


def nik_matches_birthdate(nik: str | None, iso_date: str | None) -> bool:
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


_nik_matches_birthdate = nik_matches_birthdate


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

    max_x = max((w.bbox[2] for w in words), default=842.0)
    scale = max(max_x / 842.0, 1.0)

    # Locate table header Y so header metadata ("No. 317101...") is excluded from member rows
    header_bottom_y = 0.0
    nik_col_x = 240.0 * scale
    nama_col_x = 58.0 * scale
    jk_col_x = 360.0 * scale
    tempat_col_x = 440.0 * scale
    tgl_col_x = 530.0 * scale
    agama_col_x = 610.0 * scale
    pekerjaan_col_x = 680.0 * scale

    for w in words:
        up = w.text.upper()
        if up == "NAMA" and w.bbox[0] < 230.0 * scale and 85.0 * scale < w.bbox[1] < 270.0 * scale:
            nama_col_x = w.bbox[0] - 4.0 * scale
        elif "NIK" in up and len(up) <= 5 and w.bbox[1] < 270.0 * scale:
            nik_col_x = w.bbox[0] - 8.0 * scale
            header_bottom_y = max(header_bottom_y, w.bbox[3])
        elif up == "JENIS" and w.bbox[0] < 450.0 * scale and w.bbox[1] < 270.0 * scale:
            jk_col_x = w.bbox[0] - 6.0 * scale
        elif up == "TEMPAT" and w.bbox[1] < 270.0 * scale:
            tempat_col_x = w.bbox[0] - 6.0 * scale
        elif up == "TANGGAL" and w.bbox[1] < 270.0 * scale:
            tgl_col_x = w.bbox[0] - 6.0 * scale
        elif up == "AGAMA" and w.bbox[1] < 270.0 * scale:
            agama_col_x = w.bbox[0] - 6.0 * scale
        elif up == "PENDIDIKAN" and w.bbox[1] < 270.0 * scale:
            pekerjaan_col_x = w.bbox[0] - 6.0 * scale

    lower_header_y = min(
        (
            w.bbox[1]
            for w in words
            if w.bbox[1] > header_bottom_y + 20.0 * scale
            and any(k in w.text.upper() for k in ("PASPOR", "KITAP", "HUBUNGAN", "AYAH", "KAWIN"))
        ),
        default=99999.0,
    )
    table_words = [w for w in words if header_bottom_y + 1.0 * scale < w.bbox[1] and w.bbox[3] < lower_header_y - 2.0 * scale]

    if mode == "position_naive":
        # Naive fixed Y-tolerance grouping: wrapped line 2 gets detached or attached to neighbor row
        lines = _group_words_into_lines(table_words, y_tol=7.0 * scale)
        members: list[KKMemberCandidate] = []
        row_counter = 0
        for line in lines:
            nik_tok = next(
                (w for w in line if PURE_16_DIGITS_RE.match(w.text.translate(AMBIGUOUS_CHAR_MAP)) and w.bbox[0] >= nik_col_x - 30.0 * scale),
                None,
            )
            if nik_tok is None:
                continue
            row_counter += 1
            nama_toks = [w.text for w in line if nama_col_x <= w.bbox[0] < nik_col_x and not w.text.isdigit()]
            tgl_raw = " ".join(w.text for w in line if tgl_col_x <= w.bbox[0] < agama_col_x)
            tgl_iso = _normalize_date_iso(tgl_raw)
            nama_str = " ".join(nama_toks).strip() or None
            clean_nik = str(nik_tok.text.translate(AMBIGUOUS_CHAR_MAP))
            valid = bool(nama_str and _nik_matches_birthdate(clean_nik, tgl_iso))
            members.append(
                KKMemberCandidate(
                    row_index=row_counter,
                    nama_lengkap=nama_str,
                    nik=clean_nik,
                    identifier_inferred=clean_nik != nik_tok.text,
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
            if PURE_16_DIGITS_RE.match(w.text.translate(AMBIGUOUS_CHAR_MAP)) and w.bbox[0] >= nik_col_x - 35.0 * scale
        ],
        key=lambda w: w.bbox[1],
    )
    if not nik_anchors:
        return []

    members = []
    line_bucket = 8.0 * scale
    for idx, anchor in enumerate(nik_anchors):
        band_top = anchor.bbox[1] - 4.0 * scale
        if idx + 1 < len(nik_anchors):
            band_bottom = nik_anchors[idx + 1].bbox[1] - 4.0 * scale
        else:
            band_bottom = anchor.bbox[3] + 18.0 * scale

        row_words = [
            w
            for w in table_words
            if band_top <= ((w.bbox[1] + w.bbox[3]) / 2.0) < band_bottom
        ]
        row_words.sort(key=lambda w: (round(w.bbox[1] / line_bucket), w.bbox[0]))

        no_toks = [w.text for w in row_words if w.bbox[0] < nama_col_x and w.text.isdigit()]
        row_idx = int(no_toks[0]) if no_toks else (idx + 1)

        nama_words = [w for w in row_words if nama_col_x <= w.bbox[0] < nik_col_x]
        nama_words.sort(key=lambda w: (round(w.bbox[1] / line_bucket), w.bbox[0]))
        nama_str = " ".join(w.text for w in nama_words).strip() or None

        jk_str = " ".join(w.text for w in row_words if jk_col_x <= w.bbox[0] < tempat_col_x).strip() or None
        tempat_str = " ".join(w.text for w in row_words if tempat_col_x <= w.bbox[0] < tgl_col_x).strip() or None
        tgl_raw = " ".join(w.text for w in row_words if tgl_col_x <= w.bbox[0] < agama_col_x).strip()
        tgl_iso = _normalize_date_iso(tgl_raw)
        agama_str = " ".join(w.text for w in row_words if agama_col_x <= w.bbox[0] < pekerjaan_col_x).strip() or None
        pek_str = " ".join(w.text for w in row_words if w.bbox[0] >= pekerjaan_col_x).strip() or None

        nik_str = str(anchor.text.translate(AMBIGUOUS_CHAR_MAP))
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
                identifier_inferred=nik_str != anchor.text,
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


def extract_kk_members_by_nik_anchor(words: list[OCRWord], page_num: int = 1) -> list[KKMemberCandidate]:
    """Layout-free fallback for real KK scans whose table does not sit where the template expects.

    Every valid NIK below the table header anchors one row; the name is the text to its left on the
    same line. Nothing here is auto-approved: each row is `perlu_verifikasi` so a reviewer confirms it.
    """
    header = min(
        (w for w in words if w.text.upper().strip(".:") == "NIK"),
        key=lambda w: w.bbox[1],
        default=None,
    )
    anchors = []
    for w in words:
        nik = w.text.translate(AMBIGUOUS_CHAR_MAP)
        if not (PURE_16_DIGITS_RE.match(nik) and is_valid_indonesian_nik_format(nik)):
            continue
        if header is not None and w.bbox[1] <= header.bbox[3]:
            continue  # the family card number printed above the table is not a member
        anchors.append((w, nik))
    anchors.sort(key=lambda item: item[0].bbox[1])

    members: list[KKMemberCandidate] = []
    seen: set[str] = set()
    for anchor, nik in anchors:
        if nik in seen:
            continue
        seen.add(nik)
        height = max(anchor.bbox[3] - anchor.bbox[1], 1.0)
        centre = (anchor.bbox[1] + anchor.bbox[3]) / 2.0
        line = sorted(
            (w for w in words if abs(((w.bbox[1] + w.bbox[3]) / 2.0) - centre) <= 0.6 * height),
            key=lambda w: w.bbox[0],
        )
        name_words = [w for w in line if w.bbox[2] <= anchor.bbox[0] and sum(ch.isalpha() for ch in w.text) >= 2]
        nama = " ".join(w.text for w in name_words).strip() or None
        tgl_iso = _normalize_date_iso(" ".join(w.text for w in line if w.bbox[0] >= anchor.bbox[2]))
        row_words = [*name_words, anchor]
        members.append(
            KKMemberCandidate(
                row_index=len(members) + 1,
                nama_lengkap=nama,
                nik=nik,
                identifier_inferred=nik != anchor.text,
                jenis_kelamin=None,
                tempat_lahir=None,
                tanggal_lahir=tgl_iso,
                agama=None,
                pendidikan=None,
                jenis_pekerjaan=None,
                status_hubungan=None,
                row_valid=bool(nama and tgl_iso and _nik_matches_birthdate(nik, tgl_iso)),
                status="perlu_verifikasi",
                confidence=round(sum(w.confidence for w in row_words) / len(row_words), 4),
                page_num=page_num,
                bbox=_union_bbox(row_words),
                validation_notes="Tata letak KK tidak sesuai templat; baris dibaca dari posisi NIK dan perlu diverifikasi",
            )
        )
    return members


def format_npwp_15(digits: str) -> str:
    """Format a 15-digit NPWP string into XX.XXX.XXX.X-XXX.XXX."""
    return f"{digits[0:2]}.{digits[2:5]}.{digits[5:8]}.{digits[8]}-{digits[9:12]}.{digits[12:15]}"


def normalize_npwp_number(raw: str) -> tuple[str | None, bool]:
    """Normalize a 15-digit NPWP (XX.XXX.XXX.X-XXX.XXX) or 16-digit NIK-NPWP."""
    cleaned = " ".join(raw.split()).strip(" :")
    if not cleaned:
        return None, False

    m_fmt = NPWP_FORMATTED_RE.search(cleaned)
    if m_fmt:
        return m_fmt.group(0), True

    m_loose = NPWP_LOOSE_15_RE.search(cleaned)
    if m_loose:
        digits = re.sub(r"\D", "", m_loose.group(0))
        if len(digits) == 15:
            return format_npwp_15(digits), True

    # Pull digit-like tokens when OCR prints spaces or ambiguous letters
    translated = cleaned.translate(AMBIGUOUS_CHAR_MAP)
    m_digits = re.search(r"(?<!\d)(\d{15,16})(?!\d)", translated)
    if m_digits:
        digits = m_digits.group(1)
        if len(digits) == 15:
            return format_npwp_15(digits), True
        if len(digits) == 16:
            return digits, is_valid_indonesian_nik_format(digits)

    only_digits = re.sub(r"\D", "", translated)
    if len(only_digits) == 15:
        return format_npwp_15(only_digits), True
    if len(only_digits) == 16:
        return only_digits, is_valid_indonesian_nik_format(only_digits)

    return cleaned, False


def _npwp_digits_only(value: str | None) -> str:
    return re.sub(r"\D", "", value or "")


_NPWP_HEADER_OR_LABEL_MARKERS = (
    "KEMENTERIAN KEUANGAN",
    "DIREKTORAT JENDERAL PAJAK",
    "REPUBLIK INDONESIA",
    "NOMOR POKOK WAJIB PAJAK",
    "KARTU NPWP",
    "NPWP",
    "NIK",
    "ALAMAT",
    "KPP",
    "KANTOR PELAYANAN",
    "TERDAFTAR",
    "TANGGAL",
    "REGISTERED",
)


def extract_npwp_fields(
    words: list[OCRWord],
    page_num: int = 1,
    page_image: np.ndarray | None = None,
    review_threshold: float = 0.82,
    enable_crop_reocr: bool = True,
) -> list[ExtractedFieldCandidate]:
    """Extract Indonesian NPWP card fields (15-digit formatted or 16-digit NIK-NPWP).

    All personal/taxpayer identifiers are marked is_sensitive=True. Missing required fields
    (nomor_npwp, nama_wajib_pajak) are emitted as tidak_ditemukan so the document routes to review.
    """
    heights = sorted((w.bbox[3] - w.bbox[1]) for w in words if (w.bbox[3] - w.bbox[1]) > 2.0)
    median_h = heights[len(heights) // 2] if heights else 18.0
    line_y_tol = max(12.0, round(median_h * 0.72, 1))
    lines = _group_words_into_lines(words, y_tol=line_y_tol)
    found: dict[str, ExtractedFieldCandidate] = {}
    npwp_line_idx: int | None = None

    for idx_line, line in enumerate(lines):
        line_text = " ".join(w.text for w in line).strip()
        joined_upper = line_text.upper()

        # 1. Nomor NPWP
        if "nomor_npwp" not in found:
            is_npwp_label = bool(re.search(r"\bNPWP(?:16)?\b", joined_upper)) or "NOMOR POKOK WAJIB PAJAK" in joined_upper
            has_fmt_npwp = bool(NPWP_FORMATTED_RE.search(line_text) or NPWP_LOOSE_15_RE.search(line_text))
            is_pure_nik_line = bool(re.match(r"^\s*NIK\b", joined_upper)) and not is_npwp_label

            if (is_npwp_label or has_fmt_npwp) and not is_pure_nik_line:
                raw_val = ""
                val_words: list[OCRWord] = []
                conf = 0.0
                if is_npwp_label:
                    label_idx = max(
                        (
                            i
                            for i, w in enumerate(line)
                            if any(tok in w.text.upper() for tok in ("NPWP", "PAJAK"))
                        ),
                        default=0,
                    )
                    raw_val, val_words, conf = _clean_after_colon(line, label_idx + 1)
                    if not raw_val and idx_line + 1 < len(lines):
                        next_line = lines[idx_line + 1]
                        next_text = " ".join(w.text for w in next_line).strip()
                        if _has_npwp_number(next_text.upper()) and not next_text.upper().startswith("NIK"):
                            raw_val = next_text
                            val_words = next_line
                            conf = round(sum(w.confidence for w in next_line) / max(len(next_line), 1), 4)
                elif has_fmt_npwp:
                    raw_val = line_text
                    val_words = line
                    conf = round(sum(w.confidence for w in line) / max(len(line), 1), 4)

                norm_val, is_valid = normalize_npwp_number(raw_val)
                if norm_val and (is_valid or any(ch.isdigit() for ch in norm_val)):
                    bbox = _union_bbox(val_words) or _union_bbox(line)
                    disagreed = False
                    if (
                        (not is_valid or conf < 0.92)
                        and enable_crop_reocr
                        and page_image is not None
                        and bbox is not None
                    ):
                        crop_txt, crop_conf = reocr_field_crop(page_image, bbox)
                        crop_val, crop_valid = normalize_npwp_number(crop_txt)
                        if not is_valid and crop_valid:
                            norm_val = crop_val
                            raw_val = crop_txt
                            conf = crop_conf
                            is_valid = True
                        elif is_valid and crop_valid:
                            if _npwp_digits_only(crop_val) != _npwp_digits_only(norm_val):
                                disagreed = True
                            elif crop_conf > conf:
                                conf = crop_conf

                    if is_valid and conf >= review_threshold and not disagreed:
                        status = "ditemukan"
                    else:
                        status = "perlu_verifikasi"

                    snippet = line_text
                    if disagreed:
                        snippet = f"{snippet} | Dua kali baca NPWP memberi hasil berbeda"
                    found["nomor_npwp"] = ExtractedFieldCandidate(
                        field_name="nomor_npwp",
                        identifier_inferred=is_valid and _npwp_digits_only(norm_val) != _npwp_digits_only(raw_val),
                        identifier_conflict=disagreed,
                        field_value=norm_val,
                        status=status,
                        confidence=conf,
                        page_num=page_num,
                        bbox=bbox,
                        evidence_snippet=snippet,
                        is_sensitive=True,
                    )
                    npwp_line_idx = idx_line
                    continue

        # 2. NIK (optional on NPWP16 card)
        if re.search(r"\bNIK\b", joined_upper) and "nik" not in found:
            nik_idx = next((i for i, w in enumerate(line) if "NIK" in w.text.upper()), 0)
            raw_val, vw, conf = _clean_after_colon(line, nik_idx + 1)
            compact = re.sub(r"\s+", "", raw_val).translate(AMBIGUOUS_CHAR_MAP)
            if compact:
                valid_nik = is_valid_indonesian_nik_format(compact)
                found["nik"] = ExtractedFieldCandidate(
                    field_name="nik",
                    field_value=compact,
                    identifier_inferred=compact != re.sub(r"\s+", "", raw_val),
                    status="ditemukan" if (valid_nik and conf >= review_threshold) else "perlu_verifikasi",
                    confidence=conf,
                    page_num=page_num,
                    bbox=_union_bbox(vw) or _union_bbox(line),
                    evidence_snippet=line_text,
                    is_sensitive=True,
                )
                continue

        # 3. Nama Wajib Pajak (explicit label)
        if (
            (re.search(r"\bNAMA\s+WAJIB\s+PAJAK\b", joined_upper) or re.search(r"\bNAMA\b", joined_upper))
            and "nama_wajib_pajak" not in found
        ):
            label_idx = max(
                (i for i, w in enumerate(line) if w.text.upper().rstrip(":") in ("NAMA", "WAJIB", "PAJAK")),
                default=0,
            )
            val, vw, conf = _clean_after_colon(line, label_idx + 1)
            if val:
                found["nama_wajib_pajak"] = ExtractedFieldCandidate(
                    field_name="nama_wajib_pajak",
                    field_value=val,
                    status=(
                        "ditemukan"
                        if (conf >= review_threshold and not name_needs_review(val))
                        else "perlu_verifikasi"
                    ),
                    confidence=conf,
                    page_num=page_num,
                    bbox=_union_bbox(vw) or _union_bbox(line),
                    evidence_snippet=line_text,
                    is_sensitive=True,
                )
                continue

        # 4. Alamat
        if re.search(r"\bALAMAT\b", joined_upper) and "alamat" not in found:
            idx = next((i for i, w in enumerate(line) if "ALAMAT" in w.text.upper()), 0)
            val, vw, conf = _clean_after_colon(line, idx + 1)
            if val:
                found["alamat"] = ExtractedFieldCandidate(
                    field_name="alamat",
                    field_value=val,
                    status="ditemukan" if conf >= review_threshold else "perlu_verifikasi",
                    confidence=conf,
                    page_num=page_num,
                    bbox=_union_bbox(vw) or _union_bbox(line),
                    evidence_snippet=line_text,
                    is_sensitive=True,
                )
                continue

        # 5. KPP
        if (re.search(r"\bKPP\b", joined_upper) or "KANTOR PELAYANAN PAJAK" in joined_upper) and "kpp" not in found:
            if ":" in line_text:
                colon_idx = next((i for i, w in enumerate(line) if ":" in w.text), 0)
                after = line[colon_idx].text.split(":", 1)[1].strip()
                vw = ([line[colon_idx]] if after else []) + line[colon_idx + 1 :]
                val = (after + " " + " ".join(w.text for w in line[colon_idx + 1 :])).strip()
            else:
                vw = line
                val = line_text
            if val:
                conf = round(sum(w.confidence for w in vw) / max(len(vw), 1), 4)
                found["kpp"] = ExtractedFieldCandidate(
                    field_name="kpp",
                    field_value=val,
                    status="ditemukan" if conf >= review_threshold else "perlu_verifikasi",
                    confidence=conf,
                    page_num=page_num,
                    bbox=_union_bbox(vw) or _union_bbox(line),
                    evidence_snippet=line_text,
                    is_sensitive=True,
                )
                continue

        # 6. Tanggal Terdaftar
        if ("TERDAFTAR" in joined_upper or "REGISTERED" in joined_upper) and "tanggal_terdaftar" not in found:
            label_idx = max(
                (i for i, w in enumerate(line) if any(k in w.text.upper() for k in ("TERDAFTAR", "REGISTERED", "TANGGAL", "TGL"))),
                default=0,
            )
            val, vw, conf = _clean_after_colon(line, label_idx + 1)
            iso_date = _normalize_date_iso(val or line_text)
            if iso_date or val:
                found["tanggal_terdaftar"] = ExtractedFieldCandidate(
                    field_name="tanggal_terdaftar",
                    field_value=iso_date or val,
                    status="ditemukan" if (iso_date and conf >= review_threshold) else "perlu_verifikasi",
                    confidence=conf or round(sum(w.confidence for w in line) / max(len(line), 1), 4),
                    page_num=page_num,
                    bbox=_union_bbox(vw) or _union_bbox(line),
                    evidence_snippet=line_text,
                    is_sensitive=True,
                )

    # Unlabelled NPWP card fallback: taxpayer name printed right below the NPWP number line
    if "nama_wajib_pajak" not in found and npwp_line_idx is not None:
        for cand_idx in range(npwp_line_idx + 1, min(npwp_line_idx + 3, len(lines))):
            cand_line = lines[cand_idx]
            cand_text = " ".join(w.text for w in cand_line).strip()
            cand_up = cand_text.upper()
            if not cand_text or any(m in cand_up for m in _NPWP_HEADER_OR_LABEL_MARKERS):
                continue
            if re.search(r"\d{6,}", cand_text):
                continue
            conf = round(sum(w.confidence for w in cand_line) / max(len(cand_line), 1), 4)
            found["nama_wajib_pajak"] = ExtractedFieldCandidate(
                field_name="nama_wajib_pajak",
                field_value=cand_text,
                status="ditemukan" if (conf >= review_threshold and not name_needs_review(cand_text)) else "perlu_verifikasi",
                confidence=conf,
                page_num=page_num,
                bbox=_union_bbox(cand_line),
                evidence_snippet=cand_text,
                is_sensitive=True,
            )
            break

    for required in ("nomor_npwp", "nama_wajib_pajak"):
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


def _fill_unlabelled_certificate_fields(
    found: dict[str, ExtractedFieldCandidate],
    lines: list[list[OCRWord]],
    full_text: str,
    page_num: int,
) -> None:
    """English certificates often print the type in the heading and the date in a sentence, without a label.

    These values are inferred from running text, so they are always 'perlu_verifikasi'.
    """
    flat = " ".join(full_text.split())
    if "jenis_sertifikat" not in found:
        m = re.search(r"\bCERTIFICATE\s+OF\s+([A-Z]+)\b", flat.upper())
        if m:
            found["jenis_sertifikat"] = ExtractedFieldCandidate(
                field_name="jenis_sertifikat",
                field_value=f"Certificate of {m.group(1).title()}",
                status="perlu_verifikasi",
                confidence=0.5,
                page_num=page_num,
                bbox=None,
                evidence_snippet=m.group(0),
                is_sensitive=False,
            )
    if "tanggal_terbit" not in found:
        for line in lines:
            line_text = " ".join(w.text for w in line)
            iso = _normalize_date_iso(line_text)
            if iso and MONTH_NAME_DATE_RE.search(line_text):
                found["tanggal_terbit"] = ExtractedFieldCandidate(
                    field_name="tanggal_terbit",
                    field_value=iso,
                    status="perlu_verifikasi",
                    confidence=round(sum(w.confidence for w in line) / len(line), 4),
                    page_num=page_num,
                    bbox=_union_bbox(line),
                    evidence_snippet=line_text,
                    is_sensitive=False,
                )
                break


_CERT_NUMERIC_DOUBLE_READ_FIELDS = frozenset(
    {"nilai", "jumlah", "jumlah_barang", "total", "nilai_pertanggungan", "nilai_fob", "berat", "nomor_sertifikat"}
)
_ISO_DATE_EXACT_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _is_numeric_double_read_field(field_name: str) -> bool:
    return (
        field_name in _CERT_NUMERIC_DOUBLE_READ_FIELDS
        or field_name.startswith(("nilai_", "jumlah_", "total_"))
    )


def _apply_certificate_audit_rules(
    found: dict[str, ExtractedFieldCandidate],
    page_image: np.ndarray | None,
    enable_crop_reocr: bool,
) -> None:
    """Enforce auditable cross-field date order and scanned numeric double-read rules."""
    issue = found.get("tanggal_terbit")
    for expiry_key in ("berlaku_sampai", "tanggal_akhir"):
        expiry = found.get(expiry_key)
        if (
            issue is not None
            and expiry is not None
            and issue.field_value
            and expiry.field_value
            and _ISO_DATE_EXACT_RE.match(issue.field_value)
            and _ISO_DATE_EXACT_RE.match(expiry.field_value)
            and expiry.field_value < issue.field_value
        ):
            expiry.status = "perlu_verifikasi"
            note = "Tanggal berlaku lebih awal dari tanggal terbit"
            if note not in (expiry.evidence_snippet or ""):
                expiry.evidence_snippet = f"{expiry.evidence_snippet or ''} | {note}".strip(" |")

    if not (enable_crop_reocr and page_image is not None):
        return

    for fname, cand in found.items():
        if not _is_numeric_double_read_field(fname):
            continue
        if not cand.field_value or cand.bbox is None or cand.confidence >= 0.90:
            continue
        if "Dua kali baca" in (cand.evidence_snippet or ""):
            continue
        second_raw, _ = reocr_field_crop(page_image, cand.bbox)
        if not second_raw:
            continue
        first_key = re.sub(r"[^A-Z0-9]", "", cand.field_value.upper())
        second_key = re.sub(r"[^A-Z0-9]", "", second_raw.upper())
        first_digits = re.sub(r"\D", "", first_key)
        second_digits = re.sub(r"\D", "", second_key)
        digits_disagree = bool(first_digits and second_digits and first_digits != second_digits)
        if first_key and second_key and (digits_disagree or first_key != second_key):
            cand.status = "perlu_verifikasi"
            cand.evidence_snippet = f"{cand.evidence_snippet or ''} | Dua kali baca memberi hasil berbeda".strip(" |")


def extract_certificate_fields(
    words: list[OCRWord],
    full_text: str,
    page_num: int = 1,
    review_threshold: float = 0.80,
    page_image: np.ndarray | None = None,
    enable_crop_reocr: bool = True,
) -> list[ExtractedFieldCandidate]:
    """Extract certificate metadata when label and value exist."""
    lines = _group_words_into_lines(words, y_tol=10.0)
    required_base_fields = ("jenis_sertifikat", "nomor_sertifikat", "penerbit", "tanggal_terbit")
    spec_map = [
        ("jenis_sertifikat", ("JENIS SERTIFIKAT", "CERTIFICATE TYPE")),
        (
            "nomor_sertifikat",
            ("NOMOR SERTIFIKAT", "NOMOR :", "NO. SERTIFIKAT", "CERTIFICATE NUMBER", "CERTIFICATE NO", "CERTIFICATE ID"),
        ),
        ("penerbit", ("PENERBIT", "DITERBITKAN OLEH", "ISSUED BY", "ISSUING BODY")),
        ("tanggal_terbit", ("TANGGAL TERBIT", "TANGGAL DITERBITKAN", "DATE OF ISSUE", "ISSUE DATE", "ISSUED ON")),
        (
            "berlaku_sampai",
            ("BERLAKU SAMPAI", "MASA BERLAKU SAMPAI", "BERLAKU HINGGA", "VALID UNTIL", "VALID TO", "EXPIRY DATE", "DATE OF EXPIRY", "EXPIRATION DATE"),
        ),
    ]
    from app.certificate_fields import apply_certificate_schema, extra_base_patterns

    schema, schema_score = detect_certificate_schema(full_text)
    if schema is not None and labelled_field_count(schema, full_text) < MIN_LABELLED_FIELDS:
        # The title names a type ("SKA", "Halal") but the page does not carry that type's labelled
        # fields: read it as a generic certificate instead of demanding fields it never prints.
        schema = None
    if schema is not None:
        extras = extra_base_patterns(schema)
        spec_map = [(name, tuple(dict.fromkeys((*patterns, *extras.get(name, ()))))) for name, patterns in spec_map]
    found: dict[str, ExtractedFieldCandidate] = {}

    label_patterns = [pat for _, patterns in spec_map for pat in patterns]
    if schema is not None:
        label_patterns += [alias for spec in schema.fields for alias in spec.aliases]
    label_res = [(None, re.compile(rf"(?<![A-Z0-9]){re.escape(pat)}(?![A-Z0-9])")) for pat in dict.fromkeys(label_patterns)]
    own_label_res = {
        name: [re.compile(rf"(?<![A-Z0-9]){re.escape(pat)}(?![A-Z0-9])") for pat in patterns] for name, patterns in spec_map
    }

    def _line_has_other_label(line_words: list[OCRWord], own_field: str) -> bool:
        # A label starts the line or is followed by a colon; the same word inside a value does not count,
        # and a value may begin with its own field's label word ("Laboratorium Uji Mutu ...").
        up = " ".join(w.text.upper() for w in line_words)
        own = own_label_res[own_field]
        def _blocks(m: re.Match[str]) -> bool:
            colon_follows = up[m.end() :].lstrip().startswith(":")
            at_line_start = not any(ch.isalnum() for ch in up[: m.start()])
            is_own = any(o.fullmatch(up[m.start() : m.end()]) for o in own)
            # An own-field wording only blocks when a colon shows it is the label line itself
            return (at_line_start or colon_follows) and (not is_own or colon_follows)

        return any(_blocks(m) for _, r in label_res for m in r.finditer(up))

    for line_index, line in enumerate(lines):
        up_line = " ".join(w.text.upper() for w in line)
        for fname, patterns in spec_map:
            if fname in found:
                continue
            matches = [
                m
                for pat in patterns
                if (m := re.search(rf"(?<![A-Z0-9]){re.escape(pat)}(?![A-Z0-9])", up_line)) is not None
            ]
            # The longest wording wins: "NOMOR SERTIFIKAT HALAL" over "NOMOR SERTIFIKAT"
            match = max(matches, key=lambda m: m.end() - m.start(), default=None)
            if match is not None:
                colon_pos = next((i for i, w in enumerate(line) if ":" in w.text), None)
                if colon_pos is not None:
                    after_first = line[colon_pos].text.split(":", 1)[1].strip()
                    val_words = ([line[colon_pos]] if after_first else []) + line[colon_pos + 1 :]
                    raw_val = (after_first + " " + " ".join(w.text for w in line[colon_pos + 1 :])).strip()
                else:
                    # No colon: the value is whatever follows the label wording, however many words it has
                    offset, val_words = 0, []
                    for w in line:
                        if offset >= match.end():
                            val_words.append(w)
                        offset += len(w.text) + 1
                    raw_val = " ".join(w.text for w in val_words).strip()

                if not raw_val and line_index + 1 < len(lines) and not _line_has_other_label(lines[line_index + 1], fname):
                    # Label on one line and its value on the next (common on stacked certificate layouts)
                    val_words = lines[line_index + 1]
                    raw_val = " ".join(w.text for w in val_words).strip()

                if fname == "nomor_sertifikat" and not any(ch.isdigit() or ch in "-/." for ch in raw_val):
                    continue  # a bare word such as "(NIB)" in a title is not a number; keep looking
                if fname in ("tanggal_terbit", "berlaku_sampai") and raw_val:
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

    _fill_unlabelled_certificate_fields(found, lines, full_text, page_num)
    if schema is not None:
        stop_aliases = tuple(pat for _, patterns in spec_map for pat in patterns)
        apply_certificate_schema(
            schema, schema_score, found, lines, full_text, page_num, stop_aliases, review_threshold,
            page_image if enable_crop_reocr else None,
        )

    for fname in required_base_fields:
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

    _apply_certificate_audit_rules(found, page_image, enable_crop_reocr)

    return list(found.values())
