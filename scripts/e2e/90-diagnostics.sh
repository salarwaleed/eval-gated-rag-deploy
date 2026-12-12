#!/usr/bin/env bash
# Collect what is needed to find why a run failed, from an allow-list of
# commands only: get and describe of pods, deployments, jobs, events and
# network policies; container logs; `kind export logs`. Never `get secret`,
# never env or printenv in a pod. Before the bundle is uploaded, it is
# searched for the API key; if the key is found or the search cannot finish,
# the bundle is deleted and the script fails.
# Writes: <outdir>/diagnostics/ (the only folder CI uploads)
source "$(dirname "$0")/lib.sh"
need kubectl kind

dir="$OUT/diagnostics"
patterns="$OUT/.key-patterns"
# Fail closed: on any exit before the key check has finished cleanly (a grep
# error, a failed write, the key found), the bundle is deleted, so a failed
# check can never leave a folder for CI to upload. The pattern file always goes.
checked=no
trap '[ "$checked" = yes ] || rm -rf "$dir"; rm -f "$patterns"' EXIT
rm -rf "$dir"
mkdir -p "$dir"

run() {
  local file=$1
  shift
  "$@" > "$dir/$file" 2>&1 || echo "(command failed: exit $?)" >> "$dir/$file"
}

run nodes.txt k get nodes -o wide
run pods.txt kn get pods -o wide
run pods-describe.txt kn describe pods
run deployments.txt kn describe deployments
run jobs.txt kn describe jobs
run networkpolicies.txt kn describe networkpolicies
run events.txt kn get events --sort-by=.lastTimestamp
run events-all-namespaces.txt k get events -A --sort-by=.lastTimestamp
for pod in $(kn get pods -o jsonpath='{.items[*].metadata.name}' 2>/dev/null); do
  run "logs-$pod.txt" kn logs "$pod" --all-containers --prefix
  run "logs-$pod-previous.txt" kn logs "$pod" --all-containers --prefix --previous
done
kind export logs "$dir/kind" --name "$CLUSTER" > /dev/null 2>&1 || echo "kind export logs failed" > "$dir/kind-export-failed.txt"

if [ -s "$KEY_FILE" ]; then
  # Search for the key as written and in base64, the form a Secret's data
  # uses. Both go in a pattern file (mode 600, outside the bundle), so neither
  # is ever on a command line.
  (umask 077 && { cat "$KEY_FILE"; printf '\n'; base64 < "$KEY_FILE" | tr -d '\n'; printf '\n'; } > "$patterns")
  if key_found "$patterns" "$dir"; then
    die "the API key was found in the diagnostics bundle; bundle deleted, nothing to upload"
  fi
  rm -f "$patterns"
  log "API key absent from the diagnostics bundle, plain and base64"
else
  log "no API key was created in this run; nothing to search for"
fi
checked=yes
log "diagnostics written to $dir"
