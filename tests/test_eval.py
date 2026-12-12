import importlib.util
import json
import math

import pytest

from ragapi.eval import gate
from ragapi.eval.harness import evaluate, load_golden, run_config_file
from ragapi.eval.metrics import bootstrap_interval, mean_metrics, reciprocal_rank, score_query
from ragapi.eval.report import render

from .conftest import CORPUS, GOLDEN, ROOT

CONFIGS = ROOT / "eval" / "configs"


class TestMetrics:
    def test_hand_computed_query(self):
        # Relevant {a, c}; top 3 = x, a, c: recall 2/2, precision 2/3, first hit at rank 2.
        assert score_query(["x", "a", "c", "d"], {"a", "c"}, k=3) == pytest.approx(
            {"recall": 1.0, "hit_rate": 1.0, "mrr": 0.5, "precision": 2 / 3}
        )

    def test_only_the_top_k_count(self):
        assert score_query(["x", "y", "z", "a"], {"a"}, k=3) == {
            "recall": 0.0,
            "hit_rate": 0.0,
            "mrr": 0.0,
            "precision": 0.0,
        }

    def test_reciprocal_rank_of_nothing(self):
        assert reciprocal_rank([], {"a"}) == 0.0

    def test_mean_of_no_rows_is_zero(self):
        assert mean_metrics([]) == {"recall": 0.0, "hit_rate": 0.0, "mrr": 0.0, "precision": 0.0}

    def test_bootstrap_is_seeded_and_brackets_the_mean(self):
        values = [1.0, 0.0, 1.0, 1.0, 0.5]
        low, high = bootstrap_interval(values)
        assert (low, high) == bootstrap_interval(values)
        assert low <= sum(values) / len(values) <= high
        assert bootstrap_interval([]) == (0.0, 0.0)


class TestHarness:
    GOLDEN = [
        {"qid": "a-01", "category": "a", "gated": True, "query": "q1", "relevant_ids": ["x"]},
        {"qid": "a-02", "category": "a", "gated": True, "query": "q2", "relevant_ids": ["y"]},
        {"qid": "p-01", "category": "p", "gated": False, "query": "q3", "relevant_ids": ["z"]},
    ]

    def test_overall_is_the_gated_queries_only(self):
        answers = {"q1": ["x"], "q2": ["n", "y"], "q3": ["n"]}
        results = evaluate(lambda q, k: answers[q], self.GOLDEN)
        assert results["metrics"]["overall"]["mrr"] == pytest.approx(0.75)
        assert results["metrics"]["p"]["hit_rate"] == 0.0
        assert results["gated_scopes"] == ["overall", "a"]
        assert [r["qid"] for r in results["per_query"]] == ["a-01", "a-02", "p-01"]

    def test_committed_golden_set_shape(self):
        golden = load_golden(GOLDEN)
        counts = {}
        for g in golden:
            counts[g["category"]] = counts.get(g["category"], 0) + 1
            assert g["gated"] == (g["category"] != "paraphrase")
        assert counts == {"exact_id": 20, "item_keyword": 20, "word_form": 20, "field_lookup": 20, "paraphrase": 10}
        assert len({g["qid"] for g in golden}) == len(golden)


class TestGenerator:
    def _load(self):
        spec = importlib.util.spec_from_file_location("make_corpus", ROOT / "scripts" / "make_corpus.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_second_run_gives_identical_files_equal_to_the_committed_ones(self, tmp_path):
        make_corpus = self._load()
        first = [p.read_bytes() for p in make_corpus.write(tmp_path / "one", 7)]
        second = [p.read_bytes() for p in make_corpus.write(tmp_path / "two", 7)]
        assert first == second
        assert first == [CORPUS.read_bytes(), GOLDEN.read_bytes()]

    def test_original_invoices_are_kept_word_for_word(self):
        invoices = {i["id"]: i for i in json.loads(CORPUS.read_text(encoding="utf-8"))["invoices"]}
        assert len(invoices) == 60
        scan = invoices["INV-70481"]
        assert (scan["date"], scan["total_due"]) == ("2026-06-25", 616.0)
        assert [i["description"] for i in scan["line_items"]] == ["Safety helmets", "First aid kits"]

    def test_every_relevant_id_exists_in_the_corpus(self):
        from ragapi.retrieval.index import corpus_chunks, load_corpus

        ids = {c["id"] for c in corpus_chunks(load_corpus(CORPUS))}
        assert all(set(g["relevant_ids"]) <= ids for g in load_golden(GOLDEN))


def _gate_cfg(floor: float = 0.8) -> dict:
    return {"max_drop": 0.01, "floors": {"overall": {"recall": floor}}}


def _baseline(value: float = 0.9) -> dict:
    return {"metrics": {"overall": {"recall": value}}}


class TestGateLogic:
    def test_pass(self):
        assert all(r["ok"] for r in gate.check({"overall": {"recall": 0.9}}, _gate_cfg(), _baseline()))

    def test_within_max_drop_passes(self):
        assert gate.check({"overall": {"recall": 0.89}}, _gate_cfg(), _baseline())[0]["ok"]

    def test_floor_breach(self):
        [row] = gate.check({"overall": {"recall": 0.79}}, _gate_cfg(), _baseline(0.79))
        assert (row["ok"], row["reason"]) == (False, "below floor")

    def test_baseline_drop(self):
        [row] = gate.check({"overall": {"recall": 0.885}}, _gate_cfg(), _baseline())
        assert not row["ok"] and "below baseline" in row["reason"]

    def test_missing_metric_fails(self):
        [row] = gate.check({}, _gate_cfg(), _baseline())
        assert not row["ok"] and "results" in row["reason"]

    def test_floor_without_baseline_fails(self):
        [row] = gate.check({"overall": {"recall": 0.9}}, _gate_cfg(), {"metrics": {}})
        assert not row["ok"] and "baseline.json" in row["reason"]

    @pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf, "0.9", True])
    @pytest.mark.parametrize("where", ["results", "gate.toml", "baseline.json"])
    def test_a_value_that_is_not_a_finite_number_fails_like_a_missing_one(self, where, bad):
        metrics, cfg, base = {"overall": {"recall": 0.9}}, _gate_cfg(), _baseline()
        target = {"results": metrics, "gate.toml": cfg["floors"], "baseline.json": base["metrics"]}[where]
        target["overall"]["recall"] = bad
        [row] = gate.check(metrics, cfg, base)
        assert (row["ok"], row["reason"]) == (False, f"not a finite number in {where}")
        assert gate.expected_failure([row]) == 1

    def test_a_nan_beside_a_real_failure_does_not_pass_the_negative_control(self):
        metrics = {"overall": {"recall": 0.5, "mrr": math.nan}}
        cfg = {"max_drop": 0.01, "floors": {"overall": {"recall": 0.8, "mrr": 0.8}}}
        rows = gate.check(metrics, cfg, {"metrics": {"overall": {"recall": 0.9, "mrr": 0.9}}})
        assert [r["ok"] for r in rows] == [False, False]
        assert gate.expected_failure(rows) == 1

    @pytest.mark.parametrize("bad", [math.nan, math.inf, "0.01"])
    def test_a_max_drop_that_is_not_a_finite_number_stops_the_gate(self, bad):
        with pytest.raises(ValueError, match="max_drop"):
            gate.check({"overall": {"recall": 0.9}}, {**_gate_cfg(), "max_drop": bad}, _baseline())

    def test_empty_gate_fails_closed(self):
        assert not gate.check({}, {"max_drop": 0.01, "floors": {}}, {"metrics": {}})[0]["ok"]


class TestCommittedGate:
    def test_floors_are_baseline_minus_margin(self):
        cfg = gate.load_gate(ROOT / "eval" / "gate.toml")
        baseline = json.loads((ROOT / "eval" / "baseline.json").read_text(encoding="utf-8"))
        assert cfg["max_drop"] == gate.MAX_DROP
        assert set(cfg["floors"]) == set(baseline["metrics"])
        for scope, floors in cfg["floors"].items():
            for metric, floor in floors.items():
                expected = baseline["metrics"][scope][metric] - gate.FLOOR_MARGIN
                assert expected - 0.0001 < floor <= expected + 1e-9

    def test_baseline_is_the_default_config_on_the_committed_data(self):
        baseline = json.loads((ROOT / "eval" / "baseline.json").read_text(encoding="utf-8"))
        results = run_config_file(CONFIGS / "default.toml", CORPUS, GOLDEN)
        assert baseline["config_hash"] == results["config_hash"]
        assert baseline["corpus_sha256"] == results["corpus_sha256"]
        assert baseline["golden_sha256"] == results["golden_sha256"]


class TestGateCli:
    def _main(self, tmp_path, config: str, *extra: str) -> int:
        return gate.main(
            [
                *extra,
                "--config",
                str(CONFIGS / config),
                "--out",
                str(tmp_path / "r.json"),
                "--gate",
                str(ROOT / "eval" / "gate.toml"),
                "--baseline",
                str(ROOT / "eval" / "baseline.json"),
                "--corpus",
                str(CORPUS),
                "--golden",
                str(GOLDEN),
            ]
        )

    def test_default_config_passes(self, tmp_path, capsys):
        assert self._main(tmp_path, "default.toml") == 0
        assert capsys.readouterr().out.rstrip().endswith("GATE PASS: 20 checks")

    def test_negative_control_is_rejected(self, tmp_path, capsys):
        assert self._main(tmp_path, "regressed-tokenizer.toml") == 1
        assert "GATE FAIL" in capsys.readouterr().out

    def test_expect_fail_accepts_the_negative_control(self, tmp_path, capsys):
        assert self._main(tmp_path, "regressed-tokenizer.toml", "--expect-fail") == 0
        out = capsys.readouterr().out
        assert "GATE FAIL" in out and "rejected on" in out

    def test_expect_fail_refuses_a_passing_config(self, tmp_path, capsys):
        assert self._main(tmp_path, "default.toml", "--expect-fail") == 1
        assert "PASSED a known regression" in capsys.readouterr().out

    def test_expect_fail_refuses_a_gate_that_failed_only_on_missing_values(self, tmp_path, capsys):
        results = run_config_file(CONFIGS / "default.toml", CORPUS, GOLDEN)
        results["metrics"] = {}
        (tmp_path / "empty.json").write_text(json.dumps(results), encoding="utf-8")
        args = ["--results", str(tmp_path / "empty.json"), "--expect-fail"]
        args += ["--gate", str(ROOT / "eval" / "gate.toml"), "--baseline", str(ROOT / "eval" / "baseline.json")]
        assert gate.main(args) == 1
        assert "missing values" in capsys.readouterr().out

    @pytest.mark.parametrize("drop_from", ["gate.toml", "baseline.json"])
    def test_expect_fail_refuses_a_missing_floor_or_baseline(self, tmp_path, capsys, drop_from):
        """A real regression plus one metric missing from gate.toml or
        baseline.json: the missing row has a measured value but was never
        compared, so the control must not pass."""
        gate_file, baseline_file = tmp_path / "gate.toml", tmp_path / "baseline.json"
        gate_text = (ROOT / "eval" / "gate.toml").read_text(encoding="utf-8")
        baseline = json.loads((ROOT / "eval" / "baseline.json").read_text(encoding="utf-8"))
        if drop_from == "gate.toml":
            assert "\nrecall = 0.8627\n" in gate_text
            gate_text = gate_text.replace("\nrecall = 0.8627\n", "\n", 1)
        else:
            del baseline["metrics"]["overall"]["recall"]
        gate_file.write_text(gate_text, encoding="utf-8")
        baseline_file.write_text(json.dumps(baseline), encoding="utf-8")
        self._main(tmp_path, "regressed-tokenizer.toml")
        capsys.readouterr()
        args = ["--results", str(tmp_path / "r.json"), "--expect-fail", "--gate", str(gate_file)]
        assert gate.main([*args, "--baseline", str(baseline_file)]) == 1
        out = capsys.readouterr().out
        assert f"missing from {drop_from}" in out and "missing values" in out

    def test_expect_fail_refuses_a_policy_that_names_no_metrics(self, tmp_path, capsys):
        """gate.toml with no floors and baseline.json with no metrics: check()
        returns its one "names no metrics" row, which must not read as a
        measured rejection."""
        (tmp_path / "gate.toml").write_text("max_drop = 0.01\n[floors]\n", encoding="utf-8")
        (tmp_path / "baseline.json").write_text('{"metrics": {}}', encoding="utf-8")
        self._main(tmp_path, "regressed-tokenizer.toml")
        capsys.readouterr()
        args = ["--results", str(tmp_path / "r.json"), "--expect-fail", "--gate", str(tmp_path / "gate.toml")]
        assert gate.main([*args, "--baseline", str(tmp_path / "baseline.json")]) == 1
        out = capsys.readouterr().out
        assert "name no metrics" in out and "missing values" in out

    def test_a_nan_result_fails_the_gate(self, tmp_path, capsys):
        self._main(tmp_path, "default.toml")
        results = json.loads((tmp_path / "r.json").read_text(encoding="utf-8"))
        results["metrics"]["overall"]["recall"] = math.nan
        (tmp_path / "nan.json").write_text(json.dumps(results), encoding="utf-8")
        capsys.readouterr()
        args = ["--results", str(tmp_path / "nan.json"), "--gate", str(ROOT / "eval" / "gate.toml")]
        assert gate.main([*args, "--baseline", str(ROOT / "eval" / "baseline.json")]) == 1
        assert "not a finite number in results" in capsys.readouterr().out

    def test_expect_fail_refuses_a_nan_floor(self, tmp_path, capsys):
        """A real regression plus a `nan` floor in gate.toml (valid TOML): the
        NaN row was never compared, so the control must not pass."""
        gate_text = (ROOT / "eval" / "gate.toml").read_text(encoding="utf-8")
        assert "\nrecall = 0.8627\n" in gate_text
        (tmp_path / "gate.toml").write_text(gate_text.replace("\nrecall = 0.8627\n", "\nrecall = nan\n", 1), "utf-8")
        self._main(tmp_path, "regressed-tokenizer.toml")
        capsys.readouterr()
        args = ["--results", str(tmp_path / "r.json"), "--expect-fail", "--gate", str(tmp_path / "gate.toml")]
        assert gate.main([*args, "--baseline", str(ROOT / "eval" / "baseline.json")]) == 1
        out = capsys.readouterr().out
        assert "not a finite number in gate.toml" in out and "missing values" in out

    @pytest.mark.parametrize("empty", ["gate.toml", "baseline.json"])
    def test_expect_fail_does_not_pass_on_an_empty_policy_file(self, tmp_path, empty):
        """A zero-byte gate.toml or baseline.json stops the gate with an error
        (exit 1 from the command line), never a pass."""
        (tmp_path / "gate.toml").write_bytes((ROOT / "eval" / "gate.toml").read_bytes())
        (tmp_path / "baseline.json").write_bytes((ROOT / "eval" / "baseline.json").read_bytes())
        (tmp_path / empty).write_bytes(b"")
        self._main(tmp_path, "regressed-tokenizer.toml")
        args = ["--results", str(tmp_path / "r.json"), "--expect-fail", "--gate", str(tmp_path / "gate.toml")]
        with pytest.raises((KeyError, ValueError)):
            gate.main([*args, "--baseline", str(tmp_path / "baseline.json")])

    @pytest.mark.parametrize("absent", ["gate.toml", "baseline.json"])
    def test_expect_fail_does_not_pass_on_a_missing_policy_file(self, tmp_path, absent):
        self._main(tmp_path, "regressed-tokenizer.toml")
        paths = {"gate.toml": ROOT / "eval" / "gate.toml", "baseline.json": ROOT / "eval" / "baseline.json"}
        paths[absent] = tmp_path / absent
        args = ["--results", str(tmp_path / "r.json"), "--expect-fail", "--gate", str(paths["gate.toml"])]
        with pytest.raises(FileNotFoundError):
            gate.main([*args, "--baseline", str(paths["baseline.json"])])

    def test_expect_fail_does_not_turn_a_crash_into_a_pass(self, tmp_path):
        with pytest.raises(FileNotFoundError):
            self._main(tmp_path, "no-such-config.toml", "--expect-fail")

    def test_existing_results_file_can_be_gated(self, tmp_path):
        assert self._main(tmp_path, "default.toml") == 0
        assert (
            gate.main(
                [
                    "--results",
                    str(tmp_path / "r.json"),
                    "--gate",
                    str(ROOT / "eval" / "gate.toml"),
                    "--baseline",
                    str(ROOT / "eval" / "baseline.json"),
                ]
            )
            == 0
        )


def test_report_renders_summary_and_per_query(tmp_path):
    results = run_config_file(CONFIGS / "default.toml", CORPUS, GOLDEN)
    text = render([results], per_query=True)
    assert "| default | overall | yes |" in text
    assert "| exact_id-01 |" in text and "| paraphrase-10 |" in text
