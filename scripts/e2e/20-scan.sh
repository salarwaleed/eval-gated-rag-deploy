#!/usr/bin/env bash
# Trivy image scan of the saved tar, failing closed.
#
# Trivy can report zero findings because it found nothing to scan (a bad tar,
# a failed database download). So after the scan this script fails unless:
# the OS family was detected, at least one package was found, the
# vulnerability database is under 48 hours old, and Trivy exited 0 or 1.
# Gate: any HIGH or CRITICAL with a fix available (--ignore-unfixed means an
# unfixed HIGH or CRITICAL can still ship; docs/security.md says so). A second,
# report-only run without --ignore-unfixed records every HIGH and CRITICAL,
# fixed or not, so what may ship is on record; it never fails the gate.
# Writes: <outdir>/trivy-image.json (the gate), trivy-image-all.json (report
# only), sbom.cdx.json (packages; no vulnerabilities)
source "$(dirname "$0")/lib.sh"
need trivy jq
verify_tar

report="$OUT/trivy-image.json"
rm -f "$report"

set +e
trivy image --input "$TAR" \
  --scanners vuln \
  --severity HIGH,CRITICAL \
  --ignore-unfixed \
  --list-all-pkgs \
  --format json --output "$report" \
  --exit-code 1
rc=$?
set -e
log "trivy exit code: $rc"
case "$rc" in
  0|1) ;;
  *) die "trivy failed to run (exit $rc); not a scan result" ;;
esac

[ -s "$report" ] || die "trivy wrote no report"

os_family=$(jq -r '.Metadata.OS.Family // ""' "$report")
packages=$(jq '[.Results[]?.Packages[]?] | length' "$report")
findings=$(jq '[.Results[]?.Vulnerabilities[]?] | length' "$report")
db_updated=$(trivy version --format json | jq -r '.VulnerabilityDB.UpdatedAt // ""')
db_age_hours=$(jq -rn --arg t "$db_updated" \
  '($t | sub("\\.[0-9]+"; "") | fromdateiso8601) as $u | ((now - $u) / 3600 | floor)' 2>/dev/null || echo "")

log "os family: ${os_family:-none}; packages: $packages; HIGH/CRITICAL fixable: $findings; db updated: ${db_updated:-unknown} (${db_age_hours:-?} h)"

[ -n "$os_family" ] || die "no OS detected in the image: the scan saw nothing"
[ "$packages" -gt 0 ] || die "no packages found in the image: the scan saw nothing"
[ -n "$db_age_hours" ] || die "could not read the vulnerability database date"
[ "$db_age_hours" -lt 48 ] || die "vulnerability database is $db_age_hours h old (limit 48)"

if [ "$findings" -gt 0 ]; then
  jq -r '.Results[]?.Vulnerabilities[]? | "\(.Severity) \(.VulnerabilityID) \(.PkgName) \(.InstalledVersion) -> \(.FixedVersion)"' "$report" >&2
fi

# Report only, with the database the gate just used. It must run and write a
# report, or the scan job fails; its count never does.
all_report="$OUT/trivy-image-all.json"
rm -f "$all_report"
trivy image --input "$TAR" \
  --scanners vuln \
  --severity HIGH,CRITICAL \
  --skip-db-update \
  --format json --output "$all_report" \
  --exit-code 0 || die "the report-only scan failed to run"
[ -s "$all_report" ] || die "the report-only scan wrote no report"
all_findings=$(jq '[.Results[]?.Vulnerabilities[]?] | length' "$all_report")
unfixed=$(jq '[.Results[]?.Vulnerabilities[]? | select((.FixedVersion // "") == "")] | length' "$all_report")
log "full report (not gated): $all_findings HIGH/CRITICAL, $unfixed of them with no fix yet: $all_report"

[ "$rc" -eq 0 ] || die "$findings HIGH or CRITICAL finding(s) with a fix available"

trivy image --input "$TAR" --format cyclonedx --output "$OUT/sbom.cdx.json"
log "scan passed; SBOM written"
