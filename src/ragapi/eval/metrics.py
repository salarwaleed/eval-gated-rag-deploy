"""Retrieval metrics at a cut-off k, per query and averaged.

`precision_recall` is vendored from invoice-hybrid-rag-mcp (commit 14cdbff,
evals/retrieval_metrics.py, MIT), unchanged.
"""

import numpy as np

METRICS = ("recall", "hit_rate", "mrr", "precision")
BOOTSTRAP_RESAMPLES = 1000
BOOTSTRAP_SEED = 7


def precision_recall(retrieved_ids: list[str], relevant_ids: set[str]) -> tuple[float, float]:
    retrieved_set = set(retrieved_ids)
    correct = retrieved_set & relevant_ids

    precision = len(correct) / len(retrieved_set) if retrieved_set else 0.0
    recall = len(correct) / len(relevant_ids) if relevant_ids else 0.0
    return precision, recall


def reciprocal_rank(retrieved_ids: list[str], relevant_ids: set[str]) -> float:
    for rank, cid in enumerate(retrieved_ids, start=1):
        if cid in relevant_ids:
            return 1 / rank
    return 0.0


def score_query(retrieved_ids: list[str], relevant_ids: set[str], k: int) -> dict[str, float]:
    top = retrieved_ids[:k]
    precision, recall = precision_recall(top, relevant_ids)
    rr = reciprocal_rank(top, relevant_ids)
    return {"recall": recall, "hit_rate": 1.0 if rr > 0 else 0.0, "mrr": rr, "precision": precision}


def mean_metrics(rows: list[dict]) -> dict[str, float]:
    """Mean of each metric over the rows; 0.0 for no rows. Rounded to 6 places so
    the numbers compared across machines are the same text everywhere."""
    if not rows:
        return dict.fromkeys(METRICS, 0.0)
    return {m: round(sum(r[m] for r in rows) / len(rows), 6) for m in METRICS}


def bootstrap_interval(
    values: list[float], seed: int = BOOTSTRAP_SEED, resamples: int = BOOTSTRAP_RESAMPLES
) -> tuple[float, float]:
    """95% percentile interval of the mean, resampling queries with a seeded
    generator (numpy's PCG64 gives the same stream on every platform)."""
    if not values:
        return (0.0, 0.0)
    data = np.asarray(values, dtype=np.float64)
    rng = np.random.default_rng(seed)
    means = data[rng.integers(0, len(data), size=(resamples, len(data)))].mean(axis=1)
    low, high = np.percentile(means, [2.5, 97.5])
    return (round(float(low), 4), round(float(high), 4))
