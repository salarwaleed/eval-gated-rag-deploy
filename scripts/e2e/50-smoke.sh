#!/usr/bin/env bash
# Start the suspended smoke Job, wait for it, and check parity: the retrieval
# metrics the deployed pods give on the golden set must equal the metrics the
# eval gate passed (<outdir>/eval-results.json, from the eval job or the PC).
#
# Contract with `python -m ragapi.smoke`: it exits non-zero if any smoke check
# fails, and its LAST stdout line is one JSON object:
#   {"trace_id": "<32 hex>", "requests": <int>, "metrics": {<scope>: {<metric>: <number>}}}
# where "metrics" has the same shape as eval-results.json's "metrics".
# Writes: <outdir>/smoke.log, smoke-result.json
source "$(dirname "$0")/lib.sh"
need kubectl jq

expected="$OUT/eval-results.json"
[ -s "$expected" ] || die "missing $expected (the eval gate's results)"

kn patch job rag-smoke --type=merge -p '{"spec":{"suspend":false}}' >/dev/null
log "smoke Job started"

status=""
for _ in $(seq 1 150); do
  if [ "$(kn get job rag-smoke -o jsonpath='{.status.succeeded}')" = "1" ]; then status=complete; break; fi
  if [ "$(kn get job rag-smoke -o jsonpath='{.status.failed}')" = "1" ]; then status=failed; break; fi
  sleep 2
done
kn logs job/rag-smoke > "$OUT/smoke.log" 2>&1 || true
cat "$OUT/smoke.log"
[ "$status" = "complete" ] || die "smoke Job ${status:-timed out}"

tail -n 1 "$OUT/smoke.log" | jq -e 'type == "object" and has("metrics") and has("trace_id")' >/dev/null \
  || die "last line of the smoke output is not the result object"
tail -n 1 "$OUT/smoke.log" > "$OUT/smoke-result.json"

# Parity: every scope and metric the smoke run reports must equal the gated
# value, and at least the "overall" scope must be there.
jq -e -n --slurpfile got "$OUT/smoke-result.json" --slurpfile want "$expected" '
  ($got[0].metrics) as $g | ($want[0].metrics) as $w
  | ($g | has("overall"))
    and ([$g | to_entries[] | .key as $s | .value | to_entries[]
          | .value == $w[$s][.key]] | all)
' >/dev/null || {
  jq -n --slurpfile got "$OUT/smoke-result.json" --slurpfile want "$expected" \
    '{deployed: $got[0].metrics, gated: $want[0].metrics}' >&2
  die "parity: deployed metrics differ from the gated eval results"
}
log "smoke passed; parity holds: $(jq -c '.metrics.overall' "$OUT/smoke-result.json")"
