# Security notes

What this repo protects, how, and what it deliberately accepts. Claims that need a CI run to prove are marked TODO-after-green.

## Secrets

The only secret that exists anywhere in CI is a random API key that lives as long as one kind cluster. It is handled as if it mattered, so the habits are right when it does.

- **Made, masked, passed on stdin.** `scripts/e2e/40-deploy.sh` makes the key with `openssl rand -hex 32`, masks it at once with `::add-mask::`, and creates the Kubernetes Secret from stdin. It never appears on a command line. Pods read it through `secretKeyRef`. No Secret manifest is in git.
- **No command tracing.** No script uses `set -x`; the lint job fails if one does.
- **Diagnostics from an allow-list.** `90-diagnostics.sh` runs only `get` and `describe` on pods, deployments, jobs, events and network policies, plus container logs and `kind export logs`. It never runs `get secret` and never runs `env` in a pod. Before upload it searches the bundle for the key and deletes the bundle if it is found.
- **Canary checks.** The eval job sets a random canary as the key while MLflow logs, then fails if the canary appears in `mlruns/` (which any signed-in GitHub user can download). The telemetry check fails if the key appears in the collector's log. Every one of these searches (and the diagnostics one) reads the key or canary from its file with `grep -f`, so it is never on a command line, and a grep error (a missing log or folder) fails the check instead of reading as "absent".
- **In the app:** keys are pydantic `SecretStr` and never logged. A 401 logs the route only. A set-but-empty `RAG_API_KEY` refuses to start rather than meaning "auth off". The key is compared in constant time on bytes. A request body over 32 KiB is refused with 413 before it is parsed, whether or not it declares its length. Chat history is capped at 32 KiB a message (a longer answer is cut before it is stored), 50 turns a session, 1,000 sessions and 16 MiB of message text, well under the pod's 64 MiB `/data` volume. A session over the 16 MiB loses its own oldest turns; the cap never drops the session being saved. No HTTP header capture in telemetry; a test sends a canary `X-API-Key` and asserts it is in no span, metric or log record.
- **In Terraform: names, never values.** Both keys are SSM SecureString parameters created by hand outside Terraform. Terraform holds only their names, and the task definition passes them through `secrets[].valueFrom`, never `environment`. So no value is in state, in a tfvars file, in plan output or in the ECS console. Mock tests assert this.
- **No address of the owner in the repo.** `allowed_cidrs` has no default and is never in `demo.tfvars`; it is passed with `-var` or a git-ignored `*.auto.tfvars`.

## AWS IAM (written and mock-tested, never applied)

**Deploy role** (`modules/github_oidc`), assumed by GitHub Actions through OIDC; there are no long-lived AWS keys anywhere in the design.
- Trust: one statement, `sts:AssumeRoleWithWebIdentity`, with two `StringEquals` conditions: `aud = sts.amazonaws.com` and `sub = repo:salarwaleed/eval-gated-rag-deploy:environment:production`. A test asserts both conditions and the operator, because "contains no `*`" alone would pass a trust with no `sub`, which any GitHub repository could assume.
- `Resource: "*"` on exactly two actions, because IAM gives them no resource-level scope: `ecr:GetAuthorizationToken` and `ecs:DescribeTaskDefinition`.
- `ecs:RegisterTaskDefinition` is scoped to the one task-definition family (`task-definition/<family>:*`). AWS sources disagree on whether this action supports a resource scope. If a real deploy is denied on it, the fix is `Resource: "*"` for that one action, recorded here.
- ECR push actions on the one repository. `ecs:UpdateService` and `ecs:DescribeServices` on the one service, with an `ecs:cluster` condition. `iam:PassRole` on the two task roles only, conditioned on `iam:PassedToService = ecs-tasks.amazonaws.com`. No `iam:*`, no `Action: "*"`.

**What the deploy role is worth.** It can register a task definition and pass the execution role, so it can start a task that reads both SSM keys: it is as strong as the execution role. The real control on who may use it is the GitHub `production` environment's protection (deployments from `main` only, a required reviewer). That is a repository setting, not code, and must be in place before any AWS apply.

**Execution role:** pull from the one repository, write to the one log group, `ssm:GetParameters` on exactly the listed parameter ARNs. **Task role:** no policy; the app makes no AWS calls.

## Accepted scanner findings, with reasons

Each is marked in-line with a `trivy:ignore:<check>` comment that covers one resource (or one block). The reason sits in the comment lines above it, and the `trivy:ignore` line is the last line before the resource, because Trivy 0.76.2 applies a marker only to the line right after it.

| Check | Severity | Where | Reason | Reviewed |
|---|---|---|---|---|
| AWS-0053 public load balancer | HIGH | `modules/alb`, `aws_lb.this` | It is the service's entry point by design. Client ranges are limited to `allowed_cidrs`, which has no default; without a certificate each entry must be /24 or narrower. | 2026-12-12 |
| AWS-0054 plain HTTP | CRITICAL | `modules/alb`, `aws_lb_listener.http` | Demo mode only, with no certificate. `allowed_cidrs` must then be /24 or narrower (`0.0.0.0/0` is refused), and `docs/aws-deploy-decision.md` says the key crosses in clear. With a certificate, port 80 only redirects. | 2026-12-12 |
| AWS-0104 unrestricted egress | CRITICAL | `modules/ecs_service`, `aws_vpc_security_group_egress_rule.https_out` | HTTPS only. Tasks reach ECR, SSM and CloudWatch over public endpoints (VPC endpoints cost per hour), and the optional live mode calls the model API. | 2026-12-12 |
| AWS-0132 S3 without a customer-managed key | HIGH | `bootstrap`, `aws_s3_bucket_server_side_encryption_configuration.state` | SSE-S3 (AES-256). The state holds no secret values, and a KMS key costs monthly. | 2026-12-12 |
| AWS-0033 ECR without a customer-managed key | LOW | `modules/ecr`, `encryption_configuration` of `aws_ecr_repository.this` | AES-256 with an AWS-owned key. The same image is published publicly on GHCR, so the at-rest key protects nothing secret. | 2026-12-12 |
| AWS-0017 log group without a customer-managed key | LOW | `modules/ecs_service`, `aws_cloudwatch_log_group.this` | Logs hold routes and trace ids, never keys or bodies. | 2026-12-12 |
| AWS-0017 log group without a customer-managed key | LOW | `modules/network`, `aws_cloudwatch_log_group.flow_logs` | Flow logs hold addresses, ports and byte counts, never keys or bodies. | 2026-12-12 |
| AWS-0089 S3 access logging | LOW | `bootstrap`, `aws_s3_bucket.state` | It would need a second bucket; one person writes the state, and versioning keeps every revision. | 2026-12-12 |

A local run of Trivy 0.76.2 on 2026-12-12 (`--skip-check-update`, all severities) reports no failed check in `infra/terraform`.

## Supply chain

- Every action is pinned to a full commit SHA that matches `docs/pins.md`. `scripts/check_pins.py` checks this in CI and has a self-test that proves it rejects tags, short SHAs, unknown SHAs, wrong tag comments and banned actions.
- No `trivy-action` and no `setup-trivy` ([ADR 0010](adr/0010-trivy-binary-only.md)). CLI tools come from `tools.lock`: the sha256 is checked before anything is unpacked, and tools younger than 14 days are refused.
- Trivy 0.76.2's release signature was verified with cosign (`docs/pins.md`) and is verified again in CI before install.
- `trivy config` uses `--skip-check-update` (the built-in checks of the pinned binary). A deliberately bad fixture must produce a finding on every run, or the job fails.
- Base, uv, collector and kind node images are pinned by multi-arch index digest. Python packages are hash-locked in `uv.lock` and installed with `--frozen`.
- `.dockerignore` is an allow-list, so `.git`, notes, `mlruns` and `.env` cannot enter the build context.
- The runtime stage uninstalls pip, which the app never uses. The base image's pip carries its own SBOM naming the setuptools 70.3.0 its `pkg_resources` was copied from, and Trivy reports CVE-2025-47273 from that SBOM; without pip there is neither the SBOM nor the finding.

## The image scan fails closed

Trivy can report zero findings because it found nothing to scan. `20-scan.sh` therefore also requires that:
- an OS family was detected;
- at least one package was found;
- the vulnerability database is under 48 hours old;
- Trivy exited 0 or 1.

The gate is any HIGH or CRITICAL finding **with a fix available**. `--ignore-unfixed` means **an unfixed HIGH or CRITICAL vulnerability can still ship**, and the gate's own report (`trivy-image.json`) leaves it out. So `20-scan.sh` runs a second, report-only scan without `--ignore-unfixed`, written to `trivy-image-all.json` and uploaded with the scan job's artifacts; it must run, but its count never fails the job. The SBOM (`sbom.cdx.json`) lists packages only, no vulnerabilities. On 2026-12-12 the arm64 rehearsal image, scanned on the Windows PC, had 0 fixable HIGH or CRITICAL findings and 47 HIGH with no fix yet (no CRITICAL), all in Debian base packages. The no-OS assertion was run on 2026-12-12 against a `FROM scratch` image holding one file: it failed with `FAIL: no OS detected in the image: the scan saw nothing`.

## Workflow

- Top-level `permissions: contents: read`. Only `push` gets `packages: write`, `attestations: write` and `id-token: write`, and it runs on `main` only.
- No `pull_request_target`. No `${{ github.event.* }}` inside `run:` lines.
- `persist-credentials: false` on every checkout. No cache anywhere, and none in `push`.
- Artifacts come from the current run only, and the image tar's sha256 is checked in scan, deploy-kind and push.
- Concurrency cancels superseded pull-request runs only, never a run on `main`.
- `push` publishes the per-commit `sha-<short>` tag first (the attestation needs the pushed digest), then makes and verifies the attestation, and only then moves the `main` tag. The tag is copied by digest (`imagetools create --prefer-index=false`), and a dry run is hashed first: `main` is written only if the bytes it would point at hash to the attested digest, and it is read back afterwards. If attesting or verifying fails, `sha-<short>` stays in GHCR without an attestation and the job is red; `main` is not moved to an unattested image. That rests on buildx's real copy writing what its dry run printed; the read-back catches a mismatch and fails the job, but only after `main` has moved. (Not yet run: the push job runs on `main` only.)
- zizmor and actionlint check both workflow files.

## Kubernetes

- Namespace `rag` enforces Pod Security `restricted`.
- Every pod (API, collector, smoke Job, check pods) has:
  - no service-account token;
  - non-root uid 10001;
  - a read-only root filesystem;
  - no privilege escalation;
  - all capabilities dropped;
  - `seccompProfile: RuntimeDefault`;
  - a memory limit and size-limited `emptyDir` volumes.
- NetworkPolicy:
  - default deny for ingress and egress;
  - the API accepts only `rag-client` pods on 8000;
  - DNS is reached through one combined `namespaceSelector` and `podSelector` peer;
  - the collector has no egress;
  - `prod-example` allows HTTPS out except `169.254.0.0/16` (cloud metadata).

`70-netpol-check.sh` tests both directions on a running pod, nine checks in all: an allowed connection to the API; a refused one from a pod without the `rag-client` label whose own egress to the API and DNS is opened by a temporary test policy, so only the API's ingress rule can refuse it, with two controls (the same pod reaches DNS, and with the label added it reaches the API); two refused outbound connections (a cluster pod on a port the DNS rule does not allow, and the Kubernetes API server), each with a control from a namespace that has no policy; and a refused connection from another namespace. All nine passed on the arm64 rehearsal on 2026-12-12; CI: TODO-after-green.

## Known gaps

- Demo mode on AWS is plain HTTP (see above).
- No rate limiting, no real user authentication (one shared key), no TLS inside the cluster.
- Dependabot alerts and a branch ruleset are off unless the owner turns them on.
- Workflow logs and artifacts of a public repo are readable by any signed-in GitHub user; that is why the masking and canary checks exist.
- On kind's default network plugin (kindnet, kind v0.33.0) a pod is not policed in its first moments. Until the plugin has learned the new pod's address, up to about a second in the upstream report, the pod can open a connection its egress policy forbids, and that connection stays open (upstream: kubernetes-sigs/kube-network-policies issue 452). In our runs a probe that connected at once got through and the same probe after a 5-second wait was refused. This applies to every new pod on kindnet, including each new rag-api pod after a restart, not only to test pods. The policy check therefore waits 5 seconds inside each test pod before it connects. What is proven is the policy on a running pod, not on a pod's first second. Only kindnet was tested; this repo makes no claim about other plugins.
