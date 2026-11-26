"""Split narrative sections within the local embedding model's token budget."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from app.extractors import NarrativeSection

BODY_TOKENS = 384
TITLE_TOKENS = 64
OVERLAP_TOKENS = 48


class PassageTokenizer(Protocol):
    def encode(self, text: str, *, add_special_tokens: bool, verbose: bool) -> list[int]: ...

    def num_special_tokens_to_add(self, *, pair: bool) -> int: ...


@dataclass(frozen=True)
class SearchPassage:
    section: NarrativeSection
    heading: str
    body: str

    @property
    def embedding_text(self) -> str:
        return f"{self.heading}: {self.body}"

    @property
    def search_text(self) -> str:
        return f"{self.heading}\n{self.body}"


def embedding_text_from_search_text(content: str) -> str:
    """Invert ``SearchPassage.search_text`` back to ``embedding_text`` for re-indexing stored chunks."""
    heading, sep, body = content.partition("\n")
    return f"{heading}: {body}" if sep else content


def chunk_narrative_sections(
    sections: list[NarrativeSection],
    tokenizer: PassageTokenizer,
    max_sequence_length: int,
) -> list[SearchPassage]:
    from langchain_text_splitters import RecursiveCharacterTextSplitter

    def token_count(value: str) -> int:
        return len(tokenizer.encode(value, add_special_tokens=False, verbose=False))

    usable_tokens = max_sequence_length - tokenizer.num_special_tokens_to_add(pair=False)
    title_splitter = RecursiveCharacterTextSplitter(
        chunk_size=min(TITLE_TOKENS, max(1, usable_tokens // 4)),
        chunk_overlap=0,
        length_function=token_count,
    )
    passages: list[SearchPassage] = []
    for section in sections:
        titles = title_splitter.split_text(section.section_title)
        heading = titles[0] if titles else ""
        # Reserve room for the E5 prefix, heading, and token boundaries between them.
        body_budget = min(BODY_TOKENS, usable_tokens - token_count(f"passage: {heading}: ") - 4)
        if body_budget < 1:
            raise ValueError("Embedding context is too short for a narrative passage.")

        body_splitter = RecursiveCharacterTextSplitter(
            chunk_size=body_budget,
            chunk_overlap=min(OVERLAP_TOKENS, body_budget // 4),
            length_function=token_count,
            separators=["\n\n", "\n", ". ", " ", ""],
            keep_separator="end",
        )
        for body in body_splitter.split_text(section.content):
            passage = SearchPassage(section, heading, body)
            if token_count(f"passage: {passage.embedding_text}") > usable_tokens:
                raise ValueError("Passage exceeds the embedding model's sequence length.")
            passages.append(passage)
    return passages
