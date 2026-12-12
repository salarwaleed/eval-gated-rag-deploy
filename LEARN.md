# LEARN.md: a guide to this repo, from zero

This guide is for someone who wants to explain every part of this repo in an interview and be right. It goes from concepts, to a walk through the repo file by file, to hands-on exercises with worked answers, to interview questions with honest answers.

Everything here can be done at **zero cost**: on GitHub Actions (free for public repositories) or on any machine that can run Docker. Nothing needs a cloud account.

## 0. Read this first: where things actually ran

| | Runs on GitHub's runners (amd64): the proof of record, once CI has run (not yet) | Ran on a local Apple Silicon machine (arm64) on 2026-12-12, before the push: a rehearsal, no public record | Plan-only: written and tested with mocks, never run against a cloud |
|---|---|---|---|
| What | tests, eval gate, MLflow tracking, Terraform mock tests, Docker build, image scan, kind deploy, smoke, parity, telemetry check, NetworkPolicy check, push to GHCR, attestation (run links: TODO-after-green) | Docker build of the same Dockerfile, kind deploy, smoke, parity, telemetry, NetworkPolicy, rolling restart. **Not the image scan:** Trivy was never installed there; the arm64 image's tar was scanned on the Windows PC | every AWS resource, the OIDC deploy role, the example deploy workflow, the HPA |
| What to say | "CI does this on every push; here is the run." (only once there is a run) | "I rehearsed it locally on arm64 and scanned that image on my PC; the image CI publishes is amd64." | "Not deployed. Unit-tested with Terraform's mock provider." |

The AWS code has **never been applied**. Never say or imply otherwise. "Production" here only ever means "production-shaped".

## 1. The system in one picture

A client sends `POST /search {"query": "steel springs"}` to the API.

1. The API runs two searches over the invoice chunks:
   - **BM25**: keyword match on tokens, good for exact ids such as `INV-33796`;
   - **dense**: vectors from hashed character n-grams, good for "spring" against "springs".
2. It merges the two rankings with **reciprocal rank fusion** (RRF): each document scores `1/(60 + rank)` in each list, and the scores add up.
3. It returns the top ids and scores, plus an `X-Trace-Id` header.
4. Telemetry goes to the OpenTelemetry collector: a trace with one span of ours, `rag.retrieve`, a request counter, and JSON logs carrying the same trace id.

`/chat` does the same and then builds an answer: extractive in offline mode, or from Gemini if that mode is on (never run live here). Its trace has three spans: `rag.rewrite` (the question, rewritten with the chat history), `rag.retrieve` and `rag.generate`.

Around it, CI:
- tests the code;
- runs the eval and **blocks the build if retrieval got worse**;
- builds the image, scans it, deploys it to a throwaway Kubernetes cluster and checks it there;
- only then publishes it.

## 2. Containers

- **Image and container.** An image is a read-only bundle of files plus start-up settings. A container is a running process started from it, with its own view of the filesystem and network.
- **Layers.** Each Dockerfile step adds a layer. Layers are cached, which is why the Dockerfile copies `pyproject.toml` and `uv.lock` and installs dependencies *before* copying `src/`: a code change then does not re-download every package.
- **Multi-stage.** The `builder` stage has uv and builds the virtualenv. The `runtime` stage starts fresh from the same base and copies in only the virtualenv and the data. No uv, no build tools and no pip ship.
- **Non-root and read-only.** The image runs as uid 10001. In Kubernetes the root filesystem is read-only, and the only writable places are two small `emptyDir` volumes (`/data` and `/tmp`). If someone breaks into the process, they cannot change the code. They can still write files to those two volumes and run anything already in the image, Python included.
- **Tag and digest.** A tag (`:3.14-slim-trixie`) is a movable label; a digest (`@sha256:...`) is the hash of the exact content. This repo pins every base image by digest, so a build next month uses the same bytes.
- **CPU architecture.** An image is built for one CPU family: amd64 (Intel and AMD) or arm64 (Apple Silicon, AWS Graviton).
  - A *multi-arch* image is really an **index** (manifest list) pointing to one image per architecture.
  - Pins here are **index** digests, so the same Dockerfile builds amd64 on GitHub's runners and arm64 on an Apple Silicon Mac. Each pulls its own variant.
  - CI publishes amd64 only ([ADR 0013](docs/adr/0013-amd64-publish-arch-neutral-dockerfile.md)).

**Dockerfile, line by line:**
- `ARG PYTHON_IMAGE=...@sha256:...`: the base image once, by digest, used by both stages.
- `FROM ghcr.io/astral-sh/uv:0.13.10@sha256:... AS uv`: a stage that exists only so we can copy the `uv` binary out of it.
- In `builder`:
  - `UV_COMPILE_BYTECODE=1` precompiles `.pyc` files, for faster start-up.
  - `UV_PYTHON_DOWNLOADS=never` means use the image's Python and never download one.
  - `uv sync --frozen --no-dev --no-install-project` installs exactly what `uv.lock` says, without resolving again. `--frozen` does not check the lock against `pyproject.toml`; `--locked` is the flag that would fail on a stale lock.
  - The second `uv sync ... --no-editable` installs our package into the virtualenv as a normal package.
- In `runtime`:
  - create user 10001;
  - copy the virtualenv, the corpus and the golden set;
  - set `RAG_CORPUS_PATH`, `RAG_CHAT_DB` and `RAG_GIT_SHA`;
  - `RUN /usr/local/bin/python -m pip uninstall --yes pip`: the app never uses pip, and the base image's pip carries its own SBOM naming an old setuptools that the image scan reports. The full path is needed because `PATH` now finds the virtualenv's Python first, and that one has no pip;
  - `USER 10001:10001`;
  - an exec-form `ENTRYPOINT` (a JSON list, so signals go straight to uvicorn and there is no shell in between).
- `.dockerignore` starts with `*` (ignore everything) and then lists the few things allowed in. A stray `.env` file cannot end up in the image.

## 3. Kubernetes

| Thing | Plain English | In this repo |
|---|---|---|
| Pod | One or more containers that run together on one machine | two API pods, a collector pod, the smoke Job's pod |
| Deployment | "Keep N copies of this pod running, and replace them gradually when it changes" | `deploy/k8s/base/deployment.yaml`, 2 replicas |
| ReplicaSet | What a Deployment creates for each version; you rarely touch it | made by the Deployment |
| Service | A stable name and address in front of changing pods | `rag-api` on port 8000 |
| ConfigMap | Non-secret settings | made by `configMapGenerator` from `config.env`; the name gets a content hash, so a change rolls the pods |
| Secret | Secret settings, base64 in the API (not encrypted by default) | `rag-api-key`, created by the deploy script from stdin; never in git |
| Probes | Health checks the kubelet runs | startup and liveness on `/healthz`, readiness on `/readyz` |
| Requests and limits | Requests reserve capacity for scheduling; a memory limit is a hard ceiling (over it, the container is killed) | 100m CPU and 128Mi requested; 256Mi memory limit; no CPU limit |
| Rolling update | Replace pods a few at a time | `maxUnavailable: 0`, `maxSurge: 1`: never fewer than 2 ready |
| PodDisruptionBudget | "During maintenance, keep at least N" | `minAvailable: 1` |
| NetworkPolicy | A firewall between pods | default deny, then only the flows we need |
| Pod Security admission | The API server refuses pods that break a security profile | namespace label `enforce: restricted` |
| ServiceAccount token | A credential for calling the Kubernetes API, mounted by default | turned off on every pod; nothing here calls the API |
| HPA | Scale the replica count on CPU | `prod-example` only; never exercised on kind |
| kustomize | Build final YAML from a base plus small overlays | `base/`, `otel-collector/`, `overlays/kind`, `overlays/prod-example` |

**The three probes, and what each failure does:**
- **Startup** fails: the container is restarted. Liveness and readiness wait until startup succeeds, so a slow start is not killed early.
- **Liveness** fails: the container is restarted. Use it for "the process is stuck".
- **Readiness** fails: the pod is taken out of the Service; no restart. Use it for "not able to serve yet" (here: the index is still being built).
- Swapping liveness and readiness is a classic bug. A slow dependency would then cause restart loops instead of a short pause in traffic.

**Why no CPU limit.** A CPU limit throttles the process even when the node has idle CPU, which shows up as latency spikes. The memory limit stays because memory cannot be throttled, only killed, and one runaway pod should not take the node down.

**NetworkPolicy, the DNS detail.** The DNS rule is one `to:` entry that has *both* a `namespaceSelector` (kube-system) *and* a `podSelector` (`k8s-app: kube-dns`). That means "kube-dns pods in kube-system". Written as two separate entries, it would mean "anything in kube-system **or** any pod labelled kube-dns in our namespace": much wider.

**Client pods need egress too.** Default deny blocks outgoing traffic as well as incoming. The smoke Job carries `rag-client: "true"`, and a separate policy lets such pods reach the API, the collector's metrics port and DNS.

**kind and a managed cluster.** kind runs a whole Kubernetes cluster inside a Docker container ("Kubernetes in Docker"). It is the real API server and kubelet, which is why Pod Security is really enforced. NetworkPolicy is enforced by the network plugin, not the API server; kind's default plugin does it, with one gap. What it lacks compared with EKS, GKE or AKS: real load balancers, cloud disks, node autoscaling, and a metrics server for the HPA.

**A policy that exists is not a policy that works.** The API server stores any NetworkPolicy; only the network plugin enforces it. Our first egress test failed: a pod under default deny reached the API server. The policy was right. The test pod connected in its first moments, before the plugin knew its address, and kind's plugin lets those first packets through. Two lessons: always write a test that must be refused, with a control that must get through, or a policy can pass while doing nothing; and enforcement can have a start-up window, so say which moment you tested.

## 4. AWS (for someone who knows the Kubernetes section)

| AWS | What it is | Nearest Kubernetes idea |
|---|---|---|
| VPC, subnets | Your private network; public subnets have a route to the internet gateway, private ones go out through a NAT gateway | the cluster network |
| Security group | A stateful firewall attached to a network interface | NetworkPolicy |
| Application load balancer (ALB) | HTTP(S) entry point with health checks | Service of type LoadBalancer or an Ingress |
| ECR | Container registry | (GHCR here) |
| ECS cluster, task definition, service | Task definition is the pod spec; the service keeps N tasks running and rolls them | Deployment and Pod |
| Fargate | AWS runs the machines; you pay per task | nodes you never see |
| Execution role | What ECS itself uses to start your task: pull the image, write logs, read the SSM keys | the kubelet's own credentials |
| Task role | What your code may do in AWS; here nothing | a ServiceAccount with cloud permissions |
| SSM SecureString | A stored secret, passed to the task by reference | Secret |
| CloudWatch Logs | Log storage | `kubectl logs`, plus a log backend |
| Application Auto Scaling | Scale the service's task count | HPA |

**Why pass a secret by reference.** If Terraform held the key's value, it would sit in the state file, in any tfvars file and in plan output, and in the ECS console if passed as `environment`. With `secrets[].valueFrom` only the parameter's **name** is anywhere in code or state.

**ECS or EKS.** ECS is simpler and has no control-plane fee: a good fit for a few services owned by one team. EKS fits when you need Kubernetes itself: its ecosystem, its portability, many teams on one platform.

**Three clouds, as reading knowledge only** (none of this was used hands-on):

| AWS | GCP | Azure |
|---|---|---|
| ECS Fargate | Cloud Run | Container Apps |
| EKS | GKE | AKS |
| ECR | Artifact Registry | Container Registry |
| SSM Parameter Store, Secrets Manager | Secret Manager | Key Vault |
| IAM roles with OIDC from GitHub | Workload Identity Federation | Workload identity federation |

## 5. Terraform

- **Provider:** the plugin that talks to a cloud API (here `hashicorp/aws`, version locked in `.terraform.lock.hcl` with hashes for Linux and Windows).
- **State:** Terraform's record of what it created. In a team it lives remotely (an S3 bucket) with a lock, so two people cannot apply at once. `backend.tf.example` shows S3 with `use_lockfile` (S3's own lock file; no DynamoDB table needed any more).
- **Never put a secret value in a variable.** Variable values end up in state and in plan output.
- **Modules:** reusable folders of resources. This repo has five small ones and two roots, the folders you run Terraform in: `bootstrap` (state bucket, OIDC provider and deploy role), which uses the `deploy_role` module, and `envs/dev`, which wires the other four together (`network`, `ecr`, `alb`, `ecs_service`).
- **Plan and apply:** plan shows what would change; apply does it. Here **nothing is ever applied**.
- **What a mock test proves.** `mock_provider "aws"` replaces AWS with a fake that returns made-up values. A test can then "apply" and check what Terraform *would* send: the trust policy JSON, the ports, the subnet choice. It proves the logic of the configuration. It cannot prove AWS accepts it: a name might be too long, a permission missing, an API might reject a combination. Only a real apply proves that.

## 6. CI/CD

The eight jobs in `.github/workflows/ci.yml`:

| # | Job | What it does |
|---|---|---|
| 1 | `lint` | ruff, the pin test, actionlint, zizmor, hadolint, kustomize piped to kubeconform, shell checks, gitleaks |
| 2 | `test` | pytest |
| 3 | `iac` | terraform fmt, init, validate and test, tflint, trivy config |
| 4 | `eval-gate` | the gate on the default config; the regressed config must be rejected on measured values (`--expect-fail`); four MLflow runs; canary check |
| 5 | `build` | image, self-test as non-root, tar plus sha256 |
| 6 | `scan` | Trivy image scan, failing closed |
| 7 | `deploy-kind` | scripts 30 to 80 on a fresh cluster |
| 8 | `push` | main only: the `sha-` tag to GHCR, attestation, verify, then the `main` tag |

Ideas worth being able to explain:
- **Order.** The cheap checks run first; push comes last, so nothing unscanned or untested is ever published ([ADR 0011](docs/adr/0011-push-last.md)).
- **Least privilege.** The workflow's token is read-only by default, and only `push` gets write rights.
- **Pinning by SHA.** A tag like `v7` can be moved to new code by whoever controls the action; a commit SHA cannot.
- **The March 2026 Trivy incident and what it changed here.** The `trivy-action` and `setup-trivy` tags were repointed at malicious code, and a malicious Trivy 0.69.4 was published. Hence:
  - no scanner action: a plain binary from `tools.lock` with a sha256 check;
  - the release's cosign signature verified;
  - a 14-day age rule for every tool;
  - the checks built into the binary (`--skip-check-update`).
- **A scan that fails closed.** "Zero findings" might mean "scanned nothing", so the scan job checks that something was scanned.
- **OIDC instead of stored keys.** GitHub issues the job a short-lived signed token that says which repo, branch and environment it is. AWS trusts that issuer and swaps the token for temporary credentials, so there are no long-lived keys to leak.
- **The deploy role is as strong as the execution role.** It can register a task definition that reads both keys. So the real lock is the `production` environment's protection in GitHub (main only, a required reviewer), not anything in the code.

## 7. Observability

- **The three signals:**
  - traces: one request's path, as nested timed spans;
  - metrics: numbers over time (a request counter);
  - logs: lines of text.
- **The collector** receives all three over OTLP (port 4318, HTTP/protobuf). It prints traces and logs with its `debug` exporter and serves metrics for Prometheus on port 8889.
- **Correlation:** every log line carries the trace id of the request that wrote it, so you can go from a slow trace to its logs.
- **How it is proven** (`60-otel-check.sh`):
  1. the smoke request's trace id appears on a span named `rag.retrieve`;
  2. the same id appears on a log record;
  3. the request counter is at least the number of smoke requests;
  4. the API key appears nowhere in the collector's log.
- **Why headers are never captured:** the debug exporter prints every attribute into CI logs, which anyone can read on a public repo.

## 8. The MLOps loop

- **Golden set:** 80 gated queries in four categories (exact id, item keyword, word-form variants, field look-up), plus 10 paraphrase queries reported but not gated.
- **Metrics at k = 3:** recall, hit rate, MRR and precision, overall and per category, with bootstrap intervals.
- **Baseline** (default hybrid config, measured 2026-12-12): recall 0.8927, hit rate 0.9625, MRR 0.8833, precision 0.4458.
- **Gate:** each gated metric at or above its floor (baseline minus 0.03) and no more than 0.01 below the baseline. A rise is never limited.
- **Negative control:** `regressed-tokenizer.toml` brings back a real bug from the source repo (a whitespace tokenizer that broke exact-id match). The gate must reject it on every run, on measured values: `--expect-fail` exits 0 only then, so a crash cannot pass for a rejection. A gate that is never seen to fail proves nothing.
- **Tracking:** MLflow records parameters (an allow-list), metrics and per-query tables for four configs per run.
- **What this small loop lacks** next to a real one: a model registry, drift monitoring on live traffic, online evals, human-labelled data, and a golden set written by someone other than the system's authors.

## 9. Exercises with worked answers

Each exercise can be done in a pull request on GitHub (free; CI does the running), or locally where noted.

**Running containers on a Windows PC.** A PC can run Docker only with hardware virtualization on and WSL2 installed:
1. Open Task Manager, then Performance, then CPU. If "Virtualization: Disabled", restart into the BIOS/UEFI setup. The key varies by maker; usually Del, F2 or F10 at power-on. Enable "Intel Virtualization Technology" (VT-x), or "SVM Mode" on AMD. Save and reboot. Task Manager should now say "Enabled".
2. Open PowerShell **as administrator** and run `wsl --install`. This installs WSL2 and Ubuntu. Reboot when asked, then open "Ubuntu" from the Start menu and create a Linux user.
3. Inside Ubuntu, install Docker Engine from Docker's apt repository (docs.docker.com/engine/install/ubuntu), then `sudo usermod -aG docker $USER` and open a new terminal. This avoids Docker Desktop's licence question; Docker Desktop also works.
4. Install kind, kubectl, jq and Trivy at the versions in `tools.lock`, checking each sha256.

After that, `scripts/e2e/*` runs exactly as in CI.

---

**Exercise 1. Break the readiness probe.** In a branch, change the readiness path in `deploy/k8s/base/deployment.yaml` from `/readyz` to `/readyzz`. Predict what happens, then push.

*Answer.* The app returns 404 for the unknown path, so the readiness probe never passes and the pods never become Ready. Liveness still points at `/healthz`, so nothing restarts: the pods sit at `0/1 READY`. CI makes a fresh cluster each run, so there are no old pods to keep serving. `40-deploy.sh` waits on `kubectl rollout status` and fails after 180 seconds. The `kind-diagnostics` artifact's `pods-describe.txt` shows events like `Readiness probe failed: HTTP probe failed with statuscode: 404`. On an existing cluster with old pods, `maxUnavailable: 0` means the old pods keep serving and the rollout just stalls: the Service is never left empty.

**Exercise 2. Regress the tokenizer.** In a branch, set the default config's BM25 tokenizer to whitespace (copy the change from `eval/configs/regressed-tokenizer.toml` into `default.toml`) and push. Predict which job fails first.

*Answer* (the tests and the gate were tried on the PC on 2026-12-12; the CI run is still to come). `test` and `eval-gate` both fail, side by side: neither waits for the other. In `eval-gate` the red step is the gate itself, the first one after setup. `build`, `scan`, `deploy-kind` and `push` never start, because `build` needs all four checks, so the regression does not reach the cluster. In `test`, six tests fail:
- `test_default_toml_is_the_service_default` and `test_baseline_is_the_default_config_on_the_committed_data` pin `default.toml` itself;
- `test_default_config_passes`, `test_existing_results_file_can_be_gated` and `test_expect_fail_refuses_a_passing_config` run the gate on the default config;
- the smoke test's parity check compares the app (still on its built-in regex default) with `default.toml`, and they now differ.

Run the gate by hand on the changed config and it says `GATE FAIL: 13 of 20 checks failed`, for example:
- overall recall 0.7521, against the floor of 0.8627;
- exact-id recall 0.5083, against the floor of 0.6908.

The whitespace tokenizer splits only on spaces, so punctuation stays stuck to words and ids, and a query's id no longer matches the indexed one: exact-id matching breaks.

Why the two layers overlap: the unit tests run the very same gate on the default config, so a deterministic change to the default retrieval that the gate rejects on the committed corpus and golden set also fails the unit tests. A drop the gate allows (within `max_drop` and above the floor) passes both. A code change that no test pins shows the same thing. Dropping the date from each invoice's header chunk (`chunker.py`) fails 3 tests, all of which run the gate (field look-up recall falls from 0.85 to 0.45). The `eval-gate` job is the public record: it runs the gate in its own step, and also the negative control, the MLflow logging of the four configs and the canary check, and keeps the results for the parity check. The tests do not cover those extra steps, so a broken MLflow step or a leaked canary turns `eval-gate` red while `test` stays green.

**Exercise 3. Remove the client label from the smoke Job.** Delete `rag-client: "true"` from `deploy/k8s/overlays/kind/smoke-job.yaml` and push.

*Answer.* The smoke Job fails. Without the label, its pod is covered only by the namespace's default deny, which blocks all its outgoing traffic, **including DNS**. The first thing that fails is the lookup of `rag-api`: the DNS packets are silently dropped, so the client waits for the resolver's timeout and then fails with a name-resolution error. Even with DNS allowed, the API's ingress rule admits only `rag-client` pods, so the connection would be dropped and time out. Dropped, not refused, is why a NetworkPolicy failure looks like a timeout.

**Exercise 4. A memory limit that is too low.** Set the API's memory request **and** limit to `32Mi` and push. (Change only the limit and the API server refuses the Deployment at `kubectl apply`, because a request may not be above its limit: the request is `128Mi`.)

*Answer* (not yet run). Python, numpy, FastAPI and the index need well over 32 MiB, so the kernel kills the container as soon as it crosses the limit. `pods-describe.txt` in the diagnostics shows `Last State: Terminated, Reason: OOMKilled, Exit Code: 137` and a growing restart count, then `CrashLoopBackOff`. The rollout times out in `40-deploy.sh`. Exit code 137 is 128 + 9: killed by SIGKILL.

**Exercise 5. A new Terraform test** (on any machine with Terraform; no AWS account). In `infra/terraform/envs/dev/tests/ecs_service.tftest.hcl`, inside the first `run`, add:

```hcl
assert {
  condition     = aws_cloudwatch_log_group.this.retention_in_days == 7
  error_message = "Logs must be kept for 7 days."
}
```

Run `terraform init -backend=false` and `terraform test` in `envs/dev`.

*Answer.* It fails: the module's default retention is 30, and the message names the assertion. Change `7` to `30` and it passes. You have written a real unit test of infrastructure, with no cloud account, because the mock provider returns the configured value.

**Exercise 6. Read the MLflow store.** From any green CI run, download the `mlruns` artifact and unzip it into a folder named `mlruns` (the zip has no folder around its files), then run `uv run mlflow ui --backend-store-uri sqlite:///mlruns/mlflow.db` and open `http://127.0.0.1:5000`. There are four runs: three real configs (`default`, the hybrid; `bm25-only`; `dense-only`) and `regressed-tokenizer`, the negative control. Which of the three real configs wins in which category? Metrics and parameters open; the per-query tables and reports were stored under an absolute path on the runner, so they will not open on your machine (inferred from `tracking.py`, not tried).

*Answer* (numbers from the PC run of 2026-12-12; CI's must be identical, because everything is deterministic):

| Category | Winner | Recall |
|---|---|---|
| exact_id | bm25-only | 0.8875 (hybrid 0.7208, dense 0.6750) |
| word_form | hybrid | 1.00 (dense 0.95, bm25 0.45) |
| field_lookup | hybrid | 0.85 (bm25 0.80, dense 0.45) |
| item_keyword | all three tie | 1.00 |
| overall | hybrid | 0.8927 (dense 0.7688, bm25 0.7844) |

Hybrid wins overall because word-form variants defeat pure keyword match. BM25 wins on exact ids, because n-gram vectors rank look-alike ids close together. The fix in a real system would be to route id-shaped queries to BM25.

**Exercise 7. Remove the `sub` condition from the OIDC trust** (on any machine with Terraform). Delete the `:sub` line in `infra/terraform/modules/github_oidc/main.tf` and run `terraform test` in `infra/terraform/bootstrap`.

*Answer.* The `trust_is_exact` run fails. Without `sub`, the only condition left is the audience, which every GitHub OIDC token asking for AWS carries. So **any workflow in any GitHub repository** could assume the role and push images or change the service. That is why the test asserts that `sub` is present and exact, not just that there is "no wildcard".

**Stretch** (no answers given): publish a multi-arch image (an arm64 runner job plus a manifest merge); convert `deploy/k8s/base` into a Helm chart; swap the collector's exporters for the `grafana/otel-lgtm` image and look at the trace in Grafana.

## 10. Interview questions, with honest answers

1. **Walk me through what happens when you merge.**
   - The push to `main` starts CI: lint, tests, Terraform checks and the eval gate run in parallel.
   - If all pass, the image is built and saved as a tar. That one tar is scanned by Trivy and deployed to a throwaway kind cluster, where a smoke Job, a parity check, a telemetry check, a NetworkPolicy check and a rolling-restart check run.
   - Only then is the same tar, checked by hash, pushed to GHCR under its `sha-` tag. A provenance attestation is made and verified, and only then does the `main` tag move to it.
   - Run link: TODO-after-green.

2. **Have you deployed this to AWS?**
   No. I wrote the Terraform for ECS Fargate and unit-tested it with Terraform's mock provider. Those tests prove things like "tasks have no public IP" and "the deploy role trusts exactly one repo and environment". They cannot prove AWS accepts the configuration; only an apply would. I've written up what a one-evening apply would cost (under a dollar) and the steps, but I haven't done it.

3. **Why ECS and not EKS?** One small API. Fargate has no control-plane fee and much less to run. I show Kubernetes for real on kind instead. EKS would make sense with many services or teams, or a need for the Kubernetes ecosystem.

4. **How does the pipeline get AWS access without stored keys, and what stops another branch from using the role?**
   - OIDC: GitHub gives the job a signed short-lived token naming the repo and environment.
   - The role's trust policy requires the exact `sub` for this repo's `production` environment and the STS audience.
   - What stops another branch is the environment's protection rules in GitHub (main only, a required reviewer). That is a setting, not code, and since the role can start tasks that read the keys, it is the real lock.
   - In this repo the deploy workflow is an example that has never run.

5. **Liveness and readiness: what goes wrong if you swap them?** Readiness failing takes a pod out of traffic; liveness failing restarts it. Swapped, a pod that is merely slow (building its index, or waiting on a dependency) gets restarted again and again instead of being given time. A dead-locked process would also keep receiving traffic.

6. **Chat history is in SQLite; what breaks at two replicas?** Each pod has its own file on an `emptyDir`, so a follow-up question can land on a pod that never saw the first message, and the history disappears when the pod restarts. The fix is a shared store such as Redis or Postgres, or sticky sessions as a stopgap. I kept it on purpose and listed it as a known limitation.

7. **How do you know a retrieval change is safe, and how do you know the gate works?**
   - Every change runs a deterministic eval on a synthetic golden set, and the build stops if any gated metric drops below its floor or more than 0.01 below the baseline.
   - The gate is proven to work by a negative control: a config with a known real bug must be rejected on its measured metrics on every run; a crash does not count.
   - Limits: the set is synthetic and written by the system's authors, so it catches regressions, not real-world quality.

8. **What's in your image, and what would you do about a critical CVE in the base?**
   - A slim Debian Python base, the virtualenv and the data; no build tools and no pip; running as uid 10001.
   - The scan fails on fixable HIGH or CRITICAL findings. For a base CVE: bump the base digest once the fix is published, rebuild and re-scan.
   - If there is no fix yet, the finding can still ship, because of `--ignore-unfixed`. It is listed in a second, report-only scan (`trivy-image-all.json`), not in the gate's report or the SBOM. I would assess whether the vulnerable package is reachable, and record an exception with a reason and a date.

9. **A request is slow: how would you find where?**
   - Take the `X-Trace-Id` from the response and find the trace. Its spans (`rag.retrieve`, plus `rag.rewrite` and `rag.generate` on `/chat`) show which step took the time.
   - The logs with the same trace id show what happened inside it.
   - The retrieval-duration histogram shows whether it is one request or a trend.

10. **What's missing before real production traffic?**
    - TLS end to end, real per-user authentication and rate limits;
    - a shared chat store;
    - alerting and dashboards on the metrics;
    - backups;
    - cost controls and budgets;
    - an applied, tested infrastructure;
    - an eval set that is larger, independent, and built from real queries.
