import json
import logging
import os
import subprocess
import sys
import textwrap

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from ragapi import telemetry
from ragapi.app import MAX_BODY_BYTES, create_app

from .conftest import ROOT

CANARY = "canary-otel-8b2f41"


@pytest.fixture
def client(settings, otel):
    with TestClient(create_app(settings.model_copy(update={"api_key": SecretStr(CANARY)}))) as c:
        yield c


def _post(client, path, body, key=CANARY):
    return client.post(path, json=body, headers={"X-API-Key": key})


def _counter_points(otel) -> dict:
    points = {}
    for rm in otel.metrics.get_metrics_data().resource_metrics:
        for sm in rm.scope_metrics:
            for m in sm.metrics:
                if m.name == "rag.requests":
                    for p in m.data.data_points:
                        points[(p.attributes["http.route"], p.attributes["outcome"])] = p.value
    return points


def test_chat_produces_the_three_span_names_under_one_trace(client, otel):
    r = _post(client, "/chat", {"session_id": "s1", "message": "what is on invoice INV-70481?"})
    assert r.status_code == 200
    spans = otel.spans.get_finished_spans()
    names = {s.name for s in spans}
    assert {"rag.rewrite", "rag.retrieve", "rag.generate"} <= names
    trace_ids = {format(s.context.trace_id, "032x") for s in spans if s.name.startswith("rag.")}
    assert trace_ids == {r.headers["X-Trace-Id"]}
    retrieve = next(s for s in spans if s.name == "rag.retrieve")
    assert retrieve.attributes["rag.k"] == 3 and retrieve.attributes["rag.result_count"] == 3


def test_stream_has_a_generate_span(client, otel):
    with client.stream(
        "POST", "/chat/stream", json={"session_id": "s2", "message": "junction boxes"}, headers={"X-API-Key": CANARY}
    ) as r:
        "".join(r.iter_text())
    assert any(s.name == "rag.generate" and s.attributes.get("rag.stream") for s in otel.spans.get_finished_spans())


def test_request_counter_by_route_and_outcome(client, otel):
    before = _counter_points(otel)
    _post(client, "/search", {"query": "junction boxes"})
    _post(client, "/search", {"query": "x"}, key="wrong")
    after = _counter_points(otel)
    assert after[("/search", "ok")] - before.get(("/search", "ok"), 0) == 1
    assert after[("/search", "client_error")] - before.get(("/search", "client_error"), 0) == 1


def test_unknown_paths_are_not_counted_by_raw_path(client, otel):
    client.get("/no/such/path/" + "x" * 50)
    assert not any("/no/such" in route for route, _ in _counter_points(otel))


def test_a_body_over_the_size_limit_is_counted_as_a_client_error(client, otel):
    before = _counter_points(otel).get(("unmatched", "client_error"), 0)
    r = client.post("/search", content=b"x" * (MAX_BODY_BYTES + 1), headers={"Content-Type": "application/json"})
    assert r.status_code == 413
    assert _counter_points(otel)[("unmatched", "client_error")] == before + 1


def test_retrieval_duration_is_recorded(client, otel):
    _post(client, "/search", {"query": "junction boxes"})
    names = {
        m.name for rm in otel.metrics.get_metrics_data().resource_metrics for sm in rm.scope_metrics for m in sm.metrics
    }
    assert "rag.retrieval.duration" in names


def test_log_record_carries_the_spans_trace_id(client, otel):
    r = _post(client, "/search", {"query": "junction boxes"})
    records = [lr for lr in otel.logs.get_finished_logs() if lr.log_record.body == "retrieved"]
    assert records
    assert format(records[-1].log_record.trace_id, "032x") == r.headers["X-Trace-Id"]
    retrieve = next(s for s in otel.spans.get_finished_spans() if s.name == "rag.retrieve")
    assert records[-1].log_record.span_id == retrieve.context.span_id


def test_every_response_has_a_trace_id(client):
    for r in (client.get("/healthz"), client.get("/readyz"), _post(client, "/search", {"query": "x"}, key="no")):
        assert len(r.headers["X-Trace-Id"]) == 32


def test_canary_key_is_in_no_span_metric_or_log(client, otel):
    _post(client, "/search", {"query": "junction boxes"})
    _post(client, "/chat", {"session_id": "s3", "message": "INV-70481?"})
    _post(client, "/search", {"query": "x"}, key=CANARY + "-wrong")
    client.get("/version", headers={"X-API-Key": CANARY})
    exported = [s.to_json() for s in otel.spans.get_finished_spans()]
    exported.append(otel.metrics.get_metrics_data().to_json())
    exported += [lr.to_json() for lr in otel.logs.get_finished_logs()]
    assert exported and not any(CANARY in text for text in exported)


def test_json_log_line_has_trace_and_span_ids():
    record = logging.LogRecord("ragapi", logging.INFO, __file__, 1, "retrieved", None, None)
    record.results = 3
    with telemetry.tracer.start_as_current_span("t") as span:
        line = json.loads(telemetry.JsonFormatter().format(record))
    assert line["trace_id"] == format(span.get_span_context().trace_id, "032x")
    assert line["span_id"] == format(span.get_span_context().span_id, "016x")
    assert line["results"] == 3 and line["message"] == "retrieved"


def test_exporters_follow_the_endpoint_variables():
    assert not telemetry._exports("TRACES", {})
    assert telemetry._exports("TRACES", {"OTEL_EXPORTER_OTLP_ENDPOINT": "http://collector:4318"})
    assert telemetry._exports("LOGS", {"OTEL_EXPORTER_OTLP_LOGS_ENDPOINT": "http://collector:4318/v1/logs"})
    assert not telemetry._exports("METRICS", {"OTEL_EXPORTER_OTLP_LOGS_ENDPOINT": "http://c:4318/v1/logs"})


def test_with_no_otel_variables_nothing_is_exported_and_nothing_errors():
    """A fresh process, so the app's own configure_from_env really runs."""
    script = textwrap.dedent("""
        import warnings
        from fastapi.testclient import TestClient
        from opentelemetry import metrics, trace
        from opentelemetry.logs import get_logger_provider
        from opentelemetry.sdk.logs import LoggerProvider
        from opentelemetry.sdk.metrics import MeterProvider
        from ragapi.app import MAX_BODY_BYTES, create_app

        warnings.simplefilter("error")
        with TestClient(create_app()) as c:
            assert c.get("/readyz").status_code == 200
            r = c.post("/search", json={"query": "junction boxes"})
            assert r.status_code == 200 and len(r.headers["X-Trace-Id"]) == 32
        assert trace.get_tracer_provider()._active_span_processor._span_processors == ()
        assert not isinstance(metrics.get_meter_provider(), MeterProvider)
        assert not isinstance(get_logger_provider(), LoggerProvider)
        print("NOTHING EXPORTED")
    """)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("RAG_", "OTEL_", "GEMINI_"))}
    result = subprocess.run(
        [sys.executable, "-c", script], env=env, cwd=ROOT, capture_output=True, text=True, timeout=120
    )
    assert result.returncode == 0, result.stderr
    assert "NOTHING EXPORTED" in result.stdout
