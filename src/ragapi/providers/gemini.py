"""Live provider: Gemini for the rewrite and the answer; retrieval stays local.

Unit-tested against a stub client only; never run live by us or by CI.
`google-genai` is an optional extra (`ragapi[gemini]`) and is imported only here.
"""

from collections.abc import Iterator

from ..prompts import build_prompt, rewrite_prompt

MODEL = "gemini-2.5-flash"


class GeminiProvider:
    name = "gemini"

    def __init__(self, client):
        self.client = client

    @classmethod
    def from_api_key(cls, api_key: str) -> GeminiProvider:
        from google import genai

        return cls(genai.Client(api_key=api_key))

    def _generate(self, prompt: str) -> str:
        return self.client.models.generate_content(model=MODEL, contents=prompt).text or ""

    def rewrite(self, history: list[dict], message: str) -> str:
        """Turns a context-dependent question ("that invoice") into a standalone
        one before retrieval; the first message of a session goes as is."""
        if not history:
            return message
        return self._generate(rewrite_prompt(history, message)).strip() or message

    def _prompt(self, history: list[dict], question: str, retrieved: list[dict]) -> str:
        return build_prompt(history, "\n".join(r["text"] for r in retrieved), question)

    def answer(self, history: list[dict], question: str, retrieved: list[dict]) -> str:
        return self._generate(self._prompt(history, question, retrieved))

    def stream(self, history: list[dict], question: str, retrieved: list[dict]) -> Iterator[str]:
        prompt = self._prompt(history, question, retrieved)
        for chunk in self.client.models.generate_content_stream(model=MODEL, contents=prompt):
            if chunk.text:
                yield chunk.text
