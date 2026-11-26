"""Lazy CPU embeddings for indexing and querying multilingual documents."""

from __future__ import annotations

import threading
from collections.abc import Iterable
from typing import Any

from app.config import settings


class _LockedTokenizerProxy:
    """Serializes calls into Rust PreTrainedTokenizerFast so concurrent ingest + chat never panic with 'Already borrowed'."""

    def __init__(self, raw_tokenizer: Any, lock: threading.RLock) -> None:
        self._raw = raw_tokenizer
        self._lock = lock

    def encode(self, text: str, *, add_special_tokens: bool = True, verbose: bool = False) -> list[int]:
        with self._lock:
            return list(self._raw.encode(text, add_special_tokens=add_special_tokens, verbose=verbose))

    def num_special_tokens_to_add(self, *, pair: bool = False) -> int:
        with self._lock:
            return int(self._raw.num_special_tokens_to_add(pair=pair))


class EmbeddingEngine:
    """CPU-only multilingual-e5-small embedding wrapper with mandatory 'query: ' and 'passage: ' prefixes."""

    _lock = threading.Lock()
    _shared_instance: EmbeddingEngine | None = None

    def __init__(self, model_path: str | None = None) -> None:
        self.model_path = model_path or str(settings.embedding_model_path.resolve())
        self._model: Any = None
        self._encode_lock = threading.RLock()

    @classmethod
    def shared(cls) -> EmbeddingEngine:
        if cls._shared_instance is None:
            with cls._lock:
                if cls._shared_instance is None:
                    cls._shared_instance = cls()
        return cls._shared_instance

    @classmethod
    def reload(cls, model_path: str | None = None) -> EmbeddingEngine:
        """Point the shared engine at a new checkpoint in place and drop the cached model.

        Services that already hold ``EmbeddingEngine.shared()`` switch vector space together,
        so queries are never embedded with a different model than the re-indexed chunks.
        """
        engine = cls.shared()
        with cls._lock:
            engine.model_path = model_path or str(settings.embedding_model_path.resolve())
            engine._model = None
        return engine

    def _load(self) -> Any:
        if self._model is None:
            with self._lock:
                if self._model is None:
                    from sentence_transformers import SentenceTransformer

                    self._model = SentenceTransformer(
                        self.model_path,
                        device="cpu",
                        local_files_only=True,
                    )
        return self._model

    @property
    def tokenizer(self) -> Any:
        return _LockedTokenizerProxy(self._load().tokenizer, self._encode_lock)

    @property
    def max_sequence_length(self) -> int:
        return int(self._load().max_seq_length)

    def embed_passages(self, passages: list[str]) -> list[list[float]]:
        if not passages:
            return []
        model = self._load()
        prefixed = [f"passage: {p.strip()}" for p in passages]
        with self._encode_lock:
            vecs = model.encode(prefixed, normalize_embeddings=True, convert_to_numpy=True, show_progress_bar=False)
        return [v.astype(float).tolist() for v in vecs]

    def embed_query(self, query: str) -> list[float]:
        model = self._load()
        with self._encode_lock:
            vec = model.encode([f"query: {query.strip()}"], normalize_embeddings=True, convert_to_numpy=True, show_progress_bar=False)[0]
        return vec.astype(float).tolist()


def format_pgvector(vector: Iterable[float]) -> str:
    return "[" + ",".join(f"{value:.6f}" for value in vector) + "]"
