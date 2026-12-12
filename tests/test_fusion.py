"""Ported from invoice-hybrid-rag-mcp tests/test_fusion.py (commit 14cdbff)."""

from ragapi.retrieval.fusion import reciprocal_rank_fusion, rrf_scores


def test_worked_example():
    # dense: a, b, c   sparse: b, d
    # a = 1/61 = 0.016393; b = 1/62 + 1/61 = 0.032522 (in both lists, first)
    # d = 1/62 = 0.016129; c = 1/63 = 0.015873
    assert reciprocal_rank_fusion([["a", "b", "c"], ["b", "d"]]) == ["b", "a", "d", "c"]


def test_agreement_beats_a_single_top_rank():
    assert reciprocal_rank_fusion([["x", "y"], ["z", "y"]])[0] == "y"


def test_k_controls_how_much_top_ranks_dominate():
    lists = [["x", "a", "y"], ["z", "b", "y"]]
    assert reciprocal_rank_fusion(lists)[0] == "y"  # x = 1/61, y = 2/63
    assert reciprocal_rank_fusion(lists, k=0)[0] == "x"  # x = 1, y = 2/3


def test_empty_inputs():
    assert reciprocal_rank_fusion([]) == []
    assert reciprocal_rank_fusion([[], []]) == []


def test_single_list_keeps_its_order():
    assert reciprocal_rank_fusion([["c", "a", "b"]]) == ["c", "a", "b"]


def test_scores_are_exposed():
    assert rrf_scores([["a"], ["a"]], k=0) == {"a": 2.0}
