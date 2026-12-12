"""Runs the golden set through a search function and writes eval-results.json.

    uv run python -m ragapi.eval.harness --config eval/configs/default.toml --out eval-results.json

`evaluate` takes any search function, so the same code scores the in-process
retriever here and the deployed pods' /search in the parity check.
"""

import argparse
import hashlib
import json
from collections.abc import Callable
from pathlib import Path

from ..retrieval.index import RetrievalConfig, build_retriever, corpus_chunks, load_config, load_corpus
from .metrics import METRICS, bootstrap_interval, mean_metrics, score_query

K = 3
DEFAULT_CORPUS = Path("data/invoices.json")
DEFAULT_GOLDEN = Path("eval/golden.jsonl")

SearchFn = Callable[[str, int], list[str]]


def load_golden(path: Path) -> list[dict]:
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    if not rows:
        raise ValueError(f"{path} has no queries")
    return rows


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def evaluate(search: SearchFn, golden: list[dict], k: int = K) -> dict:
    """Per-query rows and the metrics: `overall` is the gated categories only;
    every category, gated or not, is also reported on its own."""
    per_query = []
    for q in golden:
        retrieved = search(q["query"], k)
        per_query.append(
            {
                "qid": q["qid"],
                "category": q["category"],
                "gated": q["gated"],
                "query": q["query"],
                "relevant": q["relevant_ids"],
                "retrieved": retrieved,
                **score_query(retrieved, set(q["relevant_ids"]), k),
            }
        )
    gated = [r for r in per_query if r["gated"]]
    categories = sorted({r["category"] for r in per_query})
    metrics = {"overall": mean_metrics(gated)}
    for cat in categories:
        metrics[cat] = mean_metrics([r for r in per_query if r["category"] == cat])
    intervals = {
        scope: {m: list(bootstrap_interval([r[m] for r in rows])) for m in METRICS}
        for scope, rows in [("overall", gated)]
        + [(c, [r for r in per_query if r["category"] == c]) for c in categories]
    }
    return {
        "k": k,
        "metrics": metrics,
        "intervals": intervals,
        "gated_scopes": ["overall"] + sorted({r["category"] for r in gated}),
        "per_query": per_query,
    }


def run(
    config: RetrievalConfig, corpus: Path = DEFAULT_CORPUS, golden: Path = DEFAULT_GOLDEN, config_name: str = "default"
) -> dict:
    retriever = build_retriever(config, corpus_chunks(load_corpus(corpus)))
    results = evaluate(lambda query, k: [h["id"] for h in retriever.search(query, n=k)], load_golden(golden))
    return {
        "config_name": config_name,
        "config": config.model_dump(),
        "config_hash": config.config_hash(),
        "corpus_sha256": sha256_file(corpus),
        "golden_sha256": sha256_file(golden),
        **results,
    }


def run_config_file(config_path: Path, corpus: Path = DEFAULT_CORPUS, golden: Path = DEFAULT_GOLDEN) -> dict:
    return run(load_config(config_path), corpus, golden, config_name=config_path.stem)


def write_results(results: dict, out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(results, indent=2, sort_keys=True) + "\n")


def add_common_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS)
    parser.add_argument("--golden", type=Path, default=DEFAULT_GOLDEN)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Run the retrieval eval for one config.")
    parser.add_argument("--config", type=Path, default=Path("eval/configs/default.toml"))
    parser.add_argument("--out", type=Path, default=Path("eval-results.json"))
    add_common_args(parser)
    args = parser.parse_args(argv)
    results = run_config_file(args.config, args.corpus, args.golden)
    write_results(results, args.out)
    print(json.dumps(results["metrics"]["overall"], sort_keys=True))


if __name__ == "__main__":
    main()
