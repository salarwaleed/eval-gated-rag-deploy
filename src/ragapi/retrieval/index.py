"""Retrieval config, corpus loading and retriever construction.

One `RetrievalConfig` is used by the service (from RAG_RETRIEVAL__* env vars)
and by the eval (from eval/configs/*.toml), so the thing deployed and the
thing gated are built by the same function.
"""

import hashlib
import json
import tomllib
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ..chunker import invoice_to_chunks
from ..schema import Invoice
from .dense import DenseIndex
from .embedders import HashedNgramEmbedder
from .hybrid import HybridRetriever, Ranker
from .sparse import TOKENIZERS, SparseIndex


class RetrievalConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    mode: Literal["hybrid", "bm25", "dense"] = "hybrid"
    tokenizer: Literal["regex", "whitespace"] = "regex"
    embed_dim: int = Field(default=1024, ge=16, le=65536)
    ngram_min: int = Field(default=3, ge=1, le=10)
    ngram_max: int = Field(default=5, ge=1, le=10)
    candidates: int = Field(default=10, ge=1, le=100)
    rrf_k: int = Field(default=60, ge=0, le=1000)

    def config_hash(self) -> str:
        """sha256 of the canonical JSON of every field; /version and MLflow report it."""
        canonical = json.dumps(self.model_dump(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def load_config(path: Path) -> RetrievalConfig:
    with path.open("rb") as f:
        return RetrievalConfig.model_validate(tomllib.load(f).get("retrieval", {}))


def load_corpus(path: Path) -> list[Invoice]:
    data = json.loads(path.read_text(encoding="utf-8"))
    invoices = [Invoice.model_validate(row) for row in data["invoices"]]
    ids = [inv.id for inv in invoices]
    if len(set(ids)) != len(ids):
        raise ValueError(f"duplicate invoice ids in {path}")
    return invoices


def corpus_chunks(invoices: list[Invoice]) -> list[dict]:
    return [chunk for inv in invoices for chunk in invoice_to_chunks(inv)]


def build_retriever(config: RetrievalConfig, chunks: list[dict]) -> HybridRetriever:
    # Dense first, then sparse, as in the source repo: on an exact tie in the
    # fused score, the earlier list's id wins.
    rankers: list[Ranker] = []
    if config.mode in ("hybrid", "dense"):
        dense = DenseIndex(HashedNgramEmbedder(config.embed_dim, config.ngram_min, config.ngram_max))
        dense.add(chunks)
        rankers.append(dense)
    if config.mode in ("hybrid", "bm25"):
        sparse = SparseIndex(TOKENIZERS[config.tokenizer])
        sparse.add(chunks)
        rankers.append(sparse)
    lookup = {c["id"]: c["text"] for c in chunks}
    return HybridRetriever(rankers, lookup, candidates=config.candidates, rrf_k=config.rrf_k)
