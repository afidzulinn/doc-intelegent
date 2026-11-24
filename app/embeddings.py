"""Lazy CPU embeddings for indexing and querying multilingual documents."""

from __future__ import annotations

import threading
from collections.abc import Iterable
from typing import Any

from app.config import settings


class EmbeddingEngine:
    """CPU-only multilingual-e5-small embedding wrapper with mandatory 'query: ' and 'passage: ' prefixes."""

    _lock = threading.Lock()
    _shared_instance: EmbeddingEngine | None = None

    def __init__(self, model_path: str | None = None) -> None:
        self.model_path = model_path or str(settings.embedding_model_path.resolve())
        self._model: Any = None

    @classmethod
    def shared(cls) -> EmbeddingEngine:
        if cls._shared_instance is None:
            with cls._lock:
                if cls._shared_instance is None:
                    cls._shared_instance = cls()
        return cls._shared_instance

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

    def embed_passages(self, passages: list[str]) -> list[list[float]]:
        if not passages:
            return []
        model = self._load()
        prefixed = [f"passage: {p.strip()}" for p in passages]
        vecs = model.encode(prefixed, normalize_embeddings=True, convert_to_numpy=True, show_progress_bar=False)
        return [v.astype(float).tolist() for v in vecs]

    def embed_query(self, query: str) -> list[float]:
        model = self._load()
        vec = model.encode([f"query: {query.strip()}"], normalize_embeddings=True, convert_to_numpy=True, show_progress_bar=False)[0]
        return vec.astype(float).tolist()


def format_pgvector(vector: Iterable[float]) -> str:
    return "[" + ",".join(f"{value:.6f}" for value in vector) + "]"
