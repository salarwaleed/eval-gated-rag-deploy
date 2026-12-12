#!/usr/bin/env bash
# Delete the kind cluster and the run's API key file.
source "$(dirname "$0")/lib.sh"
need kind

kind delete cluster --name "$CLUSTER"
rm -f "$KEY_FILE"
log "cluster $CLUSTER deleted"
