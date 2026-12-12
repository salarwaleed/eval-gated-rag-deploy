# Pins

Every third-party GitHub Action and every container image used by this repo, pinned by an immutable reference.
CLI tools are pinned separately in [`tools.lock`](../tools.lock).

Rule: each action and tool is the newest release that is at least 14 days old on the day it is pinned.
Docker official images and the kind node image are exempt from the age rule (they are rebuilt constantly) and are pinned by multi-arch **index** digest.
Pinned on 2026-12-11 (cut-off for the age rule: released on or before 2026-11-27).

## GitHub Actions

Each SHA was resolved from the upstream repository's tag ref (`GET /repos/{owner}/{repo}/git/ref/tags/{tag}`). All twelve tags point directly at a commit (none is an annotated tag object), so no dereferencing was needed.

| Action | Tag | Released | Commit SHA | Source |
|---|---|---|---|---|
| actions/checkout | v7.0.1 | 2026-07-20 | `3d3c42e5aac5ba805825da76410c181273ba90b1` | https://github.com/actions/checkout/releases/tag/v7.0.1 |
| actions/setup-python | v7.1.0 | 2026-10-22 | `6d4fd22b20465ccc0f7354476588e8df7c9ca0e0` | https://github.com/actions/setup-python/releases/tag/v7.1.0 |
| astral-sh/setup-uv | v10.4.0 | 2026-11-20 | `1db35dd8eee11c5894872e0b383ae6c406cf738d` | https://github.com/astral-sh/setup-uv/releases/tag/v10.4.0 |
| actions/cache | v6.1.0 | 2026-06-26 | `55cc8345863c7cc4c66a329aec7e433d2d1c52a9` | https://github.com/actions/cache/releases/tag/v6.1.0 |
| actions/upload-artifact | v7.0.2 | 2026-10-07 | `cf430e030ddbb5b0abf93d22962f4752f3646cd9` | https://github.com/actions/upload-artifact/releases/tag/v7.0.2 |
| actions/download-artifact | v8.0.2 | 2026-10-07 | `9000827ccba6bdab643e8b6fd33ac0654aef8333` | https://github.com/actions/download-artifact/releases/tag/v8.0.2 |
| docker/setup-buildx-action | v4.4.1 | 2026-09-16 | `f87e5991a6d7451dcb8d9637bfbc97413f497069` | https://github.com/docker/setup-buildx-action/releases/tag/v4.4.1 |
| docker/build-push-action | v7.4.0 | 2026-09-15 | `c3c9e263c25d99ce0380d002d59b67737d91b0dc` | https://github.com/docker/build-push-action/releases/tag/v7.4.0 |
| docker/login-action | v4.8.0 | 2026-11-05 | `8aa5831fb8d48d8f76594c7ddde61ae58019f550` | https://github.com/docker/login-action/releases/tag/v4.8.0 |
| helm/kind-action | v1.15.2 | 2026-11-04 | `ea822c7bf1874f08e5a491df991c228edffc3376` | https://github.com/helm/kind-action/releases/tag/v1.15.2 |
| hashicorp/setup-terraform | v4.0.1 | 2026-05-12 | `dfe3c3f87815947d99a8997f908cb6525fc44e9e` | https://github.com/hashicorp/setup-terraform/releases/tag/v4.0.1 |
| actions/attest | v4.2.2 | 2026-08-04 | `1e69f48acb82d1966a394da916b4c1698aa569d6` | https://github.com/actions/attest/releases/tag/v4.2.2 |

Notes:
- astral-sh/setup-uv: v10.4.2 (2026-12-03) is newer but younger than 14 days.
- actions/cache: v5.1.0 was published about an hour after v6.1.0 on the same day (a backport on the older major); v6.1.0 is the newest version.
- No trivy-action and no setup-trivy (ADR-10). Trivy is a plain binary from `tools.lock`.

## Container images (multi-arch index digests)

Each digest is the `Docker-Content-Digest` of the manifest returned when the registry is asked for an OCI image index or Docker manifest list, so it is the **index** digest, not a per-platform one. Platforms listed are read from that index.

| Image | Tag | Released | Index digest | Platforms include | Source |
|---|---|---|---|---|---|
| python | 3.14-slim-trixie | rolling (exempt) | `sha256:38252129834048ebaf378a26f982717f92dc6328708291e8638eb3d9c5940e58` | linux/amd64, linux/arm64 | https://hub.docker.com/_/python (registry-1.docker.io manifest API) |
| ghcr.io/astral-sh/uv | 0.13.10 | 2026-11-24 | `sha256:a3ea1357342c1a4bf9a0c53a3deb1b55379aefa037338d8113d5771efa01774f` | linux/amd64, linux/arm64 | https://github.com/astral-sh/uv/releases/tag/0.13.10 (ghcr.io manifest API) |
| otel/opentelemetry-collector-contrib | 0.166.0 | 2026-11-24 | `sha256:3e18fe04181de50bdd72e23ad4a4d6214b54351e63d496f1c58127cc4541ad7f` | linux/amd64, linux/arm64 | https://github.com/open-telemetry/opentelemetry-collector-releases/releases/tag/v0.166.0 (registry-1.docker.io manifest API) |
| kindest/node | v1.37.0 | with kind v0.33.0 (exempt) | `sha256:a1ed56cfb0e7b93589bdf97c8cd566405a265939e3620fc4f5de89adff580ae5` | linux/amd64, linux/arm64 | https://github.com/kubernetes-sigs/kind/releases/tag/v0.33.0 (digest equals the one in the release notes) |

Notes:
- The python tag `3.14-slim-trixie` resolved to Python 3.14.11 at pin time; its digest moves when the image is rebuilt, and that is the point of pinning by digest.
- The collector stepped back from 0.167.0 (released 2026-12-11) to 0.166.0.
- uv 0.13.14 is newest; 0.13.10 is the newest at least 14 days old.

## Python packages

Pinned on 2026-12-11. Direct dependencies are exact pins in `pyproject.toml`; every package in `uv.lock`, transitive ones included, is held to the age rule by uv's resolver:

- `[tool.uv] exclude-newer = "2026-11-28T00:00:00Z"`: nothing uploaded after 2026-11-27 can enter the lock. `uv.lock` records the same value under `[options]`, and `tests/test_lock.py` checks both.
- **One reviewed, documented exception:** OpenTelemetry 1.46.1 / 0.67b1 (released 2026-12-04, 7 days old), for the stable logs API (`opentelemetry.sdk.logs`, `opentelemetry.logs`). It is written as one exact `[tool.uv.exclude-newer-package]` key per package, each `2026-12-05T00:00:00Z`. The lock holds 13 opentelemetry-* packages; `tests/test_lock.py` fails if the keys and the lock's names ever differ:
  `opentelemetry-api`, `opentelemetry-exporter-http-transport`, `opentelemetry-exporter-otlp-common`, `opentelemetry-exporter-otlp-proto-common`, `opentelemetry-exporter-otlp-proto-http`, `opentelemetry-instrumentation`, `opentelemetry-instrumentation-asgi`, `opentelemetry-instrumentation-fastapi`, `opentelemetry-instrumentation-logging`, `opentelemetry-proto`, `opentelemetry-sdk`, `opentelemetry-semantic-conventions`, `opentelemetry-util-http`.
- No other package needed a release younger than 14 days. Installs use `uv sync --frozen`; `uv.lock` carries a sha256 for every file.

| Package | Version | Released | Where | Source |
|---|---|---|---|---|
| fastapi | 0.165.0 | 2026-11-18 | runtime | https://pypi.org/project/fastapi/0.165.0/ |
| uvicorn | 0.54.0 | 2026-09-25 | runtime | https://pypi.org/project/uvicorn/0.54.0/ |
| pydantic | 2.14.4 | 2026-11-19 | runtime | https://pypi.org/project/pydantic/2.14.4/ |
| pydantic-settings | 2.16.3 | 2026-11-13 | runtime | https://pypi.org/project/pydantic-settings/2.16.3/ |
| numpy | 2.5.5 | 2026-11-15 | runtime | https://pypi.org/project/numpy/2.5.5/ |
| rank-bm25 | 0.2.2 | 2022-02-16 | runtime | https://pypi.org/project/rank-bm25/0.2.2/ |
| opentelemetry-api | 1.46.1 | 2026-12-04 | runtime | https://pypi.org/project/opentelemetry-api/1.46.1/ |
| opentelemetry-sdk | 1.46.1 | 2026-12-04 | runtime | https://pypi.org/project/opentelemetry-sdk/1.46.1/ |
| opentelemetry-exporter-otlp-proto-http | 1.46.1 | 2026-12-04 | runtime | https://pypi.org/project/opentelemetry-exporter-otlp-proto-http/1.46.1/ |
| opentelemetry-instrumentation-fastapi | 0.67b1 | 2026-12-04 | runtime | https://pypi.org/project/opentelemetry-instrumentation-fastapi/0.67b1/ |
| opentelemetry-instrumentation-logging | 0.67b1 | 2026-12-04 | runtime | https://pypi.org/project/opentelemetry-instrumentation-logging/0.67b1/ |
| google-genai | 3.6.1 | 2026-11-18 | extra `gemini` | https://pypi.org/project/google-genai/3.6.1/ |
| mlflow | 3.18.0 | 2026-11-03 | group `eval` | https://pypi.org/project/mlflow/3.18.0/ |
| pytest | 9.2.0 | 2026-10-27 | group `dev` | https://pypi.org/project/pytest/9.2.0/ |
| httpx | 0.29.0 | 2026-11-26 | group `dev` | https://pypi.org/project/httpx/0.29.0/ |
| ruff | 0.17.6 | 2026-11-19 | group `dev` | https://pypi.org/project/ruff/0.17.6/ |
| zizmor | 1.33.1 | 2026-11-22 | group `dev` | https://pypi.org/project/zizmor/1.33.1/ |
| hatchling | 1.33.0 | 2026-10-28 | build backend | https://pypi.org/project/hatchling/1.33.0/ |

Notes:
- Stepped back by the age rule: fastapi 0.167.0 to 0.165.0, uvicorn 0.56.0 to 0.54.0 (0.55.0 came out 2026-11-28, one day late), pydantic-settings 2.16.4 to 2.16.3, mlflow 3.18.1 to 3.18.0, ruff 0.17.7 to 0.17.6, google-genai 3.9.0 to 3.6.1.
- `hatchling` is the build backend, pinned in `[build-system]`; it is not in `uv.lock`.
- MLflow is in the `eval` group, and the `dev` group includes it; `uv sync --frozen --no-dev` (the image) installs neither, nor the `gemini` extra.

## Trivy release signature

Trivy **0.76.2** (released 2026-11-05, release page checked 2026-12-11; 0.77.0 of 2026-12-01 was younger than 14 days). Verified on 2026-12-11 on Windows with cosign 3.1.6 (from `tools.lock`), keyless, against the identity Trivy's own docs give (`docs/getting-started/signature-verification.md` at v0.77.0):

```
cosign verify-blob trivy_0.76.2_checksums.txt \
  --bundle trivy_0.76.2_checksums.txt.sigstore.json \
  --certificate-oidc-issuer=https://token.actions.githubusercontent.com \
  --certificate-identity 'https://github.com/aquasecurity/trivy/.github/workflows/reusable-release.yaml@refs/tags/v0.76.2'
Verified OK

cosign verify-blob trivy_0.76.2_windows-64bit.zip \
  --bundle trivy_0.76.2_windows-64bit.zip.sigstore.json \
  --certificate-oidc-issuer=https://token.actions.githubusercontent.com \
  --certificate-identity 'https://github.com/aquasecurity/trivy/.github/workflows/reusable-release.yaml@refs/tags/v0.76.2'
Verified OK
```

Negative control: the same check with the identity for tag `v0.77.0` fails with `no matching CertificateIdentity found ... got "...@refs/tags/v0.76.2"`.

The sha256 values in `tools.lock` are copied from the signed `trivy_0.76.2_checksums.txt`; the Windows zip's own hash (`691f737a...16dddb6`) equals its line there. In CI, `scripts/install-tools.sh` repeats the signature check on the Linux archive before installing it.

Advisory re-read on 2026-12-11 (GHSA-69fq-xp46-6x23 / CVE-2026-33634, updated 2026-03-30): affected `github.com/aquasecurity/trivy` = 0.69.4; trivy-action < 0.35.0; setup-trivy < 0.2.6. 0.76.2 is not affected. 0.69.5 and 0.69.6 are refused too (Docker Hub images of the incident).
