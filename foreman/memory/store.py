from __future__ import annotations

import hashlib
import os
import threading
from typing import Any

# Chroma reads this at import time.
os.environ.setdefault("ANONYMIZED_TELEMETRY", "FALSE")

import chromadb
from chromadb.api.types import Documents, EmbeddingFunction, Embeddings, Space
from chromadb.utils.embedding_functions import register_embedding_function

from foreman.db.seed import load_records

_HASH_DISTANCE = 0.72
_ONNX_DISTANCE = 0.55
_lock = threading.Lock()


@register_embedding_function
class HashEmbedding(EmbeddingFunction[Documents]):
    """Lexical hashing embedder. No model download. Used in CI and mock evals."""

    def __init__(self, dim: int = 384) -> None:
        self.dim = dim

    def __call__(self, input: Documents) -> Embeddings:
        vectors: list[list[float]] = []
        for text in input:
            vec = [0.0] * self.dim
            for token in _tokens(text):
                digest = hashlib.sha256(token.encode()).digest()
                index = int.from_bytes(digest[:4], "little") % self.dim
                sign = 1.0 if digest[4] % 2 == 0 else -1.0
                vec[index] += sign
            norm = sum(value * value for value in vec) ** 0.5 or 1.0
            vectors.append([value / norm for value in vec])
        return vectors

    @staticmethod
    def name() -> str:
        return "foreman_hash"

    def default_space(self) -> Space:
        return "cosine"

    def supported_spaces(self) -> list[Space]:
        return ["cosine", "l2", "ip"]

    def max_tokens(self) -> int:
        return 256

    def get_config(self) -> dict[str, Any]:
        return {"dim": self.dim}

    @staticmethod
    def build_from_config(config: dict[str, Any]) -> HashEmbedding:
        return HashEmbedding(dim=int(config.get("dim", 384)))

    @staticmethod
    def validate_config(config: dict[str, Any]) -> None:
        return None


class MemoryStore:
    def __init__(self, path: str, backend: str) -> None:
        self.path = path
        self.backend = backend
        self.max_distance = _ONNX_DISTANCE if backend == "onnx" else _HASH_DISTANCE
        self.ef = _embedding(backend)
        if path in {"", ":memory:"}:
            self.client = chromadb.EphemeralClient()
        else:
            os.makedirs(path, exist_ok=True)
            self.client = chromadb.PersistentClient(path=path)
        self.incidents = None
        self.articles = None

    def ensure_seeded(self) -> None:
        with _lock:
            self._load()

    def search_incidents(self, text: str, k: int = 3) -> list[dict[str, Any]]:
        self.ensure_seeded()
        assert self.incidents is not None
        return _hits(self.incidents, text, k, self.max_distance)

    def search_articles(self, text: str, k: int = 3) -> list[dict[str, Any]]:
        self.ensure_seeded()
        assert self.articles is not None
        found = self.articles.query(query_texts=[text], n_results=k)
        hits: list[dict[str, Any]] = []
        ids = found["ids"][0]
        distances = found["distances"][0]
        metadatas = found["metadatas"][0]
        for item_id, distance, meta in zip(ids, distances, metadatas, strict=True):
            payload = dict(meta or {})
            payload["id"] = item_id
            payload["distance"] = round(float(distance), 4)
            hits.append(payload)
        return hits

    def _load(self) -> None:
        incidents = load_records("incidents.json")
        articles = load_records("kb.json")
        self.incidents = self._collection("incidents")
        self.articles = self._collection("articles")
        if self.incidents.count() != len(incidents):
            _replace(
                self.incidents,
                ids=[item["id"] for item in incidents],
                documents=[f"{item['title']}. {item['symptoms']}" for item in incidents],
                metadatas=[
                    {
                        "title": item["title"],
                        "component": item["component"],
                        "severity": item["severity"],
                        "resolution": item["resolution"],
                    }
                    for item in incidents
                ],
            )
        if self.articles.count() != len(articles):
            _replace(
                self.articles,
                ids=[item["id"] for item in articles],
                documents=[f"{item['title']}. {item['summary']}" for item in articles],
                metadatas=[
                    {"title": item["title"], "body": item["body"], "summary": item["summary"]}
                    for item in articles
                ],
            )

    def _collection(self, name: str):
        return self.client.get_or_create_collection(
            name=name,
            embedding_function=self.ef,
            metadata={"hnsw:space": "cosine"},
        )


_store: MemoryStore | None = None


def get_memory() -> MemoryStore:
    global _store
    if _store is None:
        from foreman.config import get_settings

        settings = get_settings()
        _store = MemoryStore(settings.chroma_path, settings.embedding_backend)
    return _store


def set_memory(store: MemoryStore | None) -> None:
    global _store
    _store = store


def _embedding(backend: str):
    if backend == "onnx":
        from chromadb.utils.embedding_functions import ONNXMiniLM_L6_V2

        return ONNXMiniLM_L6_V2()
    if backend == "hash":
        return HashEmbedding()
    raise ValueError(f"Unknown EMBEDDING_BACKEND {backend}")


_STOP = {
    "a",
    "an",
    "the",
    "to",
    "for",
    "of",
    "and",
    "or",
    "in",
    "on",
    "my",
    "your",
    "me",
    "i",
    "do",
    "how",
    "can",
    "is",
    "it",
    "with",
    "this",
    "that",
}


def _tokens(text: str) -> list[str]:
    cleaned = "".join(char if char.isalnum() else " " for char in text.lower())
    return [token for token in cleaned.split() if token and token not in _STOP]


def _replace(collection, ids: list[str], documents: list[str], metadatas: list[dict]) -> None:
    existing = collection.get()["ids"]
    if existing:
        collection.delete(ids=existing)
    collection.add(ids=ids, documents=documents, metadatas=metadatas)


def _hits(collection, text: str, k: int, max_distance: float) -> list[dict[str, Any]]:
    found = collection.query(query_texts=[text], n_results=k)
    hits: list[dict[str, Any]] = []
    for item_id, distance, meta in zip(
        found["ids"][0], found["distances"][0], found["metadatas"][0], strict=True
    ):
        if float(distance) > max_distance:
            continue
        payload = dict(meta or {})
        payload["id"] = item_id
        payload["distance"] = round(float(distance), 4)
        hits.append(payload)
    return hits
