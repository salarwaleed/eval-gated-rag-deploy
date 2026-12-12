"""OpenTelemetry: traces, metrics and logs, configured only by the standard OTEL_* variables.

- A tracer provider is always installed (unless OTEL_SDK_DISABLED=true), so every
  request has a real trace id for the X-Trace-Id header and the JSON log lines.
  Without an exporter it records nothing beyond the request.
- Each signal is exported over OTLP/HTTP only when OTEL_EXPORTER_OTLP_ENDPOINT, or
  that signal's own OTEL_EXPORTER_OTLP_<SIGNAL>_ENDPOINT, is set. With none set,
  nothing is exported and nothing tries to connect.
- No header, request body or answer text is ever put on a span, metric or log
  record. Header capture (OTEL_INSTRUMENTATION_HTTP_CAPTURE_HEADERS_*) stays off.

Metric names: `rag.requests` (counter; attributes `http.route` and `outcome`) and
`rag.retrieval.duration` (histogram, seconds). A Prometheus exporter shows them as
`rag_requests_total` and `rag_retrieval_duration_seconds`.
"""

import json
import logging
import os
import sys
from collections.abc import Mapping, Sequence

from opentelemetry import metrics, trace
from opentelemetry.logs import set_logger_provider
from opentelemetry.sdk.logs import LoggerProvider, LogRecordProcessor
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import MetricReader, PeriodicExportingMetricReader
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import SpanProcessor, TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

SERVICE_NAME = "ragapi"
LOGGER_NAME = "ragapi"

tracer = trace.get_tracer(SERVICE_NAME)
_meter = metrics.get_meter(SERVICE_NAME)
REQUESTS = _meter.create_counter("rag.requests", unit="{request}", description="API requests by route and outcome")
RETRIEVAL_DURATION = _meter.create_histogram("rag.retrieval.duration", unit="s", description="Time spent in retrieval")

_configured = False


def _exports(signal: str, env: Mapping[str, str]) -> bool:
    return bool(env.get("OTEL_EXPORTER_OTLP_ENDPOINT") or env.get(f"OTEL_EXPORTER_OTLP_{signal}_ENDPOINT"))


def configure(
    span_processors: Sequence[SpanProcessor] = (),
    metric_readers: Sequence[MetricReader] = (),
    log_processors: Sequence[LogRecordProcessor] = (),
) -> None:
    """Installs the global providers. Once per process: OpenTelemetry does not
    allow a global provider to be replaced, so later calls do nothing."""
    global _configured
    if _configured:
        return
    _configured = True
    resource = Resource.create({"service.name": SERVICE_NAME})

    tracer_provider = TracerProvider(resource=resource)
    for processor in span_processors:
        tracer_provider.add_span_processor(processor)
    trace.set_tracer_provider(tracer_provider)

    if metric_readers:
        metrics.set_meter_provider(MeterProvider(resource=resource, metric_readers=list(metric_readers)))

    if log_processors:
        logger_provider = LoggerProvider(resource=resource)
        for processor in log_processors:
            logger_provider.add_log_record_processor(processor)
        set_logger_provider(logger_provider)
        # Imported here: in 0.67b1 this module still imports the deprecated
        # opentelemetry._logs, so it is loaded only when logs are exported.
        from opentelemetry.instrumentation.logging.handler import LoggingHandler

        logging.getLogger(LOGGER_NAME).addHandler(LoggingHandler(logger_provider=logger_provider))


def configure_from_env(env: Mapping[str, str] | None = None) -> None:
    env = os.environ if env is None else env
    if env.get("OTEL_SDK_DISABLED", "").strip().lower() == "true":
        return
    span_processors, metric_readers, log_processors = [], [], []
    if _exports("TRACES", env):
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

        span_processors.append(BatchSpanProcessor(OTLPSpanExporter()))
    if _exports("METRICS", env):
        from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter

        metric_readers.append(PeriodicExportingMetricReader(OTLPMetricExporter()))
    if _exports("LOGS", env):
        from opentelemetry.exporter.otlp.proto.http.log_exporter import OTLPLogExporter
        from opentelemetry.sdk.logs.export import BatchLogRecordProcessor

        log_processors.append(BatchLogRecordProcessor(OTLPLogExporter()))
    configure(span_processors, metric_readers, log_processors)


class JsonFormatter(logging.Formatter):
    """One JSON object per line, with the current trace and span ids.
    Only the message and the `extra` fields our own code passes are written."""

    EXTRA_FIELDS = ("route", "chunks", "provider", "results", "outcome")

    def format(self, record: logging.LogRecord) -> str:
        ctx = trace.get_current_span().get_span_context()
        line = {"level": record.levelname, "logger": record.name, "message": record.getMessage()}
        if ctx.is_valid:
            line["trace_id"] = format(ctx.trace_id, "032x")
            line["span_id"] = format(ctx.span_id, "016x")
        for field in self.EXTRA_FIELDS:
            if hasattr(record, field):
                line[field] = getattr(record, field)
        return json.dumps(line, sort_keys=True)


def configure_logging() -> None:
    """JSON lines on stdout for the `ragapi` logger. Idempotent."""
    logger = logging.getLogger(LOGGER_NAME)
    logger.setLevel(logging.INFO)
    if not any(isinstance(h.formatter, JsonFormatter) for h in logger.handlers):
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(JsonFormatter())
        logger.addHandler(handler)


def current_trace_id() -> str | None:
    ctx = trace.get_current_span().get_span_context()
    return format(ctx.trace_id, "032x") if ctx.is_valid else None
