"""The smoke client, run against the real app through TestClient (no server, no network)."""

import json

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from ragapi import smoke
from ragapi.app import create_app
from ragapi.eval.harness import load_golden, run_config_file

from .conftest import CORPUS, GOLDEN, ROOT

KEY = "canary-smoke-61c0e7"  # gitleaks:allow


def _send_via(client: TestClient) -> smoke.Request:
    def send(method, path, headers, body):
        r = client.request(method, path, headers=headers, json=body)
        return r.status_code, dict(r.headers), r.text

    return send


@pytest.fixture
def keyed(settings):
    with TestClient(create_app(settings.model_copy(update={"api_key": SecretStr(KEY)}))) as c:
        yield c


@pytest.fixture(autouse=True)
def _golden(monkeypatch):
    monkeypatch.setenv("RAG_SMOKE_GOLDEN", str(GOLDEN))


def _last_json(out: str) -> dict:
    return json.loads(out.rstrip().splitlines()[-1])


def test_passes_against_a_keyed_app_and_never_prints_the_key(keyed, monkeypatch, capsys):
    monkeypatch.setenv("RAG_API_KEY", KEY)
    assert smoke.main(_send_via(keyed)) == 0
    out = capsys.readouterr().out
    assert out.rstrip().splitlines()[-2] == "SMOKE PASS: 6 checks"
    assert KEY not in out


def test_last_line_is_the_result_object_with_parity_metrics(keyed, monkeypatch, capsys):
    """The shape scripts/e2e/50-smoke.sh and 60-otel-check.sh read."""
    monkeypatch.setenv("RAG_API_KEY", KEY)
    assert smoke.main(_send_via(keyed)) == 0
    result = _last_json(capsys.readouterr().out)
    assert set(result) == {"trace_id", "requests", "metrics"}
    assert len(result["trace_id"]) == 32
    # 5 checks + one /search per golden query.
    assert result["requests"] == 5 + len(load_golden(GOLDEN))
    gated = run_config_file(ROOT / "eval" / "configs" / "default.toml", CORPUS, GOLDEN)
    assert result["metrics"] == gated["metrics"]


def test_without_a_key_the_401_check_is_skipped(settings, capsys):
    with TestClient(create_app(settings)) as c:
        assert smoke.main(_send_via(c)) == 0
    assert "SMOKE PASS: 5 checks" in capsys.readouterr().out


def test_wrong_key_in_the_environment_fails(keyed, monkeypatch, capsys):
    monkeypatch.setenv("RAG_API_KEY", "not-the-key")
    assert smoke.main(_send_via(keyed)) == 1
    out = capsys.readouterr().out
    assert "FAIL chat: status 401" in out and "FAIL golden_search: ValueError" in out
    assert "not-the-key" not in out
    assert _last_json(out)["trace_id"] == ""


def test_not_ready_fails(settings, capsys):
    client = TestClient(create_app(settings))  # lifespan not run: /readyz is 503
    assert smoke.main(_send_via(client)) == 1
    assert "FAIL readyz: status 503" in capsys.readouterr().out


def test_missing_trace_id_fails():
    def send(method, path, headers, body):
        return (200, {}, '{"answer": "x", "sources": []}') if path == "/chat" else (200, {}, "ok")

    results = {name: ok for name, ok, _ in smoke.run_checks(send, None, [])["checks"]}
    assert results["chat"] is False and results["healthz"] is True


def test_connection_error_is_a_failure_not_a_crash():
    # urllib's URLError is an OSError, like this one.
    def send(method, path, headers, body):
        raise ConnectionRefusedError

    golden = load_golden(GOLDEN)
    assert not any(ok for _, ok, _ in smoke.run_checks(send, None, golden)["checks"])


def test_base_url_is_required(capsys):
    assert smoke.main() == 1
    assert "RAG_SMOKE_BASE_URL is not set" in capsys.readouterr().out
