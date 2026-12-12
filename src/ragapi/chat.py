"""The answer-a-question path shared by /chat and /chat/stream.

Same shape as chat/core.py in invoice-hybrid-rag-mcp (commit 14cdbff, MIT):
load history, rewrite the query, retrieve, generate, save the turn. The
provider and the memory are passed in, so nothing here knows which model runs.
"""

import logging
import time
from collections.abc import Iterator

from .memory import ChatMemory
from .providers.base import Provider
from .retrieval.hybrid import HybridRetriever
from .telemetry import LOGGER_NAME, RETRIEVAL_DURATION, tracer

TOP_K = 3
logger = logging.getLogger(LOGGER_NAME)


def retrieve(retriever: HybridRetriever, query: str, k: int) -> list[dict]:
    """Retrieval inside a `rag.retrieve` span. The span carries counts and chunk
    ids only; the query text is never recorded."""
    with tracer.start_as_current_span("rag.retrieve") as span:
        start = time.perf_counter()
        hits = retriever.search(query, n=k)
        RETRIEVAL_DURATION.record(time.perf_counter() - start)
        span.set_attribute("rag.k", k)
        span.set_attribute("rag.candidates", retriever.candidates)
        span.set_attribute("rag.rankers", len(retriever.rankers))
        span.set_attribute("rag.result_count", len(hits))
        span.set_attribute("rag.top_ids", [h["id"] for h in hits])
        logger.info("retrieved", extra={"results": len(hits)})
        return hits


def prepare(
    provider: Provider, retriever: HybridRetriever, memory: ChatMemory, session_id: str, message: str
) -> tuple[list[dict], list[dict]]:
    """Everything before generation. Returns the history and the retrieved chunks."""
    history = memory.get_history(session_id)
    with tracer.start_as_current_span("rag.rewrite") as span:
        query = provider.rewrite(history, message)
        span.set_attribute("rag.rewritten", query != message)
    return history, retrieve(retriever, query, TOP_K)


def answer_question(
    provider: Provider, retriever: HybridRetriever, memory: ChatMemory, session_id: str, message: str
) -> tuple[str, list[str]]:
    history, retrieved = prepare(provider, retriever, memory, session_id, message)
    with tracer.start_as_current_span("rag.generate") as span:
        span.set_attribute("rag.provider", provider.name)
        answer = provider.answer(history, message, retrieved)
    memory.save_turn(session_id, message, answer)
    return answer, [r["id"] for r in retrieved]


def stream_answer(
    provider: Provider, retriever: HybridRetriever, memory: ChatMemory, session_id: str, message: str
) -> Iterator[str]:
    """Retrieval runs before the first chunk is sent; the turn is saved after the last."""
    history, retrieved = prepare(provider, retriever, memory, session_id, message)

    def generate() -> Iterator[str]:
        parts: list[str] = []
        with tracer.start_as_current_span("rag.generate") as span:
            span.set_attribute("rag.provider", provider.name)
            span.set_attribute("rag.stream", True)
            for part in provider.stream(history, message, retrieved):
                parts.append(part)
                yield part
        memory.save_turn(session_id, message, "".join(parts))

    return generate()
