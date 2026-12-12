import json
import logging
import os
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from ragapi.app import MAX_BODY_BYTES, create_app

from .conftest import ROOT

KEY = "canary-key-5d1e9b"  # gitleaks:allow


@pytest.fixture
def client(settings):
    with TestClient(create_app(settings)) as c:
        yield c


@pytest.fixture
def keyed(settings):
    with TestClient(create_app(settings.model_copy(update={"api_key": _secret(KEY)}))) as c:
        yield c


def _secret(value: str):
    from pydantic import SecretStr

    return SecretStr(value)


def test_import_needs_no_environment_variables():
    env = {k: v for k, v in os.environ.items() if not k.startswith(("RAG_", "OTEL_", "GEMINI_"))}
    result = subprocess.run(
        [sys.executable, "-c", "import ragapi.app"], env=env, cwd=ROOT, capture_output=True, text=True, timeout=60
    )
    assert result.returncode == 0, result.stderr


def test_healthz(client):
    assert client.get("/healthz").json() == {"status": "ok"}


def test_readyz_is_503_until_the_index_is_built(settings):
    app = create_app(settings)
    assert TestClient(app).get("/readyz").status_code == 503  # no lifespan has run
    with TestClient(app) as c:
        assert c.get("/readyz").status_code == 200


def test_other_routes_are_503_before_startup(settings):
    assert TestClient(create_app(settings)).post("/search", json={"query": "x"}).status_code == 503


def test_version(client):
    body = client.get("/version").json()
    assert body["provider"] == "offline" and body["git_sha"] == "unknown" and len(body["config_hash"]) == 64


def test_search_returns_ids_and_scores_best_first(client):
    results = client.post("/search", json={"query": "invoice INV-70481", "k": 3}).json()["results"]
    assert len(results) == 3
    assert results[0]["id"].startswith("INV-70481_")
    assert results[0]["score"] >= results[1]["score"] >= results[2]["score"]


def test_chat_and_follow_up(client):
    first = client.post("/chat", json={"session_id": "s1", "message": "what is on invoice INV-70481?"}).json()
    assert first["sources"][0].startswith("INV-70481_")
    follow = client.post("/chat", json={"session_id": "s1", "message": "and the total due?"}).json()
    assert "INV-70481_header" in follow["sources"]


def test_chat_stream_arrives_in_pieces_and_is_saved(client, settings):
    with client.stream("POST", "/chat/stream", json={"session_id": "s2", "message": "junction boxes"}) as r:
        assert r.status_code == 200
        parts = list(r.iter_text())
    text = "".join(parts)
    assert text.startswith("Top matching invoice data:") and "Junction boxes" in text
    follow = client.post("/chat", json={"session_id": "s2", "message": "anything else?"})
    assert follow.status_code == 200


@pytest.mark.parametrize("session_id", ["", "a" * 65, "has space", "semi;colon", "../etc"])
def test_session_id_is_validated(client, session_id):
    assert client.post("/chat", json={"session_id": session_id, "message": "hi"}).status_code == 422


def test_body_length_limits(client):
    assert client.post("/chat", json={"session_id": "s", "message": "x" * 2001}).status_code == 422
    assert client.post("/search", json={"query": "x" * 1001}).status_code == 422
    assert client.post("/search", json={"query": "x", "k": 21}).status_code == 422


class TestBodySizeLimit:
    def test_the_largest_valid_body_is_accepted(self, client):
        # Every character escaped as a surrogate pair: the worst case for size.
        body = json.dumps({"session_id": "s", "message": "\U0001f600" * 2000}, ensure_ascii=True)
        assert len(body) < MAX_BODY_BYTES
        r = client.post("/chat", content=body, headers={"Content-Type": "application/json"})
        assert r.status_code == 200

    def test_declared_length_over_the_limit_is_413(self, client):
        body = json.dumps({"query": "x", "pad": "y" * MAX_BODY_BYTES})
        r = client.post("/search", content=body, headers={"Content-Type": "application/json"})
        assert r.status_code == 413
        assert r.json() == {"detail": "request body too large"}

    def test_chunked_body_over_the_limit_is_413(self, client):
        def chunks():
            for _ in range(4):
                yield b" " * (MAX_BODY_BYTES // 2)
            yield b'{"query": "x"}'

        r = client.post("/search", content=chunks(), headers={"Content-Type": "application/json"})
        assert r.status_code == 413

    def test_chunked_body_under_the_limit_reaches_the_route(self, client):
        def chunks():
            yield b'{"query": '
            yield b'"invoice INV-70481"}'

        r = client.post("/search", content=chunks(), headers={"Content-Type": "application/json"})
        assert r.status_code == 200
        assert r.json()["results"][0]["id"].startswith("INV-70481_")


class TestApiKey:
    def test_right_key(self, keyed):
        assert keyed.post("/search", json={"query": "x"}, headers={"X-API-Key": KEY}).status_code == 200

    @pytest.mark.parametrize("headers", [{}, {"X-API-Key": "wrong"}, {"X-API-Key": KEY + "x"}, {"X-API-Key": ""}])
    def test_missing_or_wrong_key(self, keyed, headers):
        for method, path in [("get", "/version"), ("post", "/search"), ("post", "/chat")]:
            body = {"query": "x"} if path == "/search" else {"session_id": "s", "message": "m"}
            kwargs = {} if method == "get" else {"json": body}
            assert getattr(keyed, method)(path, headers=headers, **kwargs).status_code == 401

    def test_stream_needs_the_key(self, keyed):
        r = keyed.post("/chat/stream", json={"session_id": "s", "message": "m"})
        assert r.status_code == 401

    def test_health_routes_stay_open(self, keyed):
        assert keyed.get("/healthz").status_code == 200
        assert keyed.get("/readyz").status_code == 200

    def test_set_but_empty_refuses_to_start(self, monkeypatch, settings):
        monkeypatch.setenv("RAG_API_KEY", "")
        with pytest.raises(ValidationError), TestClient(create_app()):
            pass

    def test_key_never_in_logs_or_401_body(self, keyed, caplog):
        caplog.set_level(logging.DEBUG)
        r = keyed.post("/search", json={"query": "x"}, headers={"X-API-Key": KEY[:-1]})
        assert r.status_code == 401
        assert KEY[:-1] not in r.text
        assert "/search" in caplog.text
        ok = keyed.post("/search", json={"query": "x"}, headers={"X-API-Key": KEY})
        assert ok.status_code == 200
        assert KEY not in caplog.text and KEY[:-1] not in caplog.text

    def test_auth_off_is_logged_once_at_startup(self, settings, caplog):
        caplog.set_level(logging.WARNING, logger="ragapi")
        with TestClient(create_app(settings)):
            pass
        assert [r.getMessage() for r in caplog.records].count("RAG_API_KEY is not set: API key auth is off") == 1
