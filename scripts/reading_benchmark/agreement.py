"""How much two readers agree on the same document, without keeping what either of them read.

Without an answer key nobody can say a reading is right. What can be counted is agreement: two
readers built differently rarely make the same mistake, so a word both of them read the same way
is very likely right, and a word only one of them read is where a person should look.

Each reader runs in its own process, so its words have to cross a process boundary. They cross as
marks: keyed hashes made with a secret that exists only for one benchmark run and is never
written anywhere. The marks are counted and then discarded; no text leaves a reader's process.
"""

from __future__ import annotations

import hashlib
import hmac
import re
from collections import Counter
from typing import Any

WORD = re.compile(r"[^\W_]{3,}")  # letters and digits, at least three: shorter scraps are mostly noise
MARK_BYTES = 8


def words(text: str) -> list[str]:
    return [match.group().casefold() for match in WORD.finditer(text)]


def word_marks(text: str, secret: bytes) -> list[str]:
    return [hmac.new(secret, word.encode(), hashlib.sha256).hexdigest()[: 2 * MARK_BYTES] for word in words(text)]


def shared_words(reference: list[str], other: list[str]) -> int:
    """Words both readers produced, counting a repeated word as often as both have it."""
    return sum((Counter(reference) & Counter(other)).values())


def note_agreement(rows: list[dict[str, Any]], reference_marks: list[list[str]]) -> None:
    """Add to each document's counts how many of its words the reference reader read the same way."""
    for row, reference in zip(rows, reference_marks):
        row["counts"]["kata_sama_dengan_acuan"] = shared_words(reference, row.get("marks", []))
        row["counts"]["kata_acuan"] = len(reference)
