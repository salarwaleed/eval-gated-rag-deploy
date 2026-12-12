#!/usr/bin/env bash
# Rolling restart under load: a client pod sends requests through the Service
# for the whole restart; zero failures are expected with maxUnavailable: 0,
# the readiness probe and the preStop pause.
# Optional env: LOAD_SECONDS (default 120; must outlast the rollout).
source "$(dirname "$0")/lib.sh"
need kubectl jq

seconds=${LOAD_SECONDS:-120}
code="import time, urllib.request
ok = fail = 0
end = time.monotonic() + ${seconds}
while time.monotonic() < end:
    try:
        urllib.request.urlopen('http://rag-api:8000/healthz', timeout=2).read()
        ok += 1
    except Exception:
        fail += 1
    time.sleep(0.1)
print(f'ok={ok} fail={fail}')"
cmd=$(jq -cn --arg c "$code" '["python", "-c", $c]')

kn delete pod rollout-load --ignore-not-found >/dev/null
probe_pod_json rollout-load '{"rag-client": "true"}' "$cmd" | kn apply -f - >/dev/null
kn wait --for=jsonpath='{.status.phase}'=Running pod/rollout-load --timeout=60s >/dev/null

log "restarting rag-api under load"
kn rollout restart deployment/rag-api
kn rollout status deployment/rag-api --timeout=240s
[ "$(kn get pod rollout-load -o jsonpath='{.status.phase}')" = "Running" ] \
  || die "load ended before the rollout finished; raise LOAD_SECONDS"

kn wait --for=jsonpath='{.status.phase}'=Succeeded pod/rollout-load --timeout="$((seconds + 60))s" >/dev/null
line=$(kn logs rollout-load | tail -n 1)
kn delete pod rollout-load --wait=false >/dev/null
log "load result: $line"
[[ "$line" =~ ^ok=([0-9]+)\ fail=([0-9]+)$ ]] || die "unexpected load output: $line"
[ "${BASH_REMATCH[1]}" -gt 0 ] || die "no request succeeded"
[ "${BASH_REMATCH[2]}" -eq 0 ] || die "${BASH_REMATCH[2]} request(s) failed during the rolling restart"
log "rolling restart: zero failed requests"
