"""BM25 keyword search.

Vendored from invoice-hybrid-rag-mcp (commit 14cdbff, retrieval/sparse_index.py, MIT).
Changed: the tokenizer is injectable, so the eval can run the whitespace
tokenizer as its negative control, and ties are broken by corpus order on purpose.
"""

import re
from collections.abc import Callable

from rank_bm25 import BM25Okapi

Tokenizer = Callable[[str], list[str]]


def tokenize(text: str) -> list[str]:
    """Word-boundary tokenizer: strips punctuation stuck to a word (the
    colon in 'INV-70481:') while keeping internal hyphens (so 'INV-70481'
    stays one token, not split into 'inv' and '70481')."""
    return re.findall(r"[a-z0-9]+(?:-[a-z0-9]+)*", text.lower())


def whitespace_tokenize(text: str) -> list[str]:
    """The bug the regex tokenizer fixed: 'inv-70481:' keeps its colon and
    never matches a query for 'INV-70481'. Kept only as the eval's negative control."""
    return text.lower().split()


TOKENIZERS: dict[str, Tokenizer] = {"regex": tokenize, "whitespace": whitespace_tokenize}


class SparseIndex:
    """BM25-backed sparse (keyword) search. No meaning involved: it only
    counts matching words between the query and each chunk."""

    def __init__(self, tokenizer: Tokenizer = tokenize):
        self.tokenizer = tokenizer
        self.chunks: list[dict] = []
        self.bm25: BM25Okapi | None = None

    def add(self, chunks: list[dict]) -> None:
        self.chunks.extend(chunks)
        self.bm25 = BM25Okapi([self.tokenizer(c["text"]) for c in self.chunks])

    def search(self, query: str, n: int = 10) -> list[str]:
        if self.bm25 is None:
            return []
        scores = self.bm25.get_scores(self.tokenizer(query))
        # Stable sort on the score alone: equal scores keep corpus order on every OS.
        order = sorted(range(len(self.chunks)), key=lambda i: scores[i], reverse=True)
        return [self.chunks[i]["id"] for i in order[:n]]
