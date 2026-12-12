"""The eval gate: a pure comparison of results with eval/gate.toml and eval/baseline.json.

    uv run python -m ragapi.eval.gate                                   # default config
    uv run python -m ragapi.eval.gate --config eval/configs/regressed-tokenizer.toml
    uv run python -m ragapi.eval.gate --results eval-results.json       # an existing results file
    uv run python -m ragapi.eval.gate --config eval/configs/regressed-tokenizer.toml --expect-fail

A gated metric passes when it is at or above its floor and no more than
`max_drop` below the baseline. Exit code 0 = pass, 1 = fail. MLflow plays no
part here (ADR-9): if tracking breaks, the gate still works.

`--expect-fail` is for the negative control. A crash also exits non-zero, so
"the gate exited non-zero" does not prove it rejected anything. With this flag
the exit code is 0 only when the gate ran to the end and failed at least one
metric on a measured value (not on a missing one); anything else is 1.

`--write-baseline` records the given results as the baseline and sets each
floor to the baseline minus FLOOR_MARGIN, rounded down to 4 places. A change
that knowingly moves a metric must commit the new baseline in the same pull request.
"""

import argparse
import json
import math
import sys
import tomllib
from pathlib import Path

from .harness import add_common_args, run_config_file, write_results
from .metrics import METRICS

DEFAULT_GATE = Path("eval/gate.toml")
DEFAULT_BASELINE = Path("eval/baseline.json")
DEFAULT_CONFIG = Path("eval/configs/default.toml")
FLOOR_MARGIN = 0.03
MAX_DROP = 0.01
# Results are rounded to 6 places; this only absorbs float noise in the subtraction.
EPS = 1e-9


def _finite(x) -> bool:
    """A real number that is not NaN or infinite. Every comparison with NaN is
    False, so a NaN would otherwise pass every check."""
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def check(metrics: dict, gate: dict, baseline: dict) -> list[dict]:
    """One row per gated metric: value, floor, baseline, and whether it passed.
    A value, floor or baseline that is not a finite number fails like a missing
    one and is reported as None; a max_drop that is not one stops the gate, as a
    missing max_drop does."""
    max_drop = gate["max_drop"]
    if not _finite(max_drop):
        raise ValueError(f"gate.toml max_drop is not a finite number: {max_drop!r}")
    rows = []
    floors = gate["floors"]
    base_metrics = baseline["metrics"]
    for scope in sorted(set(floors) | set(base_metrics)):
        for metric in sorted(set(floors.get(scope, {})) | set(base_metrics.get(scope, {}))):
            raw = {
                "results": metrics.get(scope, {}).get(metric),
                "gate.toml": floors.get(scope, {}).get(metric),
                "baseline.json": base_metrics.get(scope, {}).get(metric),
            }
            value, floor, base = (v if _finite(v) else None for v in raw.values())
            if value is None or floor is None or base is None:
                absent = [name for name, v in raw.items() if v is None]
                bad = [name for name, v in raw.items() if v is not None and not _finite(v)]
                parts = []
                if absent:
                    parts.append("missing from " + ", ".join(absent))
                if bad:
                    parts.append("not a finite number in " + ", ".join(bad))
                reason, ok = "; ".join(parts), False
            elif value < floor - EPS:
                reason, ok = "below floor", False
            elif value < base - max_drop - EPS:
                reason, ok = f"more than {max_drop} below baseline", False
            else:
                reason, ok = "", True
            rows.append(
                {
                    "metric": f"{scope}.{metric}",
                    "value": value,
                    "floor": floor,
                    "baseline": base,
                    "ok": ok,
                    "reason": reason,
                }
            )
    if not rows:
        rows.append(
            {
                "metric": "(none)",
                "value": None,
                "floor": None,
                "baseline": None,
                "ok": False,
                "reason": "gate.toml and baseline.json name no metrics",
            }
        )
    return rows


def load_gate(path: Path) -> dict:
    with path.open("rb") as f:
        return tomllib.load(f)


def baseline_files(results: dict) -> tuple[dict, str]:
    """baseline.json content and gate.toml text for these results."""
    scopes = results["gated_scopes"]
    metrics = {s: {m: results["metrics"][s][m] for m in METRICS} for s in scopes}
    baseline = {
        "config_name": results["config_name"],
        "config_hash": results["config_hash"],
        "corpus_sha256": results["corpus_sha256"],
        "golden_sha256": results["golden_sha256"],
        "k": results["k"],
        "metrics": metrics,
    }
    lines = [
        "# Written by `python -m ragapi.eval.gate --write-baseline` from the default config.",
        f"# Each floor is the baseline value minus {FLOOR_MARGIN}, rounded down to 4 places.",
        f"# A gated metric must be >= its floor and >= its baseline minus max_drop ({MAX_DROP}).",
        f"max_drop = {MAX_DROP}",
    ]
    for s in scopes:
        lines += ["", f"[floors.{s}]"]
        lines += [f"{m} = {max(0.0, math.floor((metrics[s][m] - FLOOR_MARGIN) * 10000) / 10000):.4f}" for m in METRICS]
    return baseline, "\n".join(lines) + "\n"


def format_rows(rows: list[dict]) -> str:
    def fmt(v):
        return "-" if v is None else f"{v:.4f}"

    out = [f"{'metric':<28} {'value':>8} {'floor':>8} {'baseline':>8}  result"]
    out += [
        f"{r['metric']:<28} {fmt(r['value']):>8} {fmt(r['floor']):>8} {fmt(r['baseline']):>8}  "
        f"{'ok' if r['ok'] else 'FAIL: ' + r['reason']}"
        for r in rows
    ]
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the eval gate.")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--config", type=Path, help=f"run the harness on this config (default {DEFAULT_CONFIG})")
    source.add_argument("--results", type=Path, help="gate an existing results file instead")
    parser.add_argument(
        "--out",
        type=Path,
        help="where to write results when --config runs the harness "
        "(default eval-results.json for the default config, else eval-results-<name>.json)",
    )
    parser.add_argument("--gate", type=Path, default=DEFAULT_GATE)
    parser.add_argument("--baseline", type=Path, default=DEFAULT_BASELINE)
    parser.add_argument("--write-baseline", action="store_true")
    parser.add_argument(
        "--expect-fail",
        action="store_true",
        help="negative control: exit 0 only if the gate rejects the results on a measured value",
    )
    add_common_args(parser)
    args = parser.parse_args(argv)

    if args.results:
        results = json.loads(args.results.read_text(encoding="utf-8"))
    else:
        config = args.config or DEFAULT_CONFIG
        results = run_config_file(config, args.corpus, args.golden)
        out = args.out or Path("eval-results.json" if config.stem == "default" else f"eval-results-{config.stem}.json")
        write_results(results, out)
        print(f"results: {out}")

    if args.write_baseline:
        baseline, gate_text = baseline_files(results)
        write_results(baseline, args.baseline)
        args.gate.write_text(gate_text, encoding="utf-8", newline="\n")
        print(f"wrote {args.baseline} and {args.gate}")

    rows = check(results["metrics"], load_gate(args.gate), json.loads(args.baseline.read_text(encoding="utf-8")))
    print(f"config: {results['config_name']} ({results['config_hash'][:12]})")
    print(format_rows(rows))
    failed = [r for r in rows if not r["ok"]]
    print(f"GATE FAIL: {len(failed)} of {len(rows)} checks failed" if failed else f"GATE PASS: {len(rows)} checks")
    if args.expect_fail:
        return expected_failure(rows)
    return 1 if failed else 0


def expected_failure(rows: list[dict]) -> int:
    """Exit code for --expect-fail: 0 when at least one gated metric failed on
    its measured value, and no row failed for want of a value: a result, a
    floor in gate.toml or a baseline in baseline.json (check() reports one that
    is not a finite number as None, so it counts as missing). The row check() adds
    when the policy names no metrics has none of the three, so it counts as
    missing too."""
    missing = [r for r in rows if None in (r["value"], r["floor"], r["baseline"])]
    on_value = [r for r in rows if not r["ok"] and r not in missing]
    if on_value and not missing:
        print(f"negative control: rejected on {len(on_value)} measured metric(s), as required")
        return 0
    if missing:
        print("negative control: FAIL, the gate failed on missing values, not on a measured regression")
    else:
        print("negative control: FAIL, the gate PASSED a known regression")
    return 1


if __name__ == "__main__":
    sys.exit(main())
