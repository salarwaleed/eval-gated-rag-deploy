# Architecture decision records

Each record says what was decided, what else was considered, and what the choice costs.

| # | Decision |
|---|---|
| [0001](0001-new-repo-with-a-trimmed-copy.md) | New repo with a trimmed copy of the invoice service |
| [0002](0002-what-is-vendored-replaced-dropped.md) | What is kept, replaced and dropped |
| [0003](0003-provider-seam-offline-default.md) | Provider seam: offline by default, Gemini optional |
| [0004](0004-python-3-14-slim-by-digest.md) | Python 3.14 slim base, pinned by digest |
| [0005](0005-kustomize-not-helm.md) | Plain manifests with kustomize, not Helm |
| [0006](0006-ecs-fargate-not-eks.md) | ECS Fargate, not EKS |
| [0007](0007-terraform-mock-tests-no-dummy-plan.md) | Terraform checked with mock tests, not a dummy-credential plan |
| [0008](0008-hand-written-terraform-modules.md) | Small hand-written Terraform modules |
| [0009](0009-gate-independent-of-mlflow.md) | The gate does not depend on MLflow |
| [0010](0010-trivy-binary-only.md) | One scanner, Trivy, as a verified binary |
| [0011](0011-push-last.md) | Push to the registry comes last |
| [0012](0012-no-update-bot-no-schedule.md) | No update bot, no scheduled workflow |
| [0013](0013-amd64-publish-arch-neutral-dockerfile.md) | Publish amd64; one architecture-neutral Dockerfile |
