"""A small, dependency-free text embedder for local vector search.

Words and character trigrams are hashed into a fixed number of dimensions and
the result is L2-normalised. It captures shared vocabulary rather than deep
meaning, but it runs offline, is deterministic, and can be swapped for a model
embedding later without changing the storage or query code.
"""

from __future__ import annotations

import hashlib
import math
import re

DIM = 128
TOKEN = re.compile(r"[a-z0-9_]+")
FLOAT32 = "FLOAT32"


def _grams(text: str) -> list[str]:
    grams: list[str] = []
    for token in TOKEN.findall(text.lower()):
        grams.append(token)
        padded = f"^{token}$"
        grams.extend(padded[i : i + 3] for i in range(len(padded) - 2))
    return grams


def embed(text: str, dim: int = DIM) -> list[float]:
    """Hash words and character trigrams into a normalised vector."""
    vector = [0.0] * dim
    for gram in _grams(text):
        digest = hashlib.blake2b(gram.encode("utf-8"), digest_size=8).digest()
        value = int.from_bytes(digest, "big")
        index = value % dim
        sign = 1.0 if (value >> 63) & 1 else -1.0
        vector[index] += sign
    norm = math.sqrt(sum(component * component for component in vector)) or 1.0
    return [component / norm for component in vector]
