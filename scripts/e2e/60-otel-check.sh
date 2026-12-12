#!/usr/bin/env bash
# Prove telemetry reaches the collector, polling up to 90 seconds:
#   1. the smoke request's trace id is on a span named rag.retrieve;
#   2. the same trace id is on a log record (trace and log correlation);
#   3. the request counter on the collector's :8889/metrics, fetched from
#      inside the cluster, is at least the number of smoke requests;
#   4. the API key appears nowhere in the collector's log: every snapshot that
#      kubectl fetched is searched. A failed fetch fails the check: whatever it
#      printed is searched for the key and kept, its error text is not.
# Optional env: REQUEST_COUNTER (Prometheus name of the app's request counter).
# Writes: <outdir>/collector.log (the last good snapshot), collector-logs.err,
#         collector-metrics.txt; collector.log.new (a failed fetch's output)
source "$(dirname "$0")/lib.sh"
need kubectl jq

counter=${REQUEST_COUNTER:-rag_requests_total}
result="$OUT/smoke-result.json"
[ -s "$result" ] || die "missing $result; run 50-smoke.sh first"
trace_id=$(jq -r '.trace_id' "$result")
requests=$(jq -r '.requests' "$result")
[[ "$trace_id" =~ ^[0-9a-f]{32}$ ]] || die "smoke result has no valid trace id"
api_key >/dev/null # dies if 40-deploy.sh has not made the key

span_found="" log_found="" metric_ok=""
rm -f "$OUT/collector.log" "$OUT/collector.log.new"
for _ in $(seq 1 18); do
  # stderr goes to its own file and is never searched. A failed fetch may
  # still have printed part of the log, so its output is searched and kept,
  # and the check stops: a log it could not read whole is not a pass.
  if ! kn logs deployment/otel-collector > "$OUT/collector.log.new" 2> "$OUT/collector-logs.err"; then
    if key_found "$KEY_FILE" "$OUT/collector.log.new"; then die "the API key appears in the collector's log"; fi
    die "kubectl logs failed (see collector-logs.err; its output is in collector.log.new); cannot check the whole log for the key"
  fi
  mv "$OUT/collector.log.new" "$OUT/collector.log"
  if key_found "$KEY_FILE" "$OUT/collector.log"; then die "the API key appears in the collector's log"; fi

  # The debug exporter prints "Trace ID : <id>" then "Name : <span>" inside
  # each "Span #n" block, and "Trace ID: <id>" inside each "LogRecord #n".
  if awk -v t="$trace_id" '
      /Span #/ { tid = ""; inspan = 1; next }
      /LogRecord #/ { inspan = 0 }
      inspan && /Trace ID/ { tid = $NF }
      inspan && /^ *Name *:/ && tid == t && $NF == "rag.retrieve" { found = 1 }
      END { exit !found }' "$OUT/collector.log"; then
    span_found=yes
  fi
  if awk -v t="$trace_id" '
      /LogRecord #/ { inlog = 1; next }
      /Span #/ { inlog = 0 }
      inlog && /Trace ID/ && $NF == t { found = 1 }
      END { exit !found }' "$OUT/collector.log"; then
    log_found=yes
  fi

  if [ -z "$metric_ok" ]; then
    k -n "$NS" delete pod otel-metrics-probe --ignore-not-found >/dev/null
    probe_pod_json otel-metrics-probe '{"rag-client": "true"}' \
      '["python", "-c", "import urllib.request; print(urllib.request.urlopen(\"http://otel-collector:8889/metrics\", timeout=5).read().decode())"]' \
      | kn apply -f - >/dev/null
    kn wait --for=jsonpath='{.status.phase}'=Succeeded pod/otel-metrics-probe --timeout=60s >/dev/null 2>&1 || true
    kn logs otel-metrics-probe > "$OUT/collector-metrics.txt" 2>&1 || true
    kn delete pod otel-metrics-probe --wait=false >/dev/null 2>&1 || true
    total=$(awk -v c="$counter" '$1 == c || index($1, c "{") == 1 { s += $NF } END { printf "%d", s }' "$OUT/collector-metrics.txt")
    if [ "$total" -ge "$requests" ]; then metric_ok=yes; fi
  fi

  [ -n "$span_found" ] && [ -n "$log_found" ] && [ -n "$metric_ok" ] && break
  sleep 5
done

[ -s "$OUT/collector.log" ] || die "the collector's log is empty; cannot check it for the key"
log "check 4: API key absent from every fetched snapshot of the collector's log"
[ -n "$span_found" ] || die "check 1: no span rag.retrieve with trace id $trace_id"
log "check 1: span rag.retrieve carries trace id $trace_id"
[ -n "$log_found" ] || die "check 2: no log record with trace id $trace_id"
log "check 2: a log record carries the same trace id"
[ -n "$metric_ok" ] || die "check 3: $counter below $requests (or missing) on the collector's metrics"
log "check 3: $counter >= $requests smoke requests"
