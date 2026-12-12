#!/usr/bin/env bash
# Build the image for this machine's CPU, run it once as a self-test, and save
# it as a tar whose sha256 every later step checks.
# Writes: <outdir>/image.tar, image.tar.sha256, image-size.txt
# Optional env: GIT_SHA (baked into the image for /version).
source "$(dirname "$0")/lib.sh"
need docker

log "building $IMAGE"
docker buildx build --load \
  --build-arg "GIT_SHA=${GIT_SHA:-unknown}" \
  --tag "$IMAGE" \
  "$ROOT"

# Self-test: same restrictions as the cluster (read-only root, scratch
# volumes only, no network, no published port).
cid=$(docker run --detach --read-only --network none \
  --tmpfs /tmp:size=16m --tmpfs /data:size=64m \
  --cap-drop ALL --security-opt no-new-privileges \
  "$IMAGE")
trap 'docker rm --force "$cid" >/dev/null 2>&1 || true' EXIT

ok=""
for _ in $(seq 1 30); do
  if docker exec "$cid" python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=2)" 2>/dev/null; then
    ok=yes
    break
  fi
  sleep 1
done
if [ -z "$ok" ]; then
  docker logs "$cid" >&2 || true
  die "/healthz did not answer within 30 s"
fi

uid=$(docker exec "$cid" python -c "import os; print(os.getuid())")
[ "$uid" = "10001" ] || die "container runs as uid $uid, expected 10001"
log "self-test passed: /healthz answered, uid $uid"

docker save "$IMAGE" --output "$TAR"
sha256_of "$TAR" > "$TAR.sha256"
docker image inspect --format '{{.Size}}' "$IMAGE" > "$OUT/image-size.txt"
log "image size: $(( $(cat "$OUT/image-size.txt") / 1048576 )) MiB"
log "image tar sha256: $(cat "$TAR.sha256")"
