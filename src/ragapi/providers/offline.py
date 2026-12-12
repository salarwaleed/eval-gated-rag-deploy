"""Offline provider: no model, no network.

The rewrite is one rule: if the message names no invoice id, reuse the most
recent one the user named earlier in the session. Only user turns count: an
extractive answer lists chunks of several invoices, so its ids say nothing
about which invoice the user means. The answer is extractive: the retrieved
chunks, formatted. It is a retrieval service's answer, not a language model's.
"""

import re
from collections.abc import Iterator

INVOICE_ID = re.compile(r"\bINV-\d+\b", re.IGNORECASE)


class OfflineProvider:
    name = "offline"

    def rewrite(self, history: list[dict], message: str) -> str:
        if INVOICE_ID.search(message):
            return message
        for turn in reversed(history):
            if turn["role"] != "user":
                continue
            found = INVOICE_ID.findall(turn["content"])
            if found:
                return f"{message} {found[-1].upper()}"
        return message

    def answer(self, history: list[dict], question: str, retrieved: list[dict]) -> str:
        if not retrieved:
            return "No matching invoice data found."
        lines = "\n".join(f"- {r['text']}" for r in retrieved)
        return f"Top matching invoice data:\n{lines}"

    def stream(self, history: list[dict], question: str, retrieved: list[dict]) -> Iterator[str]:
        # Line by line, so a client sees the stream arrive in pieces.
        yield from self.answer(history, question, retrieved).splitlines(keepends=True)
