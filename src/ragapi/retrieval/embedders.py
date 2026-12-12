"""Embedders behind one small protocol.

The offline embedder hashes character n-grams into a fixed-size vector. It
needs no model file and no network, and it gives the same vector on every OS
and CPU: `zlib.crc32` is a fixed function, unlike `hash()`, which is salted
per process. It catches spelling variants (plural, hyphen, one-letter typo)
that a word tokenizer misses; it cannot match a true paraphrase.
"""

import zlib
from typing import Protocol

import numpy as np


class Embedder(Protocol):
    def embed(self, texts: list[str]) -> np.ndarray:
        """One L2-normalised row per text."""
        ...


class HashedNgramEmbedder:
    def __init__(self, dim: int = 1024, ngram_min: int = 3, ngram_max: int = 5):
        if dim < 1 or not 1 <= ngram_min <= ngram_max:
            raise ValueError("need dim >= 1 and 1 <= ngram_min <= ngram_max")
        self.dim = dim
        self.ngram_min = ngram_min
        self.ngram_max = ngram_max

    def _vector(self, text: str) -> np.ndarray:
        vec = np.zeros(self.dim, dtype=np.float64)
        padded = f" {' '.join(text.lower().split())} "
        for n in range(self.ngram_min, self.ngram_max + 1):
            for i in range(len(padded) - n + 1):
                vec[zlib.crc32(padded[i : i + n].encode("utf-8")) % self.dim] += 1.0
        norm = np.linalg.norm(vec)
        return vec / norm if norm else vec

    def embed(self, texts: list[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, self.dim), dtype=np.float64)
        return np.vstack([self._vector(t) for t in texts])
