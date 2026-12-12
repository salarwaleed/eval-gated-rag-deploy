import os
import socket
from pathlib import Path

import pytest
from opentelemetry.sdk.logs.export import InMemoryLogRecordExporter, SimpleLogRecordProcessor
from opentelemetry.sdk.metrics.export import InMemoryMetricReader
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from ragapi import telemetry
from ragapi.settings import Settings

ROOT = Path(__file__).resolve().parent.parent
CORPUS = ROOT / "data" / "invoices.json"
GOLDEN = ROOT / "eval" / "golden.jsonl"

# Loopback stays open: on Windows the asyncio event loop behind TestClient
# makes its wake-up socket pair over 127.0.0.1. Anything else is a test bug.
_LOOPBACK = {"127.0.0.1", "::1", "localhost"}


class NetworkBlockedError(RuntimeError):
    pass


def _host(address) -> str | None:
    return address[0] if isinstance(address, tuple) else None


@pytest.fixture(autouse=True, scope="session")
def _block_network():
    """No test, and no fixture of any scope, may reach the network."""
    real_connect, real_connect_ex = socket.socket.connect, socket.socket.connect_ex
    real_getaddrinfo = socket.getaddrinfo

    def check(sock, address):
        if sock.family in (socket.AF_INET, socket.AF_INET6) and _host(address) not in _LOOPBACK:
            raise NetworkBlockedError(f"network access in a test: {address!r}")

    def connect(self, address):
        check(self, address)
        return real_connect(self, address)

    def connect_ex(self, address):
        check(self, address)
        return real_connect_ex(self, address)

    def getaddrinfo(host, *args, **kwargs):
        if host is not None and (host.decode() if isinstance(host, bytes) else host) not in _LOOPBACK:
            raise NetworkBlockedError(f"DNS lookup in a test: {host!r}")
        return real_getaddrinfo(host, *args, **kwargs)

    mp = pytest.MonkeyPatch()
    mp.setattr(socket.socket, "connect", connect)
    mp.setattr(socket.socket, "connect_ex", connect_ex)
    mp.setattr(socket, "getaddrinfo", getaddrinfo)
    yield
    mp.undo()


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    """Tests never see the developer's own settings, keys or OTel endpoint."""
    for name in list(os.environ):
        if name.startswith(("RAG_", "OTEL_")) or name == "GEMINI_API_KEY":
            monkeypatch.delenv(name)


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(corpus_path=CORPUS, chat_db=tmp_path / "chat.db")


class Otel:
    def __init__(self):
        self.spans = InMemorySpanExporter()
        self.metrics = InMemoryMetricReader()
        self.logs = InMemoryLogRecordExporter()

    def clear(self):
        self.spans.clear()
        self.logs.clear()


_OTEL = Otel()


@pytest.fixture(autouse=True, scope="session")
def _otel_in_memory():
    """Global providers can be set once per process, so the in-memory exporters
    go in before any app starts; the app's own configure_from_env then does nothing."""
    telemetry.configure([SimpleSpanProcessor(_OTEL.spans)], [_OTEL.metrics], [SimpleLogRecordProcessor(_OTEL.logs)])
    yield


@pytest.fixture
def otel() -> Otel:
    _OTEL.clear()
    return _OTEL
