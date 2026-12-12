"""Logs the eval of every config in eval/configs/ to MLflow, one run per config.

    uv run python -m ragapi.eval.tracking --tracking-uri sqlite:///mlruns/mlflow.db

API: plain `mlflow.start_run` with `log_params`, `log_metrics`, `log_table` and
`log_text`. `mlflow.genai.evaluate` was tried first (plan section 5) and dropped:
with code-only scorers it needs no network, but on the sqlite store it ran out
of database connections while logging its per-row traces, and it was slow.
There is no LLM judge here.

Parameters come from an explicit allow-list (the retrieval config keys, the git
sha, and the sha256 of the corpus and the golden set), never from the settings
or the environment, because anyone signed in to GitHub can download the store.
The gate does not read anything written here (ADR-9).
"""

import argparse
import os
from pathlib import Path

from ..retrieval.index import RetrievalConfig
from .harness import add_common_args, run_config_file, write_results
from .report import per_query_table, render

EXPERIMENT = "retrieval-eval"
DEFAULT_URI = "sqlite:///mlruns/mlflow.db"
ALLOWED_PARAMS = frozenset({*RetrievalConfig.model_fields, "git_sha", "corpus_sha256", "golden_sha256"})
# Fixed values for MLflow's automatic tags, which would otherwise record the
# local user name and the script's absolute path.
RUN_TAGS = {"mlflow.user": "ragapi", "mlflow.source.name": "ragapi.eval.tracking"}


def git_sha() -> str:
    return os.environ.get("RAG_GIT_SHA") or os.environ.get("GITHUB_SHA") or "unknown"


def run_params(results: dict, sha: str) -> dict[str, str]:
    params = {
        **{k: str(v) for k, v in results["config"].items()},
        "git_sha": sha,
        "corpus_sha256": results["corpus_sha256"],
        "golden_sha256": results["golden_sha256"],
    }
    if set(params) != ALLOWED_PARAMS:
        raise ValueError(f"parameters outside the allow-list: {sorted(set(params) ^ ALLOWED_PARAMS)}")
    return params


def metric_items(results: dict) -> dict[str, float]:
    """Flat `<scope>/<metric>` names, e.g. `overall/recall`, `word_form/mrr`."""
    return {
        f"{scope}/{metric}": value for scope, values in results["metrics"].items() for metric, value in values.items()
    }


def per_query_columns(results: dict) -> dict[str, list]:
    rows = results["per_query"]
    columns = ["qid", "category", "gated", "query", "relevant", "retrieved", "recall", "hit_rate", "mrr", "precision"]
    return {c: [", ".join(r[c]) if isinstance(r[c], list) else r[c] for r in rows] for c in columns}


def _experiment_id(mlflow, tracking_uri: str) -> str:
    existing = mlflow.get_experiment_by_name(EXPERIMENT)
    if existing is not None:
        return existing.experiment_id
    artifact_location = None
    if tracking_uri.startswith("sqlite:///"):
        # Artifacts sit next to the database, so the whole store is one folder.
        artifact_location = (Path(tracking_uri.removeprefix("sqlite:///")).resolve().parent / "artifacts").as_uri()
    return mlflow.create_experiment(EXPERIMENT, artifact_location=artifact_location)


def log_results(mlflow, experiment_id: str, results: dict, sha: str) -> str:
    with mlflow.start_run(experiment_id=experiment_id, run_name=results["config_name"], tags=RUN_TAGS) as run:
        mlflow.log_params(run_params(results, sha))
        mlflow.log_metrics(metric_items(results))
        mlflow.log_table(per_query_columns(results), artifact_file="per_query.json")
        mlflow.log_text(render([results]) + "\n" + per_query_table(results) + "\n", "report.md")
        return run.info.run_id


def track(config_paths: list[Path], tracking_uri: str, out_dir: Path, corpus: Path, golden: Path) -> list[dict]:
    import mlflow  # eval dependency group only; never in the runtime image

    if tracking_uri.startswith("sqlite:///"):
        Path(tracking_uri.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)
    mlflow.set_tracking_uri(tracking_uri)
    experiment_id = _experiment_id(mlflow, tracking_uri)
    sha = git_sha()
    all_results = []
    for path in config_paths:
        results = run_config_file(path, corpus, golden)
        write_results(results, out_dir / f"{results['config_name']}.json")
        results["run_id"] = log_results(mlflow, experiment_id, results, sha)
        all_results.append(results)
        print(f"logged {results['config_name']}: run {results['run_id']}")
    return all_results


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Log the eval of each config to MLflow.")
    parser.add_argument("--tracking-uri", default=DEFAULT_URI)
    parser.add_argument("--configs-dir", type=Path, default=Path("eval/configs"))
    parser.add_argument("--out-dir", type=Path, default=Path("eval-out"))
    add_common_args(parser)
    args = parser.parse_args(argv)
    configs = sorted(args.configs_dir.glob("*.toml"))
    if not configs:
        raise SystemExit(f"no configs in {args.configs_dir}")
    all_results = track(configs, args.tracking_uri, args.out_dir, args.corpus, args.golden)
    report = args.out_dir / "report.md"
    report.write_text(render(all_results), encoding="utf-8", newline="\n")
    print(f"wrote {report}")


if __name__ == "__main__":
    main()
