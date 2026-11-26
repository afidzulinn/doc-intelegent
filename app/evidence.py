"""Evidence models, Indonesian search terms, and grounding checks."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TypedDict

TOKEN_WORD_RE = re.compile(r"[A-Za-z0-9_/-]{2,}")
STOPWORDS_ID = frozenset(
    {
        "apa", "apakah", "berapa", "bagaimana", "siapa", "kapan", "dimana", "yang", "dan", "atau",
        "pada", "untuk", "dari", "dalam", "ini", "itu", "dengan", "oleh", "ke", "di", "adalah",
        "tersebut", "bisa", "dapat", "jika", "bila", "sebelum", "sesudah", "setelah", "dokumen",
    }
)


@dataclass
class RetrievedChunk:
    evidence_id: str
    document_id: str
    filename: str
    page_num: int
    section_title: str
    content: str
    bbox: list[float] | None
    version_num: int = 1
    dense_score: float = 0.0
    keyword_score: float = 0.0
    fused_score: float = 0.0


class EvidenceBlock(TypedDict):
    evidence_id: str
    document_id: str
    filename: str
    page_num: int
    content: str


def content_tokens(text_str: str) -> set[str]:
    return {
        tok.lower()
        for tok in TOKEN_WORD_RE.findall(text_str)
        if tok.lower() not in STOPWORDS_ID and len(tok) >= 2
    }


def apply_context_reduction(
    chunks: list[RetrievedChunk],
    question: str,
    mode: str = "full",
) -> list[EvidenceBlock]:
    """MobileRAG-inspired Selective Content Reduction (SCR): shrinks context while preserving evidence_id & page_num."""
    q_terms = content_tokens(question)
    if mode == "full":
        selected = chunks[:5]
        return [
            {
                "evidence_id": c.evidence_id,
                "document_id": c.document_id,
                "filename": c.filename,
                "page_num": c.page_num,
                "content": c.content,
            }
            for c in selected
        ]

    limit = 3 if mode == "scr_medium" else 2
    reduced: list[EvidenceBlock] = []
    for c in chunks[:limit]:
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", c.content) if s.strip()]
        kept = [
            s
            for s in sentences
            if (content_tokens(s) & q_terms) or any(ch.isdigit() for ch in s)
        ]
        if not kept and sentences:
            kept = sentences[:1]
        if mode == "scr_minimal":
            kept = kept[:2]
        reduced.append(
            {
                "evidence_id": c.evidence_id,
                "document_id": c.document_id,
                "filename": c.filename,
                "page_num": c.page_num,
                "content": " ".join(kept),
            }
        )
    return reduced


def answer_supported_by_evidence(answer: str, cited_text: list[str]) -> bool:
    """Verify that factual tokens and numbers in the LLM answer actually appear in the cited evidence chunks."""
    if not answer.strip() or not cited_text:
        return False
    evidence_corpus = " ".join(cited_text).lower()
    evidence_tokens = content_tokens(evidence_corpus)

    # Every explicit number in the answer must exist in the cited evidence
    number_pattern = r"\b\d+(?:[.,]\d+)?\b"
    if not set(re.findall(number_pattern, answer)) <= set(re.findall(number_pattern, evidence_corpus)):
        return False

    ans_tokens = content_tokens(answer)
    if not ans_tokens:
        return True
    overlap_ratio = len(ans_tokens & evidence_tokens) / max(len(ans_tokens), 1)
    return overlap_ratio >= 0.30
