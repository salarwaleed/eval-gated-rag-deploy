#!/usr/bin/env bash
# Create the namespace, the API-key Secret and the kind overlay, then wait for
# both Deployments.
#
# The key is random, made here, masked at once in GitHub Actions, sent to
# kubectl on stdin (never on a command line), and kept in <outdir>/.api-key
# (mode 600) for the later checks. That file is never uploaded.
source "$(dirname "$0")/lib.sh"
need kubectl openssl

umask 077
key=$(openssl rand -hex 32)
if [ "${GITHUB_ACTIONS:-}" = "true" ]; then
  echo "::add-mask::$key"
fi
printf '%s' "$key" > "$KEY_FILE"

k apply -f "$ROOT/deploy/k8s/base/namespace.yaml"
kn delete secret rag-api-key --ignore-not-found >/dev/null
printf '%s' "$key" | kn create secret generic rag-api-key --from-file=key=/dev/stdin >/dev/null
unset key
log "API-key Secret created"

# Render the overlay and point its one placeholder image at ours. kustomize
# will not take an absolute path as a base, so the name is swapped in the
# rendered text, and the count is checked.
rendered="$OUT/rendered-kind.yaml"
k kustomize "$ROOT/deploy/k8s/overlays/kind" > "$rendered.tmp"
expected=$(grep -c "image: $OVERLAY_IMAGE\$" "$rendered.tmp" || true)
[ "$expected" -eq 2 ] || die "expected 2 placeholder images (API and smoke Job), found $expected"
sed "s|image: $OVERLAY_IMAGE\$|image: $IMAGE|" "$rendered.tmp" > "$rendered"
rm -f "$rendered.tmp"

k apply -f "$rendered"
# The collector image comes from Docker Hub, and a cold pull on a fresh node
# has taken over 3 minutes; rag-api's image is already loaded into kind.
kn rollout status deployment/otel-collector --timeout=300s
kn rollout status deployment/rag-api --timeout=180s
ready=$(kn get deployment rag-api -o jsonpath='{.status.readyReplicas}')
[ "$ready" = "2" ] || die "rag-api has ${ready:-0} ready replicas, expected 2"
log "deployed: rag-api 2/2 ready, collector ready"
