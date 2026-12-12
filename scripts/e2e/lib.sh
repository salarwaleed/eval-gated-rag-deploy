# Shared helpers for scripts/e2e/*.sh. Sourced, not run.
#
# Every script takes the same three arguments, so CI and a local rehearsal call
# them the same way:
#   <script> <image> <cluster> <outdir>
#     image    local image name and tag, for example rag-api:sha-abc1234
#     cluster  kind cluster name, for example rag
#     outdir   folder for the image tar, results and logs; created if missing
#
# The scripts detect nothing about the host and contain no host names. Never
# turn on shell command tracing: 40-deploy.sh handles the API key.

set -euo pipefail

if [ "$#" -ne 3 ]; then
  echo "usage: $(basename "$0") <image> <cluster> <outdir>" >&2
  exit 2
fi

IMAGE=$1
CLUSTER=$2
OUT=$3
mkdir -p "$OUT"
OUT=$(cd "$OUT" && pwd)

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
NS=rag
TAR="$OUT/image.tar"
KEY_FILE="$OUT/.api-key"

# Placeholder image name the kind overlay renders; 40-deploy.sh replaces it.
OVERLAY_IMAGE="rag-api:e2e"

log() { printf '[%s] %s\n' "$(date -u +%H:%M:%S)" "$*"; }
die() { printf '[%s] FAIL: %s\n' "$(date -u +%H:%M:%S)" "$*" >&2; exit 1; }

k() { kubectl --context "kind-$CLUSTER" "$@"; }
kn() { kubectl --context "kind-$CLUSTER" -n "$NS" "$@"; }

need() {
  local tool
  for tool in "$@"; do
    command -v "$tool" >/dev/null 2>&1 || die "$tool is not on PATH"
  done
}

sha256_of() {
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$1" | cut -d' ' -f1
  else
    shasum -a 256 "$1" | cut -d' ' -f1
  fi
}

# Stop unless the image tar still has the hash 10-build.sh recorded. CI also
# passes the build job's output as EXPECTED_TAR_SHA256 and both must agree.
verify_tar() {
  [ -s "$TAR" ] || die "image tar missing or empty: $TAR"
  [ -s "$TAR.sha256" ] || die "image tar hash missing: $TAR.sha256"
  local want got
  want=$(cat "$TAR.sha256")
  got=$(sha256_of "$TAR")
  [ "$got" = "$want" ] || die "image tar hash $got does not match recorded $want"
  if [ -n "${EXPECTED_TAR_SHA256:-}" ] && [ "$got" != "$EXPECTED_TAR_SHA256" ]; then
    die "image tar hash $got does not match the build job's $EXPECTED_TAR_SHA256"
  fi
  log "image tar sha256 verified: $got"
}

api_key() {
  [ -s "$KEY_FILE" ] || die "no API key yet; run 40-deploy.sh first"
  cat "$KEY_FILE"
}

# Does any line of a pattern file appear in a file or folder? Returns 0 if
# found, 1 if not. The patterns are read from the file (grep -f), so a key is
# never on a command line. A grep error (exit 2: a missing target, an
# unreadable file) dies: it must never read as "absent".
# Arguments: pattern file, file or folder to search.
key_found() {
  local patterns=$1 target=$2 rc
  [ -s "$patterns" ] || die "pattern file missing or empty: $patterns"
  [ -e "$target" ] || die "nothing to search: $target does not exist"
  set +e
  grep -rqF -f "$patterns" -- "$target"
  rc=$?
  set -e
  case "$rc" in
    0) return 0 ;;
    1) return 1 ;;
    *) die "grep could not search $target (exit $rc)" ;;
  esac
}

# Pod spec fragment every ad-hoc pod uses, so Pod Security "restricted" admits
# it. Arguments: pod name, labels JSON object, command JSON array.
probe_pod_json() {
  cat <<EOF
{
  "apiVersion": "v1",
  "kind": "Pod",
  "metadata": {"name": "$1", "labels": $2},
  "spec": {
    "restartPolicy": "Never",
    "automountServiceAccountToken": false,
    "securityContext": {
      "runAsNonRoot": true, "runAsUser": 10001, "runAsGroup": 10001,
      "seccompProfile": {"type": "RuntimeDefault"}
    },
    "containers": [{
      "name": "probe",
      "image": "$IMAGE",
      "imagePullPolicy": "Never",
      "command": $3,
      "resources": {"requests": {"cpu": "10m", "memory": "32Mi"}, "limits": {"memory": "64Mi"}},
      "securityContext": {
        "runAsNonRoot": true, "runAsUser": 10001, "runAsGroup": 10001,
        "readOnlyRootFilesystem": true, "allowPrivilegeEscalation": false,
        "capabilities": {"drop": ["ALL"]},
        "seccompProfile": {"type": "RuntimeDefault"}
      }
    }]
  }
}
EOF
}

# Python one-liner run inside probe pods: wait, then exit 0 if a TCP
# connection to host:port opens within 5 seconds, 1 otherwise. The image has
# Python and no shell tools, which is the point.
#
# Why the wait: on kind's default network plugin a new pod is not policed in
# its first moments. Until the plugin has the pod's address, its packets pass
# unchecked, and a connection opened then stays open, so a probe that connects
# at once gets through a policy that is in force. See
# https://github.com/kubernetes-sigs/kube-network-policies/issues/452
# Arguments: host, port, seconds to wait before connecting (default 5).
tcp_probe_cmd() {
  printf '["python", "-c", "import socket,sys,time; time.sleep(float(sys.argv[3])); socket.create_connection((sys.argv[1], int(sys.argv[2])), timeout=5)", "%s", "%s", "%s"]' "$1" "$2" "${3:-5}"
}

# Run a probe pod in a namespace to completion; prints Succeeded or Failed.
# The 60-second poll covers the wait, the connect timeout and the pod start.
# An old pod of the same name (a re-run on the same cluster) is deleted first,
# so the phase read below is always this probe's. Callers use $(run_probe ...),
# where errexit does not apply, so each step that must work says so with die;
# the caller then gets no phase, which counts as a failed check.
run_probe() {
  local ns=$1 name=$2 labels=$3 host=$4 port=$5 wait=${6:-5} phase i
  k -n "$ns" delete pod "$name" --ignore-not-found --wait=true --timeout=60s >/dev/null \
    || die "could not delete the old probe pod $name in $ns"
  probe_pod_json "$name" "$labels" "$(tcp_probe_cmd "$host" "$port" "$wait")" | k -n "$ns" apply -f - >/dev/null \
    || die "could not create the probe pod $name in $ns"
  phase=Pending
  for i in $(seq 1 30); do
    phase=$(k -n "$ns" get pod "$name" -o jsonpath='{.status.phase}')
    case "$phase" in Succeeded|Failed) break ;; esac
    sleep 2
  done
  k -n "$ns" delete pod "$name" --wait=false >/dev/null
  printf '%s\n' "$phase"
}
