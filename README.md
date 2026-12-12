# eval-gated-rag-deploy

A small retrieval-augmented (RAG) API, shipped the production way: Docker, Kubernetes (kind in CI), Terraform for AWS ECS Fargate (mock-tested, never applied), OpenTelemetry, and a retrieval eval gate tracked in MLflow.

**The point of the repo in one line:** a change that drops any gated retrieval metric more than 0.01 below the baseline, on a synthetic golden set, cannot reach the cluster, and the CI run shows it being stopped. *(Link to that run: TODO-after-green.)*

> Status: built and checked on a Windows PC, and the container and kind checks rehearsed on a local Apple Silicon machine on 2026-12-12. Nothing has run in CI yet. Every sentence below that says "CI proves" or quotes a CI number is marked **TODO-after-green** until there is a run to link.

## What it is

- **The service** (`src/ragapi`): FastAPI app with `/healthz`, `/readyz`, `/version`, `/search`, `/chat`, `/chat/stream`. Hybrid retrieval: BM25 plus a dense index, merged with reciprocal rank fusion (RRF). The dense side uses an **offline embedder** (hashed character n-grams, no model download, no network), so the service starts with no key at all. An optional Gemini mode exists in code and is tested against a stub only; it has **not been run live**.
- **The gate** (`src/ragapi/eval`, `eval/`): 80 gated golden queries in four categories over 60 synthetic invoices. A pure function compares the results with `eval/baseline.json` and `eval/gate.toml` and sets the exit code. A deliberately broken config (whitespace tokenizer) must be **rejected on its measured metrics** on every run (a crash does not count), which proves the gate can fail.
- **Tracking**: every CI run logs four configs to MLflow (sqlite store) and uploads the store as an artifact.
- **Delivery**: multi-stage non-root image; Trivy scan that fails closed; deploy to a real kind cluster with smoke, parity, telemetry, NetworkPolicy and rolling-restart checks; push to GHCR from `main` only, with a build-provenance attestation.
- **AWS**: Terraform for ECS Fargate behind a load balancer, unit-tested with `mock_provider` (`terraform test`). **Never applied.** No AWS account was used.

It started from the retrieval core of [invoice-hybrid-rag-mcp](https://github.com/salarwaleed/invoice-hybrid-rag-mcp) (commit `14cdbff`). Kept: the BM25 tokenizer, chunker, RRF fusion, chat memory and metrics. Replaced: ChromaDB and Gemini embeddings (now an in-memory index and the offline embedder), import-time start-up (now an app factory with a lifespan hook), and live PDF extraction (now a committed structured corpus). Dropped: the MCP server, Slack bot, Gmail and the LLM judge; they stay in that repo.

## Architecture

```mermaid
flowchart LR
  subgraph CI["GitHub Actions (amd64)"]
    lint[lint] --> build
    test[test] --> build
    eval[eval-gate] --> build
    iac[iac: terraform test, tflint, trivy config] --> build
    build[build: image tar + sha256] --> scan[scan: Trivy, fail closed]
    build --> kind[deploy-kind]
    scan --> push[push to GHCR + attestation, main only]
    kind --> push
  end

  subgraph K8s["kind cluster, namespace rag (Pod Security: restricted)"]
    smoke["smoke Job (rag-client)"] -->|":8000"| svc[Service rag-api]
    svc --> api1[API pod]
    svc --> api2[API pod]
    api1 -->|"OTLP :4318"| col[OTel collector]
    api2 -->|"OTLP :4318"| col
    smoke -->|":8889 metrics"| col
  end

  kind -.-> K8s
  tf["infra/terraform: ECS Fargate, ALB, ECR, OIDC role"] -. "terraform test (mocks only)" .-> iac
```

## Where it ran

| Check | GitHub runners (amd64): the proof of record, once CI has run | Local Apple Silicon machine (arm64, kind): rehearsal before push, 2026-12-12 | AWS: plan-only, `terraform test` with mocks, never applied |
|---|---|---|---|
| Unit and API tests (164 on the PC) | TODO-after-green | not run there | n/a |
| Eval gate, negative control, MLflow logging | TODO-after-green | not run there | n/a |
| Terraform `fmt`, `validate`, `tflint`, `terraform test` (26 tests) | TODO-after-green | not run there | mock provider only |
| `trivy config`, kubeconform, hadolint, actionlint, zizmor, pin test | TODO-after-green | not run there | n/a |
| Docker build; runs as non-root | TODO-after-green | built inside the VM; self-test answered as uid 10001 | n/a |
| Trivy image scan (fail-closed assertions) | TODO-after-green | not run there: the arm64 image's tar was scanned on the Windows PC (0 fixable HIGH or CRITICAL; 47 unfixed HIGH on record) | n/a |
| kind deploy under Pod Security `restricted`; rollout | TODO-after-green | 2/2 ready; rolling restart under load, 1,114 requests, 0 failed | n/a |
| Smoke and parity | TODO-after-green | 6 smoke checks; deployed metrics equal the gated ones | n/a |
| Telemetry reaches the collector; key absent from its log | TODO-after-green | all four checks | n/a |
| NetworkPolicy enforced on a running pod (ingress and egress; see Known gaps) | TODO-after-green | 9 of 9 checks | n/a |
| Push to GHCR; attestation verifies | TODO-after-green (main only) | never | n/a |
| ECS, ALB, ECR, IAM, OIDC deploy role | never | never | mock-tested only, never applied |

The local machine is arm64 and CI is amd64. The rehearsal shows the Dockerfile, manifests, scripts and telemetry path working on arm64. It does not run the image bytes CI will publish; CI becomes the proof of record once it has run.

## Eval results

Measured on the PC on 2026-12-12 with `uv run python -m ragapi.eval.harness --config eval/configs/<name>.toml` (k = 3, 80 gated queries). CI run link: TODO-after-green.

| Config | Recall | Hit rate | MRR | Precision |
|---|---|---|---|---|
| **default (hybrid)**: the baseline | **0.8927** | **0.9625** | **0.8833** | **0.4458** |
| bm25-only | 0.7844 | 0.8125 | 0.7375 | 0.4375 |
| dense-only | 0.7688 | 0.8500 | 0.8229 | 0.3958 |
| regressed-tokenizer (negative control; must fail) | 0.7521 | 0.8750 | 0.7500 | 0.3542 |

Gate rule: every gated metric (overall and the four gated categories) must be at or above its floor (baseline minus 0.03) and no more than 0.01 below the baseline. A rise is never limited. A pull request that trades one metric for another must change `eval/baseline.json` where a reviewer sees it.

What the gate is, honestly: a deterministic regression check on a synthetic set written by the same people as the system. It says nothing about answer quality with a real language model.

## How to run

Needs [uv](https://docs.astral.sh/uv/) and nothing else for the Python parts (uv fetches Python 3.14).

```bash
uv sync --frozen
uv run pytest -q                                   # offline; sockets blocked
uv run uvicorn ragapi.app:app --port 8000          # no key needed; /healthz, /search ...
uv run python -m ragapi.eval.gate                  # exit 0 = gate passes
uv run python -m ragapi.eval.gate --config eval/configs/regressed-tokenizer.toml --expect-fail   # exit 0 = rejected, as it must be
uv run python -m ragapi.eval.tracking              # four MLflow runs into mlruns/
uv run mlflow ui --backend-store-uri sqlite:///mlruns/mlflow.db
```

Terraform (no credentials, no AWS account; the mock provider makes no calls):

```bash
cd infra/terraform/envs/dev        # and infra/terraform/bootstrap
terraform init -backend=false -lockfile=readonly
terraform test
```

On Windows, `scripts/check-local.ps1` runs the checks that need no containers and prints one PASS, FAIL, SKIP or TODO line each (SKIP and TODO lines did not run).

Container, kind and the end-to-end checks need Docker, kind, kubectl, jq and Trivy (versions and checksums in `tools.lock`). The scripts take the same three arguments everywhere:

```bash
for s in 10-build 20-scan 30-kind-up 40-deploy 50-smoke 60-otel-check 70-netpol-check 80-rollout-check; do
  bash scripts/e2e/$s.sh rag-api:dev rag out || { bash scripts/e2e/90-diagnostics.sh rag-api:dev rag out; break; }
done
bash scripts/e2e/99-kind-down.sh rag-api:dev rag out
```

`50-smoke.sh` expects the gate's `eval-results.json` in `out/`.

## Repository layout

| Path | What |
|---|---|
| `src/ragapi/` | the service, the eval harness and gate, telemetry, the smoke client |
| `eval/`, `data/` | golden set, gate floors, baseline, configs; the synthetic corpus |
| `Dockerfile`, `.dockerignore` | multi-stage non-root image; the build context is an allow-list |
| `deploy/k8s/` | kustomize base, OTel collector, `kind` and `prod-example` overlays |
| `scripts/e2e/` | the deploy and check scripts CI runs |
| `infra/terraform/` | `bootstrap/` (state bucket, OIDC provider, deploy role), `modules/`, `envs/dev/` with mock tests |
| `.github/workflows/ci.yml` | the eight-job pipeline |
| `examples/workflows/deploy-aws.yml` | OIDC deploy to ECS: an example, **never run** |
| `docs/` | [security](docs/security.md), [ADRs](docs/adr/), [pins](docs/pins.md), [the AWS decision](docs/aws-deploy-decision.md) |
| `LEARN.md` | a teaching guide to everything above |

## Known limitations

- **Hybrid loses to BM25 on exact invoice ids.** Exact-id recall is 0.7208 for hybrid against 0.8875 for BM25 alone: the n-gram embedder ranks similar-looking ids close together, and fusion lets them in. Hybrid is still the default because it wins overall (0.8927 against 0.7844), mainly on word-form variants (1.00 against 0.45). A real system would route id-shaped queries to BM25 first.
- **Three `item_keyword` golden queries are under-labelled.** Each lists one relevant chunk where the corpus holds more than one matching item, so precision and MRR in that category read lower than the retrieval deserves. They are left as they are rather than tuned after measurement.
- **The corpus is synthetic.** 60 invoices made by `scripts/make_corpus.py --seed 7`, built around the three sample invoices carried over from the invoice repo's test data, with their customer renamed to an invented one. Placeholder companies only.
- **Paraphrase queries are reported, not gated.** The offline embedder matches character shapes, not meaning; paraphrase recall is 0.17. That is a stated cost of having no model download.
- **MLflow uses `start_run`, not `mlflow.genai.evaluate`.** The genai API was tried first; on the sqlite store it ran out of database connections while logging per-row traces, and it was slow. There is no LLM judge here.
- **Chat history is per pod** (SQLite on an `emptyDir`). With two replicas a follow-up can land on a pod that never saw the first message. The fix is an external store.
- **The AWS code has never been applied.** Mock tests prove the configuration's logic, not that AWS accepts it. See [docs/aws-deploy-decision.md](docs/aws-deploy-decision.md).
- **The HPA in `prod-example` is never exercised**: kind has no metrics server. It is rendered and schema-checked only.
- **arm64 rehearsal, amd64 publish.** Only amd64 images are published.
- **Unfixed HIGH findings ship.** The scan fails only on HIGH or CRITICAL findings that have a fix. On 2026-12-12 the image had none of those, and 47 HIGH with no fix yet, all in Debian base packages (util-linux, ncurses, perl-base, systemd libraries and others). Each is listed in the scan job's full report, `trivy-image-all.json`.
- **No scheduled scan and no update bot.** A new CVE in a pinned base image shows up on the next push. Pins are updated by hand.
- **The gate is enforced by the workflow**, and by branch protection only if a ruleset on `main` requires the checks.
- **The body-size check keeps one message object per arriving fragment.** The 32 KiB byte limit holds, but a chunked body sent in tiny fragments costs one small Python object per fragment, and replaying them one at a time from the front of a list is quadratic in their number. The bytes are capped at 32 KiB; the number of fragments is not capped by this code (an empty fragment adds nothing to the count), and the cost is not measured.
- **A key holder can push other sessions out of the shared chat history.** By design: every client uses the one API key, session ids are chosen by the client, and the history keeps at most 1,000 sessions and 16 MiB, oldest out first. So one client sending many sessions or long answers evicts other clients' older sessions.
- **NetworkPolicy is tested on a running pod, not on a pod's first moments.** kind's default network plugin lets a brand-new pod's first packets through, so the policy check waits 5 seconds before it connects. See Known gaps in [docs/security.md](docs/security.md).

Built with AI coding agents under my direction.

## License

MIT. See [LICENSE](LICENSE).
