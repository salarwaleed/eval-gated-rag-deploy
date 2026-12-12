"""Service settings, read from the environment when the app starts (never at import).

RAG_PROVIDER          offline (default) or gemini
RAG_API_KEY           when set, every route except /healthz and /readyz needs X-API-Key.
                      Absent means auth is off; set but empty is a startup error.
GEMINI_API_KEY        live mode only
RAG_CORPUS_PATH       default data/invoices.json (relative to the working directory)
RAG_CHAT_DB           SQLite chat history; default <temp dir>/ragapi-chat.db
RAG_GIT_SHA           shown by /version; default "unknown"
RAG_RETRIEVAL__<KEY>  overrides one RetrievalConfig field, e.g. RAG_RETRIEVAL__MODE=bm25
"""

import tempfile
from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from .retrieval.index import RetrievalConfig


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="RAG_", env_nested_delimiter="__", extra="ignore")

    provider: Literal["offline", "gemini"] = "offline"
    api_key: SecretStr | None = None
    gemini_api_key: SecretStr | None = Field(default=None, validation_alias=AliasChoices("GEMINI_API_KEY"))
    corpus_path: Path = Path("data/invoices.json")
    chat_db: Path = Field(default_factory=lambda: Path(tempfile.gettempdir()) / "ragapi-chat.db")
    git_sha: str = Field(default="unknown", max_length=64)
    retrieval: RetrievalConfig = RetrievalConfig()

    @field_validator("api_key")
    @classmethod
    def _set_means_non_empty(cls, value: SecretStr | None) -> SecretStr | None:
        # An empty key must never silently mean "auth off".
        if value is not None and not value.get_secret_value().strip():
            raise ValueError("is set but empty; unset it to turn auth off, or give it a value")
        return value
