"""Text embedders for vector search, chosen by LOOM_EMBEDDER.

Backends:
- `hash` (default): dependency-free hashed words + char trigrams, offline and
  deterministic. 128 dimensions by default (`LOOM_EMBED_DIM` to change).
- `local`: a sentence-transformers model on this machine (extra:
  `loom-context-graph[local]`). Quality depends on the model
  (`LOOM_EMBED_MODEL`, default `all-MiniLM-L6-v2`).
- `api`: an OpenAI-compatible embeddings endpoint over HTTPS (stdlib only).
  Needs `LOOM_EMBED_API_KEY` (or `OPENAI_API_KEY`) and `LOOM_EMBED_MODEL`.

The module-level `embed()` keeps the historical hashed behaviour so existing
stores and callers are unaffected unless a backend is configured.
`embed_text()` is the backend-aware entry point used by storage/retrieval.
The store's vector indexes are created with `active_dim()` dimensions —
create the store (or run `loom reembed` on a fresh one) with the same
backend/dim you search with.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import urllib.request
from functools import lru_cache

DEFAULT_DIM = 128
DIM = DEFAULT_DIM  # historical name, kept for existing callers/stores
TOKEN = re.compile(r"[a-z0-9_]+")
FLOAT32 = "FLOAT32"


def _grams(text: str) -> list[str]:
    grams: list[str] = []
    for token in TOKEN.findall(text.lower()):
        grams.append(token)
        padded = f"^{token}$"
        grams.extend(padded[i : i + 3] for i in range(len(padded) - 2))
    return grams


def _normalize(vector: list[float]) -> list[float]:
    norm = math.sqrt(sum(c * c for c in vector)) or 1.0
    return [c / norm for c in vector]


def embed(text: str, dim: int = DEFAULT_DIM) -> list[float]:
    """Hash words and character trigrams into a normalised vector (legacy)."""
    vector = [0.0] * dim
    for gram in _grams(text):
        value = int.from_bytes(hashlib.blake2b(gram.encode("utf-8"), digest_size=8).digest(), "big")
        index = value % dim
        sign = 1.0 if (value >> 63) & 1 else -1.0
        vector[index] += sign
    return _normalize(vector)


def _env_dim(default: int = DEFAULT_DIM) -> int:
    raw = os.environ.get("LOOM_EMBED_DIM")
    if not raw:
        return default
    dim = int(raw)
    if dim < 8:
        raise ValueError(f"LOOM_EMBED_DIM must be >= 8, got {dim}")
    return dim


class HashEmbedder:
    name = "hash"

    def __init__(self, dim: int | None = None):
        self.dim = dim or _env_dim()

    def embed(self, text: str) -> list[float]:
        return embed(text, self.dim)


class LocalEmbedder:
    """sentence-transformers model, loaded lazily on first use."""

    name = "local"

    def __init__(self, model: str | None = None):
        self.model_name = model or os.environ.get("LOOM_EMBED_MODEL", "all-MiniLM-L6-v2")
        self._model = None
        self._dim: int | None = _env_dim(None) if os.environ.get("LOOM_EMBED_DIM") else None

    def _load(self):
        if self._model is None:
            try:
                from sentence_transformers import SentenceTransformer
            except ImportError as exc:
                raise RuntimeError(
                    "local embedder needs sentence-transformers: pip install loom-context-graph[local]"
                ) from exc
            self._model = SentenceTransformer(self.model_name)
        return self._model

    @property
    def dim(self) -> int:
        if self._dim is None:
            self._dim = int(self._load().get_sentence_embedding_dimension())
        return self._dim

    def embed(self, text: str) -> list[float]:
        vector = self._load().encode(text, normalize_embeddings=True)
        return [float(c) for c in vector]


class ApiEmbedder:
    """OpenAI-compatible /v1/embeddings endpoint (stdlib HTTPS)."""

    name = "api"

    def __init__(self, model: str | None = None, dim: int | None = None):
        self.model_name = model or os.environ.get("LOOM_EMBED_MODEL", "text-embedding-3-small")
        self._dim = dim or _env_dim(1536)

    @property
    def dim(self) -> int:
        return self._dim

    def embed(self, text: str) -> list[float]:
        key = os.environ.get("LOOM_EMBED_API_KEY") or os.environ.get("OPENAI_API_KEY")
        if not key:
            raise RuntimeError("api embedder needs LOOM_EMBED_API_KEY or OPENAI_API_KEY")
        base = os.environ.get("LOOM_EMBED_BASE_URL", "https://api.openai.com/v1").rstrip("/")
        payload = json.dumps({"model": self.model_name, "input": text}).encode("utf-8")
        request = urllib.request.Request(
            f"{base}/embeddings", data=payload, method="POST",
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"},
        )
        with urllib.request.urlopen(request, timeout=30) as response:
            data = json.loads(response.read().decode("utf-8"))
        vector = [float(c) for c in data["data"][0]["embedding"]]
        return _normalize(vector)


_BACKENDS = {"hash": HashEmbedder, "local": LocalEmbedder, "api": ApiEmbedder}


@lru_cache(maxsize=8)
def get_embedder(name: str | None = None, dim: int | None = None):
    """Return the configured embedder (cached per process)."""
    backend = (name or os.environ.get("LOOM_EMBEDDER", "hash")).lower()
    if backend not in _BACKENDS:
        raise ValueError(f"unknown embedder {backend!r}; choices: {', '.join(_BACKENDS)}")
    cls = _BACKENDS[backend]
    return cls(dim=dim) if cls is HashEmbedder or cls is ApiEmbedder else cls()


def active_dim() -> int:
    """Vector dimension the configured backend produces (for schema/indexes)."""
    return int(get_embedder().dim)


def embed_text(text: str, embedder=None) -> list[float]:
    """Backend-aware embedding used by storage and retrieval code."""
    return (embedder or get_embedder()).embed(text)


def vector_call(dim: int) -> str:
    """Cypher snippet fragment, e.g. `vector($embedding, 128, FLOAT32)`."""
    return f"vector($embedding, {int(dim)}, FLOAT32)"
