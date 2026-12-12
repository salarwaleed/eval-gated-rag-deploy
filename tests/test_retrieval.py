"""Ported from invoice-hybrid-rag-mcp tests/test_retrieval.py (commit 14cdbff),
plus tests for the dense index, the embedder and the retriever builder."""

import numpy as np
import pytest
from rank_bm25 import BM25Okapi

from ragapi.chunker import invoice_to_chunks
from ragapi.retrieval.dense import DenseIndex
from ragapi.retrieval.embedders import HashedNgramEmbedder
from ragapi.retrieval.hybrid import HybridRetriever
from ragapi.retrieval.index import RetrievalConfig, build_retriever, load_config, load_corpus
from ragapi.retrieval.sparse import SparseIndex, tokenize, whitespace_tokenize
from ragapi.schema import Invoice, LineItem

from .conftest import ROOT


def _invoice(inv_id: str, items: list[str]) -> Invoice:
    return Invoice(
        id=inv_id,
        invoice_number=inv_id,
        date="2026-06-18",
        bill_to="Fictional Contracting Co",
        line_items=[LineItem(description=d, quantity=1, unit_price=1.0, total=1.0) for d in items],
        subtotal=1.0,
        tax=0.1,
        total_due=1.1,
    )


CHUNKS = (
    invoice_to_chunks(_invoice("INV-59027", ["Copper wiring (50m)", "Junction boxes"]))
    + invoice_to_chunks(_invoice("INV-70481", ["Safety helmets", "First aid kits"]))
    + invoice_to_chunks(_invoice("INV-48213", ["Steel brackets (10cm)", "Delivery fee"]))
)
TARGET = "INV-70481_"


class TestTokenizer:
    def test_strips_trailing_punctuation_but_keeps_internal_hyphens(self):
        # The bug this tokenizer fixed: "inv-70481:" must match a query for "INV-70481".
        assert tokenize("Invoice INV-70481: total.") == ["invoice", "inv-70481", "total"]

    def test_empty_text(self):
        assert tokenize("") == []

    def test_whitespace_tokenizer_keeps_the_punctuation(self):
        assert whitespace_tokenize("Invoice INV-70481: total.") == ["invoice", "inv-70481:", "total."]


class TestSparseIndex:
    @pytest.fixture
    def index(self):
        index = SparseIndex()
        index.add(CHUNKS)
        return index

    def test_exact_invoice_code_ranks_that_invoice_first(self, index):
        assert set(index.search("invoice INV-70481", n=3)) == {f"{TARGET}header", f"{TARGET}item0", f"{TARGET}item1"}

    def test_keyword_match_on_line_item(self, index):
        assert index.search("junction boxes", n=1) == ["INV-59027_item1"]

    def test_n_limits_results(self, index):
        assert len(index.search("invoice", n=2)) == 2

    def test_empty_index_returns_nothing(self):
        assert SparseIndex().search("anything") == []


class TestTokenizerFixBeforeAfter:
    """The exact-match bug offline: the same BM25 scoring with each tokenizer."""

    QUERY = "invoice INV-70481"

    def _scores(self, tok) -> dict[str, float]:
        bm25 = BM25Okapi([tok(c["text"]) for c in CHUNKS])
        return dict(zip((c["id"] for c in CHUNKS), bm25.get_scores(tok(self.QUERY)), strict=True))

    def test_whitespace_tokenizer_cannot_tell_the_invoices_apart(self):
        scores = self._scores(whitespace_tokenize)
        assert scores[f"{TARGET}header"] == pytest.approx(scores["INV-59027_header"])
        target = [s for cid, s in scores.items() if cid.startswith(TARGET)]
        others = [s for cid, s in scores.items() if not cid.startswith(TARGET)]
        assert min(target) <= max(others)

    def test_regex_tokenizer_scores_every_inv_70481_chunk_above_the_rest(self):
        scores = self._scores(tokenize)
        target = [s for cid, s in scores.items() if cid.startswith(TARGET)]
        others = [s for cid, s in scores.items() if not cid.startswith(TARGET)]
        assert min(target) > max(others)


class _FixedRanker:
    """Stands in for a real index so the fusion wiring is tested on its own."""

    def __init__(self, ids: list[str]):
        self.ids = ids

    def search(self, query: str, n: int = 10) -> list[str]:
        return self.ids[:n]


class TestHybridRetriever:
    def test_fuses_rankers_and_returns_text_and_score(self):
        lookup = {c["id"]: c["text"] for c in CHUNKS}
        sparse = SparseIndex()
        sparse.add(CHUNKS)
        dense = _FixedRanker([f"{TARGET}item0", f"{TARGET}item1", "INV-59027_item0"])
        results = HybridRetriever([dense, sparse], lookup).search("helmets", n=2)
        assert results[0]["id"] == f"{TARGET}item0"
        assert results[0]["text"] == lookup[f"{TARGET}item0"]
        assert results[0]["score"] == pytest.approx(2 / 61)
        assert len(results) == 2

    def test_order_comes_from_fusion_not_from_either_ranker(self):
        lookup = {"a": "A", "b": "B", "c": "C"}
        retriever = HybridRetriever([_FixedRanker(["a", "c"]), _FixedRanker(["b", "c"])], lookup)
        assert [r["id"] for r in retriever.search("q", n=3)] == ["c", "a", "b"]

    def test_unknown_ids_are_skipped_and_n_still_filled(self):
        lookup = {"a": "A", "b": "B", "c": "C"}
        retriever = HybridRetriever([_FixedRanker(["stale", "a", "c"]), _FixedRanker(["b", "c"])], lookup)
        assert {r["id"] for r in retriever.search("q", n=3)} == {"a", "b", "c"}

    def test_needs_a_ranker(self):
        with pytest.raises(ValueError):
            HybridRetriever([], {})


class TestChunker:
    def test_one_header_chunk_plus_one_per_line_item(self):
        chunks = invoice_to_chunks(_invoice("INV-1", ["A", "B", "C"]))
        assert [c["id"] for c in chunks] == ["INV-1_header", "INV-1_item0", "INV-1_item1", "INV-1_item2"]
        assert "total due $1.1" in chunks[0]["text"]
        assert "Line item on invoice INV-1: B" in chunks[2]["text"]

    def test_invoice_without_line_items(self):
        assert [c["id"] for c in invoice_to_chunks(Invoice(id="INV-2"))] == ["INV-2_header"]


class TestEmbedder:
    def test_same_vector_on_repeat_and_across_instances(self):
        a = HashedNgramEmbedder().embed(["Safety helmets"])
        b = HashedNgramEmbedder().embed(["Safety helmets"])
        assert np.array_equal(a, b)
        assert np.array_equal(a, HashedNgramEmbedder().embed(["Safety helmets"]))

    def test_bucket_positions_are_fixed(self):
        # crc32, not hash(): these buckets are the same on every OS, CPU and process.
        vec = HashedNgramEmbedder(dim=1024, ngram_min=3, ngram_max=3).embed(["abc"])[0]
        assert [int(i) for i in np.flatnonzero(vec)] == sorted(
            {_crc_bucket(" ab"), _crc_bucket("abc"), _crc_bucket("bc ")}
        )

    def test_rows_are_unit_length_and_empty_text_is_zero(self):
        vecs = HashedNgramEmbedder().embed(["Junction boxes", ""])
        assert np.linalg.norm(vecs[0]) == pytest.approx(1.0)
        assert not vecs[1].any()

    def test_case_and_spacing_do_not_matter(self):
        e = HashedNgramEmbedder()
        assert np.array_equal(e.embed(["Junction  Boxes"]), e.embed(["junction boxes"]))

    def test_no_texts_gives_an_empty_matrix(self):
        assert HashedNgramEmbedder(dim=8).embed([]).shape == (0, 8)

    def test_rejects_bad_parameters(self):
        with pytest.raises(ValueError):
            HashedNgramEmbedder(ngram_min=4, ngram_max=3)


def _crc_bucket(gram: str, dim: int = 1024) -> int:
    import zlib

    return zlib.crc32(gram.encode()) % dim


class TestDenseIndex:
    def test_one_letter_typo_still_finds_the_item(self):
        dense = DenseIndex(HashedNgramEmbedder())
        dense.add(CHUNKS)
        assert dense.search("juncton boxes", n=1) == ["INV-59027_item1"]

    def test_empty_index_returns_nothing(self):
        assert DenseIndex(HashedNgramEmbedder()).search("anything") == []


class TestIndexBuilding:
    def test_default_toml_is_the_service_default(self):
        # The gated config and the deployed config must be the same config.
        assert load_config(ROOT / "eval" / "configs" / "default.toml") == RetrievalConfig()

    def test_negative_control_differs_only_in_the_tokenizer(self):
        regressed = load_config(ROOT / "eval" / "configs" / "regressed-tokenizer.toml")
        assert regressed == RetrievalConfig(tokenizer="whitespace")

    def test_unknown_config_key_is_rejected(self, tmp_path):
        path = tmp_path / "bad.toml"
        path.write_text('[retrieval]\nmode = "hybrid"\ntop_secret = 1\n', encoding="utf-8")
        with pytest.raises(ValueError):
            load_config(path)

    def test_config_hash_is_stable_and_tracks_changes(self):
        assert RetrievalConfig().config_hash() == RetrievalConfig().config_hash()
        assert RetrievalConfig().config_hash() != RetrievalConfig(rrf_k=10).config_hash()

    @pytest.mark.parametrize(("mode", "rankers"), [("hybrid", 2), ("bm25", 1), ("dense", 1)])
    def test_mode_picks_the_rankers(self, mode, rankers):
        assert len(build_retriever(RetrievalConfig(mode=mode), CHUNKS).rankers) == rankers

    def test_duplicate_invoice_ids_are_rejected(self, tmp_path):
        path = tmp_path / "dup.json"
        path.write_text('{"invoices": [{"id": "A"}, {"id": "A"}]}', encoding="utf-8")
        with pytest.raises(ValueError, match="duplicate"):
            load_corpus(path)
