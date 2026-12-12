"""Fuses one or more rankers by reciprocal rank.

Vendored from invoice-hybrid-rag-mcp (commit 14cdbff, retrieval/hybrid.py, MIT).
Changed: takes a list of rankers instead of exactly one dense and one sparse,
so the bm25-only and dense-only eval configs run through the same code; and
each result carries its fused score.
"""

from typing import Protocol

from .fusion import rrf_scores


class Ranker(Protocol):
    def search(self, query: str, n: int = 10) -> list[str]: ...


class HybridRetriever:
    def __init__(self, rankers: list[Ranker], chunk_lookup: dict[str, str], candidates: int = 10, rrf_k: int = 60):
        if not rankers:
            raise ValueError("need at least one ranker")
        self.rankers = rankers
        self.chunk_lookup = chunk_lookup
        self.candidates = candidates
        self.rrf_k = rrf_k

    def search(self, query: str, n: int = 5) -> list[dict]:
        scores = rrf_scores([r.search(query, n=self.candidates) for r in self.rankers], self.rrf_k)
        # An id the lookup doesn't know is skipped rather than raising.
        merged = [cid for cid in sorted(scores, key=scores.get, reverse=True) if cid in self.chunk_lookup]
        return [{"id": cid, "text": self.chunk_lookup[cid], "score": scores[cid]} for cid in merged[:n]]
