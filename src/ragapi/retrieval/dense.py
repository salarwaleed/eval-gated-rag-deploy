"""In-memory dense (meaning) search over embedded chunks."""

import numpy as np

from .embedders import Embedder

# Similarities are rounded before ranking so that a last-bit difference in the
# dot product (BLAS sums in a CPU-specific order) cannot reorder two chunks
# differently on amd64 and arm64. Equal rounded scores keep corpus order.
_SCORE_DECIMALS = 9


class DenseIndex:
    def __init__(self, embedder: Embedder):
        self.embedder = embedder
        self.ids: list[str] = []
        self.matrix: np.ndarray | None = None

    def add(self, chunks: list[dict]) -> None:
        vectors = self.embedder.embed([c["text"] for c in chunks])
        self.ids.extend(c["id"] for c in chunks)
        self.matrix = vectors if self.matrix is None else np.vstack([self.matrix, vectors])

    def search(self, query: str, n: int = 10) -> list[str]:
        if self.matrix is None or not self.ids:
            return []
        scores = np.round(self.matrix @ self.embedder.embed([query])[0], _SCORE_DECIMALS)
        order = np.argsort(-scores, kind="stable")
        return [self.ids[i] for i in order[:n]]
