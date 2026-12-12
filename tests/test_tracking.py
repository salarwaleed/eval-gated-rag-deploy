"""MLflow tracking (M3): four runs in a fresh sqlite store, logged numbers equal
the results files (ADR-9), parameters exactly the allow-list, no canary key."""

import json
import sqlite3

import pytest

mlflow = pytest.importorskip("mlflow")

from ragapi.eval import tracking  # noqa: E402

from .conftest import CORPUS, GOLDEN, ROOT  # noqa: E402

CANARY = "canary-mlflow-3c9d0a"
CONFIG_NAMES = ["bm25-only", "default", "dense-only", "regressed-tokenizer"]


@pytest.fixture(scope="module")
def store(tmp_path_factory):
    root = tmp_path_factory.mktemp("mlruns")
    uri = f"sqlite:///{(root / 'mlflow.db').as_posix()}"
    mp = pytest.MonkeyPatch()
    # A key in the environment must not reach the store.
    mp.setenv("RAG_API_KEY", CANARY)
    mp.setenv("RAG_GIT_SHA", "0123abc")
    mp.setenv("MLFLOW_DISABLE_AGENT_HINT", "1")
    try:
        results = tracking.track(sorted((ROOT / "eval" / "configs").glob("*.toml")), uri, root / "out", CORPUS, GOLDEN)
    finally:
        mp.undo()
    mlflow.set_tracking_uri(uri)
    yield {"root": root, "uri": uri, "results": {r["config_name"]: r for r in results}}


def test_four_runs_land_in_the_fresh_store(store):
    with sqlite3.connect(store["root"] / "mlflow.db") as conn:
        names = sorted(r[0] for r in conn.execute("SELECT name FROM runs WHERE status = 'FINISHED'"))
    assert names == CONFIG_NAMES


def test_logged_metrics_equal_the_results_files(store):
    client = mlflow.tracking.MlflowClient()
    for name, results in store["results"].items():
        logged = client.get_run(results["run_id"]).data.metrics
        on_disk = json.loads((store["root"] / "out" / f"{name}.json").read_text(encoding="utf-8"))
        assert logged == tracking.metric_items(on_disk)
        assert len(logged) == 4 * 6  # four metrics; overall, four gated categories, paraphrase


def test_params_are_exactly_the_allow_list(store):
    client = mlflow.tracking.MlflowClient()
    for results in store["results"].values():
        params = client.get_run(results["run_id"]).data.params
        assert set(params) == tracking.ALLOWED_PARAMS
        assert params["git_sha"] == "0123abc"
        assert params["corpus_sha256"] == results["corpus_sha256"]


def test_artifacts_are_logged(store):
    client = mlflow.tracking.MlflowClient()
    run_id = store["results"]["default"]["run_id"]
    assert {a.path for a in client.list_artifacts(run_id)} == {"per_query.json", "report.md"}
    report = mlflow.artifacts.load_text(f"runs:/{run_id}/report.md")
    assert "| default | overall | yes |" in report and "| exact_id-01 |" in report


def test_no_local_user_or_path_in_tags(store):
    tags = mlflow.tracking.MlflowClient().get_run(store["results"]["default"]["run_id"]).data.tags
    assert tags["mlflow.user"] == "ragapi" and tags["mlflow.source.name"] == "ragapi.eval.tracking"


def test_canary_key_is_nowhere_in_the_store(store):
    for path in store["root"].rglob("*"):
        if path.is_file():
            assert CANARY.encode() not in path.read_bytes(), path


def test_params_outside_the_allow_list_are_refused():
    results = {"config": {"mode": "hybrid", "api_key": "x"}, "corpus_sha256": "a", "golden_sha256": "b"}
    with pytest.raises(ValueError, match="allow-list"):
        tracking.run_params(results, "sha")
