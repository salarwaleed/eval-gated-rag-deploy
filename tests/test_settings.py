import pytest
from pydantic import ValidationError

from ragapi.settings import Settings


def test_defaults_need_no_environment():
    s = Settings()
    assert (s.provider, s.api_key, s.retrieval.mode) == ("offline", None, "hybrid")


@pytest.mark.parametrize("value", ["", "   "])
def test_api_key_set_but_empty_is_an_error(monkeypatch, value):
    monkeypatch.setenv("RAG_API_KEY", value)
    with pytest.raises(ValidationError, match="set but empty"):
        Settings()


def test_api_key_is_a_secret(monkeypatch):
    monkeypatch.setenv("RAG_API_KEY", "canary-7f3a")
    s = Settings()
    assert s.api_key.get_secret_value() == "canary-7f3a"
    assert "canary-7f3a" not in repr(s) and "canary-7f3a" not in str(s.model_dump())


def test_retrieval_fields_come_from_nested_env_vars(monkeypatch):
    monkeypatch.setenv("RAG_RETRIEVAL__MODE", "bm25")
    monkeypatch.setenv("RAG_RETRIEVAL__RRF_K", "30")
    assert (Settings().retrieval.mode, Settings().retrieval.rrf_k) == ("bm25", 30)


def test_gemini_key_is_read_from_its_usual_name(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "g-key")
    assert Settings().gemini_api_key.get_secret_value() == "g-key"
