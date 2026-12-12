"""Markdown report of one or more results files: summary tables and the per-query table.

uv run python -m ragapi.eval.report eval-results*.json --out eval-report.md
"""

import argparse
import json
from pathlib import Path

from .metrics import METRICS


def _f(v: float) -> str:
    return f"{v:.3f}"


def summary_table(results_list: list[dict]) -> str:
    """One row per config and scope, with the 95% bootstrap interval of recall."""
    lines = [
        "| config | scope | gated | " + " | ".join(METRICS) + " | recall 95% CI |",
        "|---|---|---|" + "---|" * len(METRICS) + "---|",
    ]
    for res in results_list:
        gated = set(res["gated_scopes"])
        for scope, values in res["metrics"].items():
            low, high = res["intervals"][scope]["recall"]
            lines.append(
                f"| {res['config_name']} | {scope} | {'yes' if scope in gated else 'no'} | "
                + " | ".join(_f(values[m]) for m in METRICS)
                + f" | {_f(low)} to {_f(high)} |"
            )
    return "\n".join(lines)


def per_query_table(results: dict) -> str:
    lines = [
        "| qid | query | relevant | retrieved (top k, in order) | recall | hit | rr | precision |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in results["per_query"]:
        lines.append(
            f"| {r['qid']} | {r['query'].replace('|', '/')} | {', '.join(r['relevant'])} | "
            f"{', '.join(r['retrieved'])} | {_f(r['recall'])} | {_f(r['hit_rate'])} | {_f(r['mrr'])} | "
            f"{_f(r['precision'])} |"
        )
    return "\n".join(lines)


def render(results_list: list[dict], per_query: bool = False) -> str:
    parts = [
        "## Retrieval eval",
        "",
        f"k = {results_list[0]['k']}. `overall` is the gated categories only; paraphrase is reported, not gated.",
        "",
        summary_table(results_list),
    ]
    if per_query:
        for res in results_list:
            parts += ["", f"### Per query: {res['config_name']}", "", per_query_table(res)]
    return "\n".join(parts) + "\n"


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Render eval results as markdown.")
    parser.add_argument("results", type=Path, nargs="+")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--per-query", action="store_true")
    args = parser.parse_args(argv)
    text = render([json.loads(p.read_text(encoding="utf-8")) for p in args.results], args.per_query)
    if args.out:
        args.out.write_text(text, encoding="utf-8", newline="\n")
    else:
        print(text, end="")


if __name__ == "__main__":
    main()
