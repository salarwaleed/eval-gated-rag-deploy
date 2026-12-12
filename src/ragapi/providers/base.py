from collections.abc import Iterator
from typing import Protocol


class Provider(Protocol):
    """Query rewrite and answer generation. Retrieval is always local."""

    name: str

    def rewrite(self, history: list[dict], message: str) -> str:
        """A standalone search query for `message`, given the session's history."""
        ...

    def answer(self, history: list[dict], question: str, retrieved: list[dict]) -> str: ...

    def stream(self, history: list[dict], question: str, retrieved: list[dict]) -> Iterator[str]: ...
