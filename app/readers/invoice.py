"""Read health invoices and receipts whose rows and labels differ per issuer.

Fixed fields: penyedia, nomor_invoice, tanggal_invoice, nama_pasien, total, mata_uang, jumlah_rincian.
Rows become rincian.{n}.{kolom}. Known headers map to tanggal, kode, uraian and jumlah, the money
column is always nominal, and any other header keeps its printed name. Label and amount lines after
the table become ringkasan.{label}. Other "Label: value" pairs become lain.{label}.

The total is trusted only when the rows add up to it, and an amount due only when the lines
between the total and the amount due add up to it. Nothing is guessed: a value without a source
location is not produced.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from app.canonical.tables import _estimate_char_width, _row_column_groups, _RowBand, group_words_into_rows
from app.certificate_fields import _parse_number
from app.extractors import ExtractedFieldCandidate, _union_bbox
from app.ocr import OCRWord, PageInspectionResult
from app.readers.number_words import words_date_iso

_TOTAL_LABEL = (
    r"(?:GRAND\s+TOTAL|SUB\s*TOTAL|TOTAL(?:\s+[A-Z]+){0,2}"
    r"|JUMLAH\s+(?:TOTAL|TAGIHAN|BIAYA|BAYAR|DIBAYAR|YANG\s+HARUS\s+DIBAYAR)"
    r"|(?:PATIENT\s+|BALANCE\s+)?AMOUNT\s+DUE|BALANCE\s+DUE)"
)
_AMOUNT = r"\(?-?\s*(?:RP\.?|IDR|USD|SGD|EUR|\$)?\s*-?\d[\d.,]*\)?"
TOTAL_LINE = re.compile(rf"^\s*(?P<label>{_TOTAL_LABEL})\s*[:=]?\s*(?P<amount>{_AMOUNT})\s*$")
_LABEL_AMOUNT = re.compile(rf"^(?P<label>.*[A-Za-z].*?)\s*[:=]?\s*(?P<amount>{_AMOUNT})\s*$", re.I)
_AMOUNT_ONLY = re.compile(rf"^\s*{_AMOUNT}\s*$", re.I)
_DUE = re.compile(r"AMOUNT\s+DUE|BALANCE\s+DUE|YANG\s+HARUS\s+DIBAYAR|SISA\s+TAGIHAN|TOTAL\s+BAYAR|JUMLAH\s+BAYAR")
_PROVIDER = re.compile(r"RUMAH\s+SAKIT|\bRSU?D?\b|HOSPITAL|KLINIK|CLINIC|APOTE?I?K|PHARMACY|LABORATORIUM"
                       r"|OPTIK|OPTICAL|PUSKESMAS|DOKTER", re.I)
_KV = re.compile(r"^(?P<label>[^:]{1,40}?)\s*:\s*(?P<value>.+)$")
_COLUMNS = {
    "uraian": ("DESCRIPTION", "DESKRIPSI", "URAIAN", "NAMA BARANG", "NAMA ITEM", "ITEM", "KETERANGAN",
               "LAYANAN", "TINDAKAN", "NAMA OBAT", "PRODUK", "NAMA"),
    "tanggal": ("DATE", "TANGGAL", "TGL"),
    "kode": ("CODE", "KODE", "CPT"),
    "jumlah": ("QTY", "QUANTITY", "KUANTITAS", "JUMLAH", "JML", "BANYAK"),
}
_FIXED = {
    "nomor_invoice": ("NO. INVOICE", "NO INVOICE", "NOMOR INVOICE", "INVOICE NO", "INVOICE NUMBER", "NO. KWITANSI",
                      "NO KWITANSI", "NO. KUITANSI", "NOMOR KUITANSI", "NO. NOTA", "NO NOTA", "NOMOR NOTA",
                      "NO. TAGIHAN", "NO. TRANSAKSI", "NO TRANSAKSI", "NO. BILLING", "BILL NO", "RECEIPT NO", "STATEMENT NO"),
    "tanggal_invoice": ("TANGGAL", "TGL", "TGL.", "TANGGAL TRANSAKSI", "TANGGAL INVOICE", "TANGGAL NOTA",
                        "STATEMENT DATE", "INVOICE DATE", "BILL DATE", "DATE"),
    "nama_pasien": ("NAMA PASIEN", "PATIENT NAME", "PASIEN", "PATIENT", "NAMA"),
}
_FIXED_BY_ALIAS = {alias: name for name, aliases in _FIXED.items() for alias in aliases}
MAX_ROWS = 200
MAX_EXTRA = 40
TOLERANCE = 0.005


@dataclass
class _Pair:
    label: str
    value: str
    words: list[OCRWord]


def has_total_line(page: PageInspectionResult) -> bool:
    """True when a line is a total label followed by an amount. A multi-page bill prints it last."""
    return any(TOTAL_LINE.match(line.upper()) for line in page.full_text.splitlines())


def parse_amount(text: str) -> float | None:
    """'(177,000)' -> -177000.0, '-$883.00' -> -883.0. Anything else than one amount gives None."""
    text = text.strip()
    if not _AMOUNT_ONLY.match(text):
        return None
    value = _parse_number(re.search(r"\d[\d.,]*", text).group(0))
    if value is None:
        return None
    return -value if (text.startswith("(") and text.endswith(")")) or "-" in text else value


def _slug(label: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_")[:40] or "isian"


def _text(words: list[OCRWord]) -> str:
    return " ".join(w.text for w in words)


def _confidence(words: list[OCRWord]) -> float:
    return round(sum(w.confidence for w in words) / len(words), 4) if words else 0.0


def _field(name: str, value: str | None, words: list[OCRWord], page_num: int, *, valid: bool = True,
           threshold: float = 0.82, snippet: str | None = None, sensitive: bool = False,
           derived: bool = False) -> ExtractedFieldCandidate:
    """A derived value (counted or inferred from the whole page) has no single source box."""
    confidence = _confidence(words)
    if value is None:
        status = "tidak_ditemukan"
    elif derived:
        status = "ditemukan" if valid else "perlu_verifikasi"
    else:
        status = "ditemukan" if valid and words and confidence >= threshold else "perlu_verifikasi"
    return ExtractedFieldCandidate(field_name=name, field_value=value, status=status, confidence=confidence,
                                   page_num=page_num, bbox=_union_bbox(words), evidence_snippet=snippet,
                                   is_sensitive=sensitive)


def _rows(page: PageInspectionResult) -> list[list[OCRWord]]:
    return [band.words for band in group_words_into_rows(page.words)]


def _cells(row: list[OCRWord], gap: float) -> list[list[OCRWord]]:
    return _row_column_groups(_RowBand(0.0, 0.0, row), gap)


def _column_name(text: str) -> str | None:
    up = " ".join(text.upper().strip(" :").split())
    return next((name for name, aliases in _COLUMNS.items() if up in aliases), None)


def _find_header(rows: list[list[OCRWord]], gap: float) -> int | None:
    for index, row in enumerate(rows):
        cells = _cells(row, gap)
        if len(cells) >= 2 and ":" not in _text(row) and any(_column_name(_text(c)) == "uraian" for c in cells):
            return index
    return None


def _assign(word: OCRWord, headers: list[list[OCRWord]]) -> int:
    spans = [(min(w.bbox[0] for w in h), max(w.bbox[2] for w in h)) for h in headers]
    overlaps = [min(word.bbox[2], x2) - max(word.bbox[0], x1) for x1, x2 in spans]
    best = max(range(len(spans)), key=overlaps.__getitem__)
    if overlaps[best] > 0:
        return best
    centre = (word.bbox[0] + word.bbox[2]) / 2
    return min(range(len(spans)), key=lambda i: abs(centre - (spans[i][0] + spans[i][1]) / 2))


def _table(rows: list[list[OCRWord]], header: int, end: int, gap: float):
    """Return (column names, items). Each item maps a column index to its words."""
    headers = _cells(rows[header], gap)
    grid = []
    for row in rows[header + 1:end]:
        cols: dict[int, list[OCRWord]] = {}
        for word in row:
            cols.setdefault(_assign(word, headers), []).append(word)
        grid.append(cols)
    numeric = [i for i in range(len(headers))
               if any(i in cols for cols in grid)
               and all(parse_amount(_text(cols[i])) is not None for cols in grid if i in cols)]
    money = max(numeric) if numeric else None
    names: list[str] = []
    for i, cells in enumerate(headers):
        name = "nominal" if i == money else (_column_name(_text(cells)) or _slug(_text(cells)))
        names.append(name if name not in names else f"{name}_{i + 1}")
    if money is None:
        return names, []
    description = names.index("uraian") if "uraian" in names else 0
    items: list[dict[int, list[OCRWord]]] = []
    for cols in grid:
        if money in cols:
            items.append(cols)
        elif items and cols:
            # A wrapped description continues the row above it.
            items[-1].setdefault(description, []).extend(w for c in cols.values() for w in c)
    return names, items[:MAX_ROWS]


def _pairs(row: list[OCRWord], gap: float) -> list[_Pair]:
    cells = _cells(row, gap)
    pairs: list[_Pair] = []
    i = 0
    while i < len(cells):
        text = _text(cells[i]).strip()
        match = _KV.match(text)
        if match and re.search(r"[A-Za-z]", match["label"]):
            colon = next(k for k, w in enumerate(cells[i]) if ":" in w.text)
            tail = cells[i][colon].text.split(":", 1)[1]
            words = ([cells[i][colon]] if tail.strip() else []) + cells[i][colon + 1:]
            pairs.append(_Pair(match["label"], match["value"].strip(), words))
            i += 1
            continue
        label = text.rstrip(":").strip()
        has_next = i + 1 < len(cells) and not _text(cells[i + 1]).strip().endswith(":")
        if has_next and (text.endswith(":") or label.upper() in _FIXED_BY_ALIAS):
            pairs.append(_Pair(label, _text(cells[i + 1]).strip(), cells[i + 1]))
            i += 2
            continue
        i += 1
    return pairs


def _currency(page: PageInspectionResult) -> ExtractedFieldCandidate:
    up = page.full_text.upper()
    if re.search(r"\bRP\.?\s*\d|\bIDR\b", up):
        return _field("mata_uang", "IDR", [], page.page_num, snippet="Rp atau IDR pada halaman", derived=True)
    if re.search(r"\bUSD\b|US\$", up):
        return _field("mata_uang", "USD", [], page.page_num, snippet="USD pada halaman", derived=True)
    if "$" in up:
        return _field("mata_uang", "USD", [], page.page_num, valid=False, derived=True,
                      snippet="Simbol $ dipakai beberapa mata uang. Pastikan mata uangnya.")
    return _field("mata_uang", None, [], page.page_num)


def extract_invoice_fields(page: PageInspectionResult, review_threshold: float = 0.82) -> list[ExtractedFieldCandidate]:
    num = page.page_num
    rows = _rows(page)
    gap = 2.0 * _estimate_char_width(page.words) if page.words else 16.0
    header = _find_header(rows, gap)
    total_rows = [i for i, row in enumerate(rows) if TOTAL_LINE.match(_text(row).upper())]
    end = next((i for i in total_rows if header is None or i > header), len(rows))
    names, items = _table(rows, header, end, gap) if header is not None else ([], [])

    # Label and amount lines from the first total on.
    summary: list[tuple[int, str, float, list[OCRWord]]] = []
    for i in range(end, len(rows)):
        match = _LABEL_AMOUNT.match(_text(rows[i]))
        amount = parse_amount(match["amount"]) if match else None
        if amount is not None:
            summary.append((i, match["label"].strip(" :="), amount, rows[i]))
    used = set(range(header, end)) if header is not None else set()
    used.update(i for i, *_ in summary)

    fields: list[ExtractedFieldCandidate] = []
    fixed: dict[str, ExtractedFieldCandidate] = {}
    extra: list[ExtractedFieldCandidate] = []
    for i, row in enumerate(rows):
        if i in used:
            continue
        for pair in _pairs(row, gap):
            name = _FIXED_BY_ALIAS.get(" ".join(pair.label.upper().split()))
            if name and name not in fixed:
                valid = True
                value = pair.value
                if name == "tanggal_invoice":
                    iso = words_date_iso(value)
                    value, valid = (iso or value), iso is not None
                fixed[name] = _field(name, value, pair.words, num, valid=valid, threshold=review_threshold,
                                     snippet=f"{pair.label}: {pair.value}", sensitive=name == "nama_pasien")
            elif len(extra) < MAX_EXTRA:
                key = "lain." + _slug(pair.label)
                if all(f.field_name != key for f in extra):
                    extra.append(_field(key, pair.value, pair.words, num, threshold=review_threshold,
                                        snippet=pair.label, sensitive=True))

    provider = next((row for row in rows[:3] if _PROVIDER.search(_text(row)) and ":" not in _text(row)), None)
    fields.append(_field("penyedia", _text(provider) if provider else None, provider or [], num, threshold=review_threshold))
    for name in ("nomor_invoice", "tanggal_invoice", "nama_pasien"):
        fields.append(fixed.get(name) or _field(name, None, [], num, sensitive=name == "nama_pasien"))

    nominal = names.index("nominal") if "nominal" in names else None
    item_sum = round(sum(parse_amount(_text(cols[nominal])) for cols in items), 2) if items else None
    totals = [s for s in summary if TOTAL_LINE.match(_text(s[3]).upper())]
    chosen = next((s for s in totals if item_sum is not None and abs(s[2] - item_sum) < TOLERANCE), totals[0] if totals else None)
    if chosen is None:
        fields.append(ExtractedFieldCandidate("total", None, "perlu_verifikasi", 0.0, num,
                                              evidence_snippet="Wajib untuk invoice tetapi tidak terbaca"))
    else:
        index, label, amount, words = chosen
        agrees = item_sum is None or abs(amount - item_sum) < TOLERANCE
        note = (f"{label}. Tanpa rincian untuk dicocokkan" if item_sum is None
                else f"{label}. Jumlah rincian {item_sum:.2f}" + ("" if agrees else f" tidak sama dengan total {amount:.2f}"))
        fields.append(_field("total", f"{amount:.2f}", words, num, valid=agrees, threshold=review_threshold, snippet=note))
    fields.append(_currency(page))
    fields.append(_field("jumlah_rincian", str(len(items)) if header is not None else None, [], num,
                         snippet="Dihitung dari baris rincian", derived=True))

    for n, cols in enumerate(items, start=1):
        for i, words in sorted(cols.items()):
            text = _text(words)
            value = f"{parse_amount(text):.2f}" if i == nominal else text
            fields.append(_field(f"rincian.{n}.{names[i]}", value, words, num, threshold=review_threshold))

    seen: set[str] = set()
    for index, label, amount, words in summary:
        if chosen is not None and index == chosen[0]:
            continue
        key = "ringkasan." + _slug(label)
        if key in seen:
            continue
        seen.add(key)
        valid, note = True, label
        if chosen is not None and index > chosen[0] and _DUE.search(label.upper()):
            between = sum(s[2] for s in summary if chosen[0] < s[0] < index)
            expected = round(chosen[2] + between, 2)
            valid = abs(expected - amount) < TOLERANCE
            note = f"{label}. Total ditambah baris di antaranya {expected:.2f}"
        fields.append(_field(key, f"{amount:.2f}", words, num, valid=valid, threshold=review_threshold, snippet=note))
    return fields + extra
