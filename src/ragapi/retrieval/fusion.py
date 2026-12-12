"""Reciprocal rank fusion.

Vendored from invoice-hybrid-rag-mcp (commit 14cdbff, retrieval/fusion.py, MIT).
Changed: the scores are exposed too, because /search returns them.
"""


def rrf_scores(ranked_lists: list[list[str]], k: int = 60) -> dict[str, float]:
    """Fused score per id, in first-seen order. Ranks, not raw scores, are
    combined: dense similarity and BM25 scores are not on the same scale, so
    combining ranks is what makes fusion fair."""
    scores: dict[str, float] = {}
    for ranked in ranked_lists:
        for rank, doc_id in enumerate(ranked, start=1):
            scores[doc_id] = scores.get(doc_id, 0.0) + 1 / (k + rank)
    return scores


def reciprocal_rank_fusion(ranked_lists: list[list[str]], k: int = 60) -> list[str]:
    """Merges N ranked lists of chunk ids into one, best first. Ties keep
    first-seen order (Python's sort is stable)."""
    scores = rrf_scores(ranked_lists, k)
    return sorted(scores, key=scores.get, reverse=True)
