"""Checks the LangChain splitter at the publishing boundary."""

import json

from app.extractors import NarrativeSection
from app.ingest_pipeline import index_sections


class WordTokenizer:
    def encode(self, text: str, *, add_special_tokens: bool, verbose: bool) -> list[int]:
        return list(range(len(text.split()) + (2 if add_special_tokens else 0)))

    def num_special_tokens_to_add(self, *, pair: bool) -> int:
        return 2


class RecordingEmbedder:
    tokenizer = WordTokenizer()
    max_sequence_length = 48

    def __init__(self) -> None:
        self.passages: list[str] = []

    def embed_passages(self, passages: list[str]) -> list[list[float]]:
        self.passages = passages
        return [[1.0] for _ in passages]


def test_indexing_splits_long_sections_and_retains_source_metadata() -> None:
    embedder = RecordingEmbedder()
    bbox = [10, 20, 200, 300]
    chunks = index_sections([
        NarrativeSection(1, "Audit Internal", " ".join(f"catatan{i}" for i in range(100)), bbox),
        NarrativeSection(2, "Jadwal", "Tetap satu bagian.", bbox),
    ], embedder)

    first_page = [chunk for chunk in chunks if chunk["page_num"] == 1]
    assert len(first_page) > 1
    assert [chunk["chunk_index"] for chunk in first_page] == list(range(len(first_page)))
    assert all(chunk["section_title"] == "Audit Internal" for chunk in first_page)
    assert all(json.loads(chunk["bbox_json"]) == bbox for chunk in first_page)
    assert "catatan0" in first_page[0]["content"]
    assert "catatan99" in first_page[-1]["content"]
    assert "catatan99" in embedder.passages[-2]
    assert chunks[-1]["page_num"] == 2 and chunks[-1]["chunk_index"] == 0
    assert chunks[-1]["content"] == "Jadwal\nTetap satu bagian."
    assert all(
        len(embedder.tokenizer.encode(f"passage: {value}", add_special_tokens=True, verbose=False)) <= 48
        for value in embedder.passages
    )
