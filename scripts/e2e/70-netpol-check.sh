#!/usr/bin/env bash
# Prove the NetworkPolicies are enforced, both ways, on a running pod:
#   1. a rag-client pod reaches the API on 8000;
#   2. a pod without the rag-client label does not, although its own egress
#      to the API and to DNS is open: a temporary policy made here opens it
#      for pods labelled netpol-check=egress-open, so only the API's ingress
#      rule can refuse it (without that, the namespace's egress deny would
#      refuse it first and the test would prove nothing about ingress);
#   3. control for 2: a pod with the same labels reaches kube-dns on 53, so
#      the temporary policy is in force for it (under the namespace's default
#      deny alone it could reach nothing);
#   4. control for 2: the same pod with the rag-client label added reaches
#      the API, so 2 failed because of the label the ingress rule checks;
#   5. a rag-client pod cannot reach kube-dns on 9153: the same peer the DNS
#      rule allows, on a port it does not, and a pod-network target with no
#      ingress policy of its own, so only our egress policy can refuse it;
#   6. control for 5: the same connection from a namespace with no policy
#      succeeds, so 5 failed because of the policy and not the network;
#   7. a rag-client pod cannot reach kubernetes.default.svc:443;
#   8. control for 7, from the no-policy namespace;
#   9. a rag-client pod in another namespace cannot reach the API (the
#      ingress rule admits same-namespace clients only).
# Every probe waits 5 seconds before it connects, controls included, so each
# test and its control differ in one thing only (lib.sh says why). All nine
# run; the script then fails if any did not give the expected result. The
# temporary policy and the probe namespace are deleted on exit.
source "$(dirname "$0")/lib.sh"
need kubectl

probe_ns=rag-netpol-probe
k create namespace "$probe_ns" --dry-run=client -o yaml | k apply -f - >/dev/null
# A failed delete is shown, not hidden; a temporary policy left behind would
# keep egress open for its label, so that one also fails the run.
cleanup() {
  local rc=$?
  kn delete networkpolicy netpol-check-egress-open --ignore-not-found >/dev/null ||
    { printf 'FAIL: could not delete the temporary policy netpol-check-egress-open\n' >&2; rc=1; }
  k delete namespace "$probe_ns" --wait=false >/dev/null ||
    printf 'WARNING: could not delete namespace %s\n' "$probe_ns" >&2
  exit "$rc"
}
trap cleanup EXIT

# Test only: egress to the API and to DNS for pods labelled
# netpol-check=egress-open. It grants no ingress to anything.
kn apply -f - >/dev/null <<'POLICY'
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: netpol-check-egress-open
spec:
  podSelector:
    matchLabels:
      netpol-check: egress-open
  policyTypes: ["Egress"]
  egress:
    - to:
        - podSelector:
            matchLabels:
              app.kubernetes.io/name: rag-api
      ports:
        - port: 8000
          protocol: TCP
    - to:
        - namespaceSelector:
            matchLabels:
              kubernetes.io/metadata.name: kube-system
          podSelector:
            matchLabels:
              k8s-app: kube-dns
      ports:
        - port: 53
          protocol: UDP
        - port: 53
          protocol: TCP
POLICY

failed=0
expect() {
  local want=$1 got=$2 what=$3
  if [ "$got" = "$want" ]; then
    log "ok: $what ($got)"
  else
    log "FAIL: $what: expected $want, got ${got:-nothing}"
    failed=$((failed + 1))
  fi
}

client='{"rag-client": "true"}'
plain='{"netpol-check": "unlabelled"}'
open_out='{"netpol-check": "egress-open"}'
open_out_client='{"netpol-check": "egress-open", "rag-client": "true"}'
dns=kube-dns.kube-system.svc

expect Succeeded "$(run_probe "$NS" np-client-api "$client" rag-api 8000)" "1. rag-client pod reaches the API on 8000"
expect Failed "$(run_probe "$NS" np-open-api "$open_out" rag-api 8000)" "2. pod without rag-client, egress open, cannot reach the API"
expect Succeeded "$(run_probe "$NS" np-open-dns "$open_out" "$dns" 53)" "3. control: the same labels reach $dns:53, so the egress is open"
expect Succeeded "$(run_probe "$NS" np-open-client-api "$open_out_client" rag-api 8000)" "4. control: the same pod with rag-client reaches the API"
expect Failed "$(run_probe "$NS" np-client-dns-metrics "$client" "$dns" 9153)" "5. rag-client pod cannot reach $dns:9153"
expect Succeeded "$(run_probe "$probe_ns" np-control-dns-metrics "$plain" "$dns" 9153)" "6. control: no-policy namespace reaches $dns:9153"
expect Failed "$(run_probe "$NS" np-client-apiserver "$client" kubernetes.default.svc 443)" "7. rag-client pod cannot reach kubernetes.default.svc:443"
expect Succeeded "$(run_probe "$probe_ns" np-control-apiserver "$plain" kubernetes.default.svc 443)" "8. control: no-policy namespace reaches kubernetes.default.svc:443"
expect Failed "$(run_probe "$probe_ns" np-foreign-client "$client" "rag-api.$NS.svc" 8000)" "9. rag-client pod in another namespace cannot reach the API"

[ "$failed" -eq 0 ] || die "$failed of 9 NetworkPolicy checks failed"
log "NetworkPolicy check passed"
