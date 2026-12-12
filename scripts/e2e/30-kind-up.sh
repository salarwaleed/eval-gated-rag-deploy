#!/usr/bin/env bash
# Create the kind cluster (node image pinned in kind-config.yaml, nothing
# published on the host) and load the image tar into it.
source "$(dirname "$0")/lib.sh"
need kind kubectl
verify_tar

log "creating kind cluster $CLUSTER"
kind create cluster --name "$CLUSTER" \
  --config "$ROOT/deploy/k8s/overlays/kind/kind-config.yaml" \
  --wait 180s
k get nodes -o wide

log "loading image tar into the node"
kind load image-archive "$TAR" --name "$CLUSTER"
log "cluster ready"
