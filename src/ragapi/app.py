"""FastAPI app factory. Importing this module reads no settings and builds nothing;
the lifespan hook does both when the server starts.

Run: uvicorn ragapi.app:app --host 0.0.0.0 --port 8000
"""

import hmac
import logging
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from pydantic import BaseModel, Field

from . import chat, telemetry
from .memory import ChatMemory
from .providers import make_provider
from .retrieval.index import build_retriever, corpus_chunks, load_corpus
from .settings import Settings

logger = logging.getLogger(telemetry.LOGGER_NAME)

SESSION_ID = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")

# The largest valid body is a 2,000-character message with every character
# JSON-escaped as a surrogate pair (12 bytes each), about 24 KB.
MAX_BODY_BYTES = 32 * 1024


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=1000)
    k: int = Field(default=3, ge=1, le=20)


class SearchHit(BaseModel):
    id: str
    score: float


class SearchResponse(BaseModel):
    results: list[SearchHit]


class ChatRequest(BaseModel):
    session_id: Annotated[str, SESSION_ID]
    message: str = Field(min_length=1, max_length=2000)


class ChatResponse(BaseModel):
    answer: str
    sources: list[str]


class BodySizeLimit:
    """Refuses a request body over max_bytes with 413 before any route reads it.
    The field limits act only after the whole body has been read and parsed, so
    on their own they bound nothing. A declared Content-Length is checked first;
    the bytes that actually arrive (a chunked body has no length) are counted too."""

    def __init__(self, app, max_bytes: int = MAX_BODY_BYTES):
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        declared = dict(scope["headers"]).get(b"content-length", b"")
        if declared.isdigit() and int(declared) > self.max_bytes:
            await self._too_large(scope, receive, send)
            return
        messages, size, more = [], 0, True
        while more:
            message = await receive()
            if message["type"] != "http.request":  # the client went away
                return
            size += len(message.get("body", b""))
            if size > self.max_bytes:
                await self._too_large(scope, receive, send)
                return
            messages.append(message)
            more = message.get("more_body", False)

        async def replay():
            return messages.pop(0) if messages else await receive()

        await self.app(scope, replay, send)

    async def _too_large(self, scope, receive, send):
        response = JSONResponse({"detail": "request body too large"}, status_code=413)
        await response(scope, receive, send)


def _settings(request: Request) -> Settings:
    settings = getattr(request.app.state, "settings", None)
    if settings is None or not request.app.state.ready:
        raise HTTPException(status_code=503, detail="not ready")
    return settings


def require_api_key(request: Request, x_api_key: Annotated[str | None, Header()] = None) -> None:
    """When RAG_API_KEY is set, X-API-Key must match it. Both sides are compared
    as bytes in constant time. A failure logs the route only, never a header."""
    expected = _settings(request).api_key
    if expected is None:
        return
    if x_api_key is None or not hmac.compare_digest(
        x_api_key.encode("utf-8"), expected.get_secret_value().encode("utf-8")
    ):
        logger.warning("rejected request: missing or wrong API key", extra={"route": request.url.path})
        raise HTTPException(status_code=401, detail="missing or wrong API key")


def create_app(settings: Settings | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        cfg = settings if settings is not None else Settings()
        telemetry.configure_logging()
        telemetry.configure_from_env()
        app.state.settings = cfg
        if cfg.api_key is None:
            logger.warning("RAG_API_KEY is not set: API key auth is off")
        chunks = corpus_chunks(load_corpus(cfg.corpus_path))
        app.state.retriever = build_retriever(cfg.retrieval, chunks)
        app.state.memory = ChatMemory(cfg.chat_db)
        app.state.provider = make_provider(cfg)
        app.state.ready = True
        logger.info("index built", extra={"chunks": len(chunks), "provider": cfg.provider})
        yield
        app.state.ready = False

    app = FastAPI(title="ragapi", lifespan=lifespan)
    app.state.ready = False
    protected = [Depends(require_api_key)]
    # Added before the middleware below, so it runs inside it: a 413 is counted.
    app.add_middleware(BodySizeLimit)

    @app.middleware("http")
    async def count_and_tag(request: Request, call_next):
        """Counts each request by route template (never the raw path, which a
        client controls) and outcome, and returns the trace id to the caller."""
        outcome = "server_error"
        try:
            response = await call_next(request)
            outcome = (
                "ok" if response.status_code < 400 else "client_error" if response.status_code < 500 else "server_error"
            )
        finally:
            route = request.scope.get("route")
            telemetry.REQUESTS.add(1, {"http.route": getattr(route, "path", "unmatched"), "outcome": outcome})
        trace_id = telemetry.current_trace_id()
        if trace_id:
            response.headers["X-Trace-Id"] = trace_id
        return response

    @app.get("/healthz")
    def healthz() -> dict:
        return {"status": "ok"}

    @app.get("/readyz")
    def readyz(request: Request) -> dict:
        if not request.app.state.ready:
            raise HTTPException(status_code=503, detail="index not built")
        return {"status": "ready"}

    @app.get("/version", dependencies=protected)
    def version(request: Request) -> dict:
        cfg = request.app.state.settings
        return {"git_sha": cfg.git_sha, "config_hash": cfg.retrieval.config_hash(), "provider": cfg.provider}

    @app.post("/search", dependencies=protected)
    def search(req: SearchRequest, request: Request) -> SearchResponse:
        hits = chat.retrieve(request.app.state.retriever, req.query, req.k)
        return SearchResponse(results=[SearchHit(id=h["id"], score=h["score"]) for h in hits])

    @app.post("/chat", dependencies=protected)
    def chat_route(req: ChatRequest, request: Request) -> ChatResponse:
        s = request.app.state
        answer, sources = chat.answer_question(s.provider, s.retriever, s.memory, req.session_id, req.message)
        return ChatResponse(answer=answer, sources=sources)

    @app.post("/chat/stream", dependencies=protected)
    def chat_stream(req: ChatRequest, request: Request) -> StreamingResponse:
        s = request.app.state
        parts = chat.stream_answer(s.provider, s.retriever, s.memory, req.session_id, req.message)
        return StreamingResponse(parts, media_type="text/plain; charset=utf-8")

    # Added last, so its server span is outermost and current in the middleware above.
    FastAPIInstrumentor.instrument_app(app)
    return app


app = create_app()
