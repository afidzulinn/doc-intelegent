"""Level 4: field extraction. One record per (document, member or header, field), then rates.

Correctness criterion ("correct"), used by every later level:
- NIK and Nomor KK: strict digit-by-digit equality of the raw value. No normalisation, no fuzzy match.
  Leading zeros count. A one-digit error is wrong; digit errors are reported apart.
- dates: the same calendar day (values are ISO yyyy-mm-dd in the output contract);
- other text: equality after case, whitespace and punctuation folding (`text.normalise`).
Raw exact match (character for character) is reported next to it. Edit similarity is diagnostic only.
A ground-truth field that is empty (None) is "not populated": a prediction there is spurious.
"""

from __future__ import annotations

import re
from datetime import date

from scripts.evaluation.records import Metric, proportion, value
from scripts.evaluation.text import digits, normalise, operations, similarity

LEVEL = "L4 field extraction"
IDENTITY = ("nik", "nomor_kk")
DATES = ("tanggal_lahir", "tanggal_perkawinan", "tanggal_terbit")
NUMERIC = (*IDENTITY, "kode_pos", "rt", "rw", *DATES)
NAME_LIKE = ("nama_lengkap", "nama_kepala_keluarga", "nama_ayah", "nama_ibu", "alamat", "tempat_lahir")
# Section 28 fields -> contract keys. "Pekerjaan" is jenis_pekerjaan, "Hubungan Keluarga" is status_hubungan.
REPORTED = ("nomor_kk", "nik", "nama_lengkap", "nama_kepala_keluarga", "tempat_lahir", "tanggal_lahir", "jenis_kelamin",
            "alamat", "rt", "rw", "provinsi", "pendidikan", "jenis_pekerjaan", "agama", "status_perkawinan",
            "status_hubungan", "nama_ayah", "nama_ibu", "kewarganegaraan", "tanggal_terbit")
ACCEPTED = "ditemukan"  # extraction status of a value the system would release without review
_ALLOWED = {
    "jenis_kelamin": {"LAKI-LAKI", "PEREMPUAN"},
    "agama": {"ISLAM", "KRISTEN", "KATHOLIK", "KATOLIK", "HINDU", "BUDHA", "BUDDHA", "KONGHUCU", "KEPERCAYAAN"},
    "golongan_darah": {"A", "B", "AB", "O", "A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-", "TIDAK TAHU"},
    "kewarganegaraan": {"WNI", "WNA"},
}


def _iso(text: str | None) -> date | None:
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", (text or "").strip())
    if not m:
        return None
    try:
        return date(int(m[1]), int(m[2]), int(m[3]))
    except ValueError:
        return None


def is_correct(field: str, truth: str | None, pred: str | None) -> bool:
    if truth is None:
        return pred in (None, "")
    if pred in (None, ""):
        return False
    if field in IDENTITY:
        return pred == truth
    if field in DATES:
        a, b = _iso(truth), _iso(pred)
        return a is not None and a == b
    return normalise(pred) == normalise(truth)


def is_valid(field: str, pred: str | None) -> bool:
    """Format check only: a valid value can still be wrong."""
    if pred in (None, ""):
        return True
    if field in IDENTITY:
        return bool(re.fullmatch(r"\d{16}", pred))
    if field in DATES:
        return _iso(pred) is not None
    if field in ("rt", "rw"):
        return bool(re.fullmatch(r"\d{1,3}", pred))
    if field == "kode_pos":
        return bool(re.fullmatch(r"\d{5}", pred))
    if field in _ALLOWED:
        return pred.upper().strip() in _ALLOWED[field]
    return True


def record(document_id: str, scope: str, owner: str | None, field: str, truth: str | None, pred: dict | None) -> dict:
    """Compare one field. pred is the prediction entry {value, status, source, evidence} or None."""
    pred = pred or {}
    got = pred.get("value")
    got = None if got in (None, "") else str(got)
    populated = truth is not None
    rec = {
        "document_id": document_id, "scope": scope, "owner": owner, "field": field,
        "truth": truth, "pred": got, "status": pred.get("status"), "source": pred.get("source"),
        "evidence": pred.get("evidence"), "populated": populated, "predicted": got is not None,
        "correct": is_correct(field, truth, got), "raw_exact": got == truth, "valid": is_valid(field, got),
        "accepted": got is not None and pred.get("status") == ACCEPTED,
        "similarity": similarity(normalise(truth or ""), normalise(got or "")) if populated else None,
        "norm_exact": populated and got is not None and normalise(got) == normalise(truth),
    }
    if field in IDENTITY and populated:
        s, d, i = operations(digits(truth), digits(got or ""))
        rec["digit_errors"], rec["digits"] = s + d + i, len(digits(truth))
    return rec


def header_records(truth: dict, prediction: dict) -> list[dict]:
    """Header fields, plus the footer issue date. rt and rw are compared apart."""
    out = []
    pred = prediction.get("header", {})
    for scope, values in (("header", truth.get("header", {})), ("footer", truth.get("footer", {}))):
        for field, expected in values.items():
            out.append(record(truth["document_id"], scope, None, field, expected, pred.get(field)))
    known = set(truth.get("header", {})) | set(truth.get("footer", {}))
    for field, entry in pred.items():  # predicted fields the ground truth does not label are spurious
        if field not in known and entry and entry.get("value") not in (None, "") and not field.startswith(("lain.", "tabel.")):
            out.append(record(truth["document_id"], "header", None, field, None, entry))
    return out


def _rates(recs: list[dict], n_docs: int, suffix: str, breakdown: str, by_doc: dict[str, list[dict]]) -> list[Metric]:
    def clusters(num, den):
        return [(sum(1 for r in rs if num(r)), sum(1 for r in rs if den(r))) for rs in by_doc.values()]

    def prop(name, definition, num, den, unit="field"):
        cl = clusters(num, den)
        return proportion(f"{name}{suffix}", LEVEL, definition, sum(a for a, _ in cl), sum(b for _, b in cl), n_docs,
                          unit=unit, clusters=cl, breakdown=breakdown)

    pop, prd = (lambda r: r["populated"]), (lambda r: r["predicted"])
    tp = lambda r: r["populated"] and r["predicted"] and r["correct"]
    out = [
        prop("field_exact_match", "correct fields / populated ground-truth fields", tp, pop),
        prop("field_raw_exact_match", "values equal character for character / populated ground-truth fields",
             lambda r: r["populated"] and r["raw_exact"], pop),
        prop("field_normalized_exact_match", "values equal after case, space and punctuation folding / populated fields",
             lambda r: r["populated"] and r["norm_exact"], pop),
        prop("field_precision", "correct predicted values / predicted values", tp, prd),
        prop("field_recall", "correct predicted values / populated ground-truth fields", tp, pop),
        proportion(f"field_f1{suffix}", LEVEL, "2 TP / (predicted + populated)", 2 * sum(1 for r in recs if tp(r)),
                   sum(1 for r in recs if prd(r)) + sum(1 for r in recs if pop(r)), n_docs, unit="field", breakdown=breakdown,
                   clusters=[(2 * sum(1 for r in rs if tp(r)), sum(1 for r in rs if prd(r)) + sum(1 for r in rs if pop(r)))
                             for rs in by_doc.values()]),
        prop("missing_field_rate", "populated ground-truth fields left empty / populated ground-truth fields",
             lambda r: r["populated"] and not r["predicted"], pop),
        prop("spurious_field_rate", "values predicted where the ground truth is empty / predicted values",
             lambda r: r["predicted"] and not r["populated"], prd),
        prop("invalid_field_rate", "predicted values failing their format check / predicted values",
             lambda r: r["predicted"] and not r["valid"], prd),
        prop("field_false_acceptance_rate", "auto-accepted values that are wrong / auto-accepted values",
             lambda r: r["accepted"] and not r["correct"], lambda r: r["accepted"]),
        prop("empty_field_accuracy", "empty ground-truth fields left empty / empty ground-truth fields",
             lambda r: not r["populated"] and not r["predicted"], lambda r: not r["populated"]),
    ]
    sims = [r["similarity"] for r in recs if r["similarity"] is not None and r["field"] in NAME_LIKE]
    if sims:
        out.append(value(f"name_address_edit_similarity{suffix}", LEVEL, "diagnostic: mean normalised edit similarity "
                         "of names and addresses (not a correctness criterion)", sum(sims) / len(sims), n_docs,
                         unit="field", breakdown=breakdown))
    ident = [r for r in recs if "digit_errors" in r]
    if ident:
        out.append(proportion(f"identity_digit_error_rate{suffix}", LEVEL, "digit edit operations / ground-truth digits "
                              "of NIK and Nomor KK", sum(r["digit_errors"] for r in ident), sum(r["digits"] for r in ident),
                              n_docs, unit="digit", breakdown=breakdown,
                              clusters=[(sum(r.get("digit_errors", 0) for r in rs), sum(r.get("digits", 0) for r in rs))
                                        for rs in by_doc.values()]))
        out.append(proportion(f"identity_one_digit_error_rate{suffix}", LEVEL, "identity numbers off by exactly one digit "
                              "edit / populated identity numbers", sum(r["digit_errors"] == 1 for r in ident), len(ident),
                              n_docs, unit="field", breakdown=breakdown))
    return out


def metrics(recs: list[dict], breakdown: str = "all") -> list[Metric]:
    """Overall rates, then the same rates per reported field (suffix _<field>)."""
    by_doc: dict[str, list[dict]] = {}
    for r in recs:
        by_doc.setdefault(r["document_id"], []).append(r)
    n_docs = len(by_doc)
    if not recs:
        return []
    out = _rates(recs, n_docs, "", breakdown, by_doc)
    for field in REPORTED:
        subset = [r for r in recs if r["field"] == field]
        if not subset:
            continue
        sub_docs = {d: [r for r in rs if r["field"] == field] for d, rs in by_doc.items()}
        sub_docs = {d: rs for d, rs in sub_docs.items() if rs}
        out += _rates(subset, len(sub_docs), f"_{field}", breakdown, sub_docs)
    numeric = [r for r in recs if r["field"] in NUMERIC]
    if numeric:
        out.append(proportion("numeric_field_exact_match", "L1 text recognition", "numeric and date fields equal "
                              "character for character / populated numeric fields",
                              sum(r["populated"] and r["raw_exact"] for r in numeric), sum(r["populated"] for r in numeric),
                              n_docs, unit="field", breakdown=breakdown,
                              clusters=[(sum(r["populated"] and r["raw_exact"] for r in rs if r["field"] in NUMERIC),
                                         sum(r["populated"] for r in rs if r["field"] in NUMERIC)) for rs in by_doc.values()]))
    # Headline aliases used by the targets.
    for alias, source in (("nik_exact_match", "field_exact_match_nik"), ("nomor_kk_exact_match", "field_exact_match_nomor_kk")):
        found = next((m for m in out if m.name == source), None)
        if found is not None:
            out.append(Metric(**{**found.as_dict(), "name": alias}))
    return out
