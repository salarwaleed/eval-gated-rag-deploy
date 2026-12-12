#!/usr/bin/env bash
# Install pinned CLI tools from tools.lock into a folder (Linux amd64, for CI).
#
#   scripts/install-tools.sh <dest-dir> <tool> [<tool> ...]
#
# For each tool: download the linux_amd64 url, refuse to go on unless its
# sha256 equals tools.lock, then unpack the one binary into <dest-dir>.
# Every tool must be at least 14 days old (its "released" date in tools.lock),
# the age rule. Trivy also needs its release signature verified with cosign
# (installed from tools.lock first) and refuses known-bad versions.
set -euo pipefail

if [ "$#" -lt 2 ]; then
  echo "usage: $(basename "$0") <dest-dir> <tool> [<tool> ...]" >&2
  exit 2
fi

dest=$1
shift
root=$(cd "$(dirname "$0")/.." && pwd)
lock="$root/tools.lock"
mkdir -p "$dest"
dest=$(cd "$dest" && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

die() { echo "install-tools: FAIL: $*" >&2; exit 1; }

# Print "<field>" of tools.lock's [<tool>] table; linux_amd64 fields as
# url / sha256. Python's tomllib reads the file, so no TOML is parsed by hand.
field() {
  python3 - "$lock" "$1" "$2" <<'EOF'
import sys, tomllib
lock, tool, key = sys.argv[1:]
with open(lock, "rb") as f:
    table = tomllib.load(f)[tool]
value = table["linux_amd64"][key] if key in ("url", "sha256") else table.get(key, "")
print(value)
EOF
}

fetch_verified() {
  local tool=$1 url sha file got
  url=$(field "$tool" url)
  sha=$(field "$tool" sha256)
  [ -n "$url" ] && [ -n "$sha" ] || die "$tool has no linux_amd64 entry in tools.lock"
  file="$work/$(basename "$url")"
  curl --fail --silent --show-error --location --proto '=https' --tlsv1.2 -o "$file" "$url"
  got=$(sha256sum "$file" | cut -d' ' -f1)
  [ "$got" = "$sha" ] || die "$tool: sha256 $got does not match tools.lock $sha"
  printf '%s\n' "$file"
}

install_binary() {
  local name=$1 src=$2
  install -m 0755 "$src" "$dest/$name"
}

install_tool() {
  local tool=$1 version file
  version=$(field "$tool" version)
  age_check "$tool" "$version"
  if [ "$tool" = trivy ]; then
    trivy_checks "$version"
  fi
  file=$(fetch_verified "$tool")
  case "$tool" in
    terraform|tflint)
      unzip -q -o "$file" "$tool" -d "$work/$tool"
      install_binary "$tool" "$work/$tool/$tool" ;;
    kubeconform|kustomize|actionlint|gitleaks)
      mkdir -p "$work/$tool"
      tar -xzf "$file" -C "$work/$tool" "$tool"
      install_binary "$tool" "$work/$tool/$tool" ;;
    hadolint|kind|kubectl|cosign)
      install_binary "$tool" "$file" ;;
    trivy)
      verify_trivy_signature "$file" "$version"
      mkdir -p "$work/trivy"
      tar -xzf "$file" -C "$work/trivy" trivy
      install_binary trivy "$work/trivy/trivy" ;;
    *)
      die "no install rule for $tool" ;;
  esac
  echo "install-tools: $tool $version installed (sha256 verified)"
}

age_check() {
  local tool=$1 version=$2 released old_enough
  released=$(field "$tool" released)
  [[ "$released" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}$ ]] || die "$tool has no released date in tools.lock"
  old_enough=$(date -u -d "$released + 14 days" +%F)
  if [[ "$(date -u +%F)" < "$old_enough" ]]; then
    die "$tool $version was released $released; the 14-day age rule allows it from $old_enough"
  fi
}

trivy_checks() {
  case "$1" in
    0.69.4|0.69.5|0.69.6) die "trivy $1 is a known-compromised release" ;;
  esac
}

# Keyless sigstore check, as Trivy's own docs give it: the bundle must be
# signed by Trivy's release workflow for exactly this tag.
verify_trivy_signature() {
  local file=$1 version=$2 url
  [ -x "$dest/cosign" ] || install_tool cosign
  url=$(field trivy url)
  curl --fail --silent --show-error --location --proto '=https' --tlsv1.2 \
    -o "$file.sigstore.json" "$url.sigstore.json"
  "$dest/cosign" verify-blob "$file" \
    --bundle "$file.sigstore.json" \
    --certificate-oidc-issuer https://token.actions.githubusercontent.com \
    --certificate-identity "https://github.com/aquasecurity/trivy/.github/workflows/reusable-release.yaml@refs/tags/v$version" \
    || die "trivy $version: release signature did not verify"
  echo "install-tools: trivy $version release signature verified"
}

for tool in "$@"; do
  install_tool "$tool"
done
