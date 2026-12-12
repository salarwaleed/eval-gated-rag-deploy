"""scripts/e2e/lib.sh key_found and the key check in 60-otel-check.sh, run with
bash: the key check must never fail open, and no script may put the key on a
command line."""

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from .conftest import ROOT

LIB = ROOT / "scripts" / "e2e" / "lib.sh"


def _bash() -> str | None:
    if sys.platform != "win32":
        return shutil.which("bash")
    # On Windows only Git Bash will do (System32\bash.exe is WSL's launcher).
    git = shutil.which("git")
    if not git:
        return None
    folder = Path(git).resolve().parent
    for _ in range(3):
        candidate = folder / "bin" / "bash.exe"
        if candidate.exists():
            return str(candidate)
        folder = folder.parent
    return None


BASH = _bash()
needs_bash = pytest.mark.skipif(BASH is None, reason="bash not found")


def _key_found(tmp_path: Path, patterns: Path, target: Path) -> subprocess.CompletedProcess:
    # As the scripts call it: in an if, where errexit does not stop on 1.
    script = 'source "$1" img cluster "$2"; if key_found "$3" "$4"; then echo rc=0; else echo rc=1; fi'
    return subprocess.run(
        [
            BASH,
            "-c",
            script,
            "bash",
            LIB.as_posix(),
            (tmp_path / "out").as_posix(),
            patterns.as_posix(),
            target.as_posix(),
        ],
        capture_output=True,
        text=True,
        timeout=60,
        env={**os.environ, "LC_ALL": "C"},
    )


@pytest.fixture
def key_file(tmp_path) -> Path:
    path = tmp_path / "key"
    path.write_bytes(b"0123456789abcdef0123456789abcdef")  # no newline, as 40-deploy.sh writes it
    return path


@needs_bash
def test_key_found_when_present(tmp_path, key_file):
    log = tmp_path / "collector.log"
    log.write_text("line\nattr: 0123456789abcdef0123456789abcdef\n", encoding="utf-8")
    assert _key_found(tmp_path, key_file, log).stdout.strip() == "rc=0"


@needs_bash
def test_key_not_found_when_absent(tmp_path, key_file):
    log = tmp_path / "collector.log"
    log.write_text("nothing secret here\n", encoding="utf-8")
    assert _key_found(tmp_path, key_file, log).stdout.strip() == "rc=1"


@needs_bash
def test_a_folder_is_searched_recursively(tmp_path, key_file):
    (tmp_path / "bundle" / "sub").mkdir(parents=True)
    (tmp_path / "bundle" / "sub" / "pods.txt").write_text("x 0123456789abcdef0123456789abcdef y", encoding="utf-8")
    assert _key_found(tmp_path, key_file, tmp_path / "bundle").stdout.strip() == "rc=0"


@needs_bash
def test_a_missing_target_dies_instead_of_reading_as_absent(tmp_path, key_file):
    result = _key_found(tmp_path, key_file, tmp_path / "no-such.log")
    assert result.returncode == 1
    assert "rc=" not in result.stdout
    assert "FAIL: nothing to search" in result.stderr


@needs_bash
def test_an_empty_pattern_file_dies(tmp_path):
    empty = tmp_path / "empty"
    empty.write_bytes(b"")
    log = tmp_path / "collector.log"
    log.write_text("anything\n", encoding="utf-8")
    result = _key_found(tmp_path, empty, log)
    assert result.returncode == 1 and "FAIL: pattern file missing or empty" in result.stderr


PLANTED = "0123456789abcdef" * 2  # the same stand-in key as the key_file fixture
TRACE_ID = "4bf92f3577b34da6a3ce929d0e0e4736"
GOOD_LOG = f"""Span #0
    Trace ID       : {TRACE_ID}
    Name           : rag.retrieve
LogRecord #0
Trace ID: {TRACE_ID}
"""
# kubectl, jq and sleep stand-ins. kubectl answers "logs deployment/otel-collector"
# from the space-separated FETCHES list, one word per call (the last repeats):
# ok = a good log, span = the span but no log record yet, key = a log holding
# the key, fail = an error and exit 1, keyfail = a log holding the key printed
# before an error and exit 1.
KUBECTL_STUB = """#!/usr/bin/env bash
case "$*" in
  *"logs deployment/otel-collector"*)
    n=$(cat "$STUB/calls" 2>/dev/null || echo 0); echo $((n + 1)) > "$STUB/calls"
    set -- $FETCHES; shift $(( n < $# ? n : $# - 1 )); mode=$1
    case "$mode" in
      ok) cat "$STUB/good.log" ;;
      span) cat "$STUB/span.log" ;;
      key) cat "$STUB/key.log" ;;
      fail) echo "error: the server is currently unable to handle the request" >&2; exit 1 ;;
      keyfail) cat "$STUB/key.log"; echo "error: unexpected EOF" >&2; exit 1 ;;
    esac ;;
  *"logs otel-metrics-probe"*) echo "rag_requests_total ${METRIC:-5}" ;;
  *" apply "*) cat >/dev/null ;;
esac
exit 0
"""
JQ_STUB = """#!/usr/bin/env bash
case "$2" in .trace_id) echo "$TRACE_ID" ;; .requests) echo 1 ;; esac
"""


def _otel_check(tmp_path: Path, fetches: str, metric: int = 5) -> subprocess.CompletedProcess:
    stub = tmp_path / "stub"
    stub.mkdir()
    for name, body in (("kubectl", KUBECTL_STUB), ("jq", JQ_STUB), ("sleep", "#!/usr/bin/env bash\n")):
        (stub / name).write_bytes(body.encode())
        (stub / name).chmod(0o755)
    (stub / "good.log").write_bytes(GOOD_LOG.encode())
    (stub / "span.log").write_bytes(GOOD_LOG.split("LogRecord")[0].encode())
    (stub / "key.log").write_bytes(f"{GOOD_LOG}attr: {PLANTED}\n".encode())
    out = tmp_path / "out"
    out.mkdir()
    (out / ".api-key").write_bytes(PLANTED.encode())
    (out / "smoke-result.json").write_bytes(b"{}")
    # Git Bash needs /c/... in PATH, not C:/... (the colon splits PATH).
    script = 'export PATH="$(cygpath -u "$1" 2>/dev/null || echo "$1"):$PATH"; exec bash "$2" img cluster "$3"'
    return subprocess.run(
        [
            BASH,
            "-c",
            script,
            "bash",
            stub.as_posix(),
            (ROOT / "scripts" / "e2e" / "60-otel-check.sh").as_posix(),
            out.as_posix(),
        ],
        capture_output=True,
        text=True,
        timeout=120,
        env={
            **os.environ,
            "LC_ALL": "C",
            "STUB": stub.as_posix(),
            "FETCHES": fetches,
            "METRIC": str(metric),
            "TRACE_ID": TRACE_ID,
        },
    )


@needs_bash
def test_otel_check_passes_on_a_clean_log(tmp_path):
    result = _otel_check(tmp_path, "ok")
    assert result.returncode == 0, result.stderr
    assert "check 4: API key absent" in result.stdout


@needs_bash
def test_otel_check_fails_when_kubectl_never_fetches_the_log(tmp_path):
    """The old script wrote kubectl's error text to collector.log and passed
    check 4 on it."""
    result = _otel_check(tmp_path, "fail")
    assert result.returncode == 1
    assert "check 4" not in result.stdout
    assert "FAIL: kubectl logs failed" in result.stderr


@needs_bash
def test_otel_check_fails_when_a_later_fetch_fails(tmp_path):
    """A good fetch, a failed one, then a good one: the round-2 script
    skipped the failure and passed on the third fetch."""
    result = _otel_check(tmp_path, "span fail ok")
    assert result.returncode == 1
    assert "check 4" not in result.stdout
    assert "FAIL: kubectl logs failed" in result.stderr
    assert (tmp_path / "out" / "collector.log.new").exists()


@needs_bash
def test_otel_check_searches_a_failed_fetchs_output_for_the_key(tmp_path):
    """kubectl prints part of the log, key included, then exits 1: the
    round-2 script deleted that output unsearched and passed on the next
    fetch."""
    result = _otel_check(tmp_path, "span keyfail ok")
    assert result.returncode == 1
    assert "check 4" not in result.stdout
    assert "FAIL: the API key appears in the collector's log" in result.stderr


@needs_bash
def test_otel_check_finds_the_key_in_an_earlier_snapshot(tmp_path):
    """The key is in the first fetch and every later fetch fails: the old
    script searched only the last file, kubectl's error text. The counter stays
    at 0 so the loop keeps fetching."""
    result = _otel_check(tmp_path, "key fail", metric=0)
    assert result.returncode == 1
    assert "check 4" not in result.stdout
    assert "FAIL: the API key appears in the collector's log" in result.stderr


def test_no_script_passes_the_key_to_grep_on_its_command_line():
    scripts = [*sorted((ROOT / "scripts" / "e2e").glob("*.sh")), ROOT / ".github" / "workflows" / "ci.yml"]
    for path in scripts:
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if re.search(r"\bgrep\b", line) and re.search(r'"\$key"|\$\(cat "\$(KEY_FILE|RUNNER_TEMP/canary)"\)', line):
                pytest.fail(f"{path.name}:{n} puts the key on grep's command line: {line.strip()}")


def test_ci_negative_control_needs_a_real_rejection():
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "regressed-tokenizer.toml --expect-fail" in ci
