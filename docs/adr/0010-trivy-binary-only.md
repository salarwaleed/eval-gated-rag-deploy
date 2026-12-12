# 0010. One scanner, Trivy, as a verified binary

Trivy scans the image and the configuration (Terraform, rendered manifests, Dockerfile): one tool and one install path on every machine. No checkov.

**Not the GitHub Action.** Pinning `trivy-action` by SHA does not pin the setup action it calls inside, and in March 2026 those tags were replaced by malicious ones (CVE-2026-33634). A checksum from the same release would not have caught the malicious 0.69.4. So:
- the binary comes from `tools.lock` and its sha256 is checked;
- the release's sigstore signature is verified with cosign, once on a workstation (recorded in `docs/pins.md`) and again in CI before install;
- the version must be at least 14 days old (0.76.2, released 2026-11-05);
- 0.69.4, 0.69.5 and 0.69.6 are refused by the installer.

**Checks.** `trivy config` runs with `--skip-check-update`, so it uses the checks built into the pinned binary and fetches nothing at run time. A deliberately bad fixture must still produce a finding on every run, which proves the checks are running.

**Cost:** the built-in checks age with the binary; new checks arrive only with a Trivy upgrade.
