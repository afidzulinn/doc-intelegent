"""Level 1: text recognition. CER, WER and the stricter text checks, raw and normalised apart.

Predicted words are aligned to ground-truth lines by geometry: a word belongs to the line its centre
falls in. Words on no line count as insertions, so text read where nothing is printed is not lost.
Normalisation only folds case, Unicode width, whitespace and punctuation. It never maps letters to
digits (O to 0, I to 1), so an identity-number misread stays an error in both views.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence

from rapidfuzz.distance import Levenshtein

from scripts.evaluation.geometry import centre_inside
from scripts.evaluation.records import Metric, proportion, value

LEVEL = "L1 text recognition"
_PUNCT = re.compile(r"[\.,:;'\"`]+")


def normalise(text: str | None) -> str:
    text = unicodedata.normalize("NFKC", text or "").casefold()
    return " ".join(_PUNCT.sub(" ", text).split())


def operations(ref: Sequence, hyp: Sequence) -> tuple[int, int, int]:
    """(substitutions, deletions, insertions) of a minimum edit script from ref to hyp."""
    s = d = i = 0
    for op in Levenshtein.editops(ref, hyp):
        if op.tag == "replace":
            s += 1
        elif op.tag == "delete":
            d += 1
        else:
            i += 1
    return s, d, i


def error_rate(ref: Sequence, hyp: Sequence) -> dict:
    """(S + D + I) / N. N = 0 gives rate None: the insertions are still reported."""
    s, d, i = operations(ref, hyp)
    n = len(ref)
    return {"S": s, "D": d, "I": i, "N": n, "errors": s + d + i, "rate": (s + d + i) / n if n else None}


def similarity(ref: str, hyp: str) -> float:
    """1 - Levenshtein / max length. Two empty strings are identical."""
    longest = max(len(ref), len(hyp))
    return 1.0 if not longest else 1.0 - Levenshtein.distance(ref, hyp) / longest


def digits(text: str | None) -> str:
    return "".join(ch for ch in text or "" if ch.isdigit())


def align(lines: list[dict], words: list[dict]) -> tuple[list[str], list[str]]:
    """Predicted text per ground-truth line, plus the words that fell on no line."""
    taken: list[list[dict]] = [[] for _ in lines]
    extra = []
    for word in words:
        home = None
        for index, line in enumerate(lines):
            if line["page"] != word["page"]:
                continue
            x1, y1, x2, y2 = line["bbox"]
            pad = (y2 - y1) * 0.25
            if centre_inside(word["bbox"], [x1 - 0.004, y1 - pad, x2 + 0.004, y2 + pad]):
                home = index
                break
        if home is None:
            extra.append(word["text"])
        else:
            taken[home].append(word)
    return [" ".join(w["text"] for w in sorted(t, key=lambda w: w["bbox"][0])) for t in taken], extra


def document_text(truth: dict, prediction: dict) -> dict:
    """Per-document counts. Raw and normalised are scored on the same alignment."""
    lines = truth.get("text_lines", [])
    hyps, extra = align(lines, prediction.get("words", []))
    out: dict = {"lines": len(lines), "line_exact": 0, "line_exact_norm": 0, "similarity_sum": 0.0}
    for view, fold in (("raw", lambda t: t), ("norm", normalise)):
        c = {"S": 0, "D": 0, "I": 0, "N": 0}
        w = {"S": 0, "D": 0, "I": 0, "N": 0}
        g = {"S": 0, "D": 0, "I": 0, "N": 0}
        for line, hyp in zip(lines, hyps):
            ref, got = fold(line["text"]), fold(hyp)
            for counts, result in ((c, error_rate(ref, got)), (w, error_rate(ref.split(), got.split())),
                                   (g, error_rate(digits(ref), digits(got)))):
                for key in counts:
                    counts[key] += result[key]
        for token in extra:
            c["I"] += len(fold(token))
            w["I"] += len(fold(token).split())
            g["I"] += len(digits(token))
        out[f"char_{view}"], out[f"word_{view}"], out[f"digit_{view}"] = c, w, g
    for line, hyp in zip(lines, hyps):
        out["line_exact"] += line["text"] == hyp
        out["line_exact_norm"] += normalise(line["text"]) == normalise(hyp)
        out["similarity_sum"] += similarity(normalise(line["text"]), normalise(hyp))
    out["extra_words"] = len(extra)
    return out


def _sum(rows: list[dict], key: str) -> dict:
    total = {"S": 0, "D": 0, "I": 0, "N": 0}
    for row in rows:
        for k in total:
            total[k] += row[key][k]
    return total


def metrics(rows: list[dict], breakdown: str = "all") -> list[Metric]:
    """Corpus metrics from document_text rows. Micro = pooled counts, macro = mean of document rates."""
    n_docs = len(rows)
    out: list[Metric] = []
    if not rows or not any(r["lines"] for r in rows):
        return out
    for view in ("raw", "norm"):
        for unit, label in (("char", "CER"), ("word", "WER"), ("digit", "digit error rate")):
            total = _sum(rows, f"{unit}_{view}")
            errors = total["S"] + total["D"] + total["I"]
            name = f"{unit}_error_rate_{view}"
            definition = f"{label} = (S + D + I) / N over {unit}s, {view} text, pooled over documents"
            out.append(proportion(name, LEVEL, definition, errors, total["N"], n_docs, unit=unit,
                                  clusters=[(r[f"{unit}_{view}"]["S"] + r[f"{unit}_{view}"]["D"] + r[f"{unit}_{view}"]["I"],
                                             r[f"{unit}_{view}"]["N"]) for r in rows], breakdown=breakdown,
                                  note="can exceed 1 when insertions are many"))
            rates = [(r[f"{unit}_{view}"]["S"] + r[f"{unit}_{view}"]["D"] + r[f"{unit}_{view}"]["I"]) / r[f"{unit}_{view}"]["N"]
                     for r in rows if r[f"{unit}_{view}"]["N"]]
            out.append(value(f"{name}_macro", LEVEL, f"mean of per-document {label}, {view} text",
                             sum(rates) / len(rates) if rates else None, len(rates), breakdown=breakdown))
        for unit in ("char", "word"):
            total = _sum(rows, f"{unit}_{view}")
            out.append(proportion(f"{unit}_exact_match_{view}", LEVEL,
                                  f"ground-truth {unit}s kept unchanged = (N - S - D) / N, {view} text",
                                  total["N"] - total["S"] - total["D"], total["N"], n_docs, unit=unit,
                                  clusters=[(r[f"{unit}_{view}"]["N"] - r[f"{unit}_{view}"]["S"] - r[f"{unit}_{view}"]["D"],
                                             r[f"{unit}_{view}"]["N"]) for r in rows], breakdown=breakdown))
    lines = sum(r["lines"] for r in rows)
    out.append(proportion("line_exact_match_raw", LEVEL, "ground-truth lines read character for character",
                          sum(r["line_exact"] for r in rows), lines, n_docs, unit="line",
                          clusters=[(r["line_exact"], r["lines"]) for r in rows], breakdown=breakdown))
    out.append(proportion("line_exact_match_norm", LEVEL, "ground-truth lines equal after case, space and punctuation folding",
                          sum(r["line_exact_norm"] for r in rows), lines, n_docs, unit="line",
                          clusters=[(r["line_exact_norm"], r["lines"]) for r in rows], breakdown=breakdown))
    out.append(value("normalized_edit_similarity", LEVEL, "mean over lines of 1 - Levenshtein / max length, normalised text",
                     sum(r["similarity_sum"] for r in rows) / lines if lines else None, n_docs, unit="line", breakdown=breakdown))
    return out
