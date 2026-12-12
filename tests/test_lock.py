"""The age rule lives in pyproject.toml's [tool.uv] and is recorded in uv.lock.
OpenTelemetry is the one exception, with one exact key per package."""

import tomllib

from .conftest import ROOT

CUT_OFF = "2026-11-28T00:00:00Z"
OTEL_CUT_OFF = "2026-12-05T00:00:00Z"


def _load(name: str) -> dict:
    with (ROOT / name).open("rb") as f:
        return tomllib.load(f)


def test_otel_exception_keys_equal_the_locks_opentelemetry_packages():
    keys = _load("pyproject.toml")["tool"]["uv"]["exclude-newer-package"]
    locked = {p["name"] for p in _load("uv.lock")["package"] if p["name"].startswith("opentelemetry-")}
    assert set(keys) == locked
    assert set(keys.values()) == {OTEL_CUT_OFF}


def test_lock_was_made_under_the_cut_off():
    pyproject_uv = _load("pyproject.toml")["tool"]["uv"]
    options = _load("uv.lock")["options"]
    assert pyproject_uv["exclude-newer"] == CUT_OFF
    assert options["exclude-newer"] == CUT_OFF
    assert options["exclude-newer-package"] == pyproject_uv["exclude-newer-package"]
