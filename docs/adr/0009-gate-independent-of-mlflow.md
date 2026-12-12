# 0009. The gate does not depend on MLflow

The harness writes `eval-results.json`. A pure function compares it with `eval/gate.toml` and `eval/baseline.json` and sets the exit code. MLflow records the same run for tracking only, so if MLflow breaks the gate still works, and the gate is unit-testable.

**Note:** tracking uses `mlflow.start_run` with `log_params`, `log_metrics` and `log_table`. `mlflow.genai.evaluate` with code-only scorers was tried first; on the sqlite store it ran out of database connections while logging per-row traces, and it was slow.
