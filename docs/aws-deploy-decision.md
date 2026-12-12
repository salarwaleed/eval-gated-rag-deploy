# A real AWS run: is it worth it?

A decision for the repository owner only. No automation, CI job or agent does any part of it: it needs the owner's identity, card and credentials. Nothing in this repo depends on it.

## Recommendation

Yes, later, as one evening, after CI is green and LEARN.md has been worked through. It is the cheapest single step that turns "wrote and mock-tested Terraform for ECS Fargate" into "applied it once, evidence in `docs/aws-run/`". Until then, the honest line is the first one.

## Cost (estimates)

From AWS list prices for us-east-1 as read on 2026-12-11; check the pricing pages again before starting.

| Item | Per hour |
|---|---|
| Application load balancer | about $0.0225 (plus a small capacity-unit charge) |
| Two Fargate tasks (0.25 vCPU, 0.5 GB each) | about $0.025 |
| Public IPv4 addresses (load balancer and tasks) | about $0.02 |
| NAT gateway (default mode only; demo mode has none) | about $0.045 |

The sums, from the table:
- demo mode (no NAT gateway): $0.0225 + $0.025 + $0.02 = **$0.0675 an hour**;
- default mode: $0.0675 + $0.045 = **$0.1125 an hour**. This keeps the table's $0.02 for public addresses; in default mode the tasks have none, but the NAT gateway has one, so it is slightly high.

- **One evening, then destroyed:** about $0.07 to $0.11 an hour, so 3 x $0.1125 = $0.34 at most: **under $1 for three hours**.
- **Forgotten and left running for a month (730 hours):** 730 x $0.0675 = **about $49** in demo mode, 730 x $0.1125 = **about $82** with the NAT gateway, plus the load balancer's capacity units, NAT data processing and logs, which these sums leave out.

AWS's Free plan gives sign-up credits that would cover an evening many times over. Its exact terms (whether a card is needed, whether it can ever bill, when the account closes) were **not checked**; read them on the day.

## Steps (all the owner's own)

1. **Account.** Create the account, turn on MFA for the root user, and create a budget alert at $5.
2. **Admin user.** Create one IAM admin user with MFA for this exercise, install the AWS CLI, and sign in on your own terminal. Keys stay on your machine, out of every file in this repo and every chat.
3. **Keys as SSM parameters, by hand.** Create SecureString `/rag/api-key` with a random value (for example from `openssl rand -hex 32`). Terraform will only ever see its name. Skip `/rag/model-key`: a model key switches the task to the Gemini provider, which the CI image does not include (it is built without the `gemini` extra), so Terraform refuses `model_key_parameter_name` unless `image_includes_gemini = true`. Live mode needs an image built with that extra first.
4. **Bootstrap.** In `infra/terraform/bootstrap`:
   `terraform init` then `terraform apply -var state_bucket_name=<globally unique name>`
   This creates the state bucket, the GitHub OIDC provider and the deploy role, with local state. Keep that state file safe and out of git (`*.tfstate*` is ignored).
5. **GitHub `production` environment.** Before anything can use the deploy role, create the environment with **deployments allowed from `main` only** and **yourself as required reviewer**. The role trusts any job that names this environment, so this setting is the real lock on it.
   - Set repository variables `AWS_DEPLOY_ROLE_ARN` (bootstrap output) and `AWS_ECR_REPOSITORY_URL`.
   - Optional hardening: change the repository's OIDC subject template to include `repository_id`, and change the `sub` in `modules/github_oidc` to match. This guards against the repository name being reused after a rename or delete.
6. **The environment, in three phases** (the service needs an image in ECR before its tasks can start). In `infra/terraform/envs/dev`, optionally copy `backend.tf.example` to `backend.tf` with the bucket name, then `terraform init`. Pass your own address as `-var 'allowed_cidrs=["<your address>/32"]'` on each apply, or put it in a git-ignored `*.auto.tfvars`. **Never put it in `demo.tfvars` or any committed file.**
   - a. `terraform apply -target=module.ecr -var-file=demo.tfvars ...` to create the repository.
   - b. Copy the CI image into it from a machine with Docker:
     - `docker pull ghcr.io/salarwaleed/eval-gated-rag-deploy:sha-<short>`
     - `aws ecr get-login-password | docker login --username AWS --password-stdin <registry>`
     - tag the image and push it.
   - c. `terraform apply -var-file=demo.tfvars -var 'image=<ecr url>@sha256:<digest>' -var api_key_parameter_name=/rag/api-key -var 'allowed_cidrs=[...]'`
   Demo mode is plain HTTP, so the API key crosses the internet in clear. That is why the load balancer accepts your address only.
7. **Try it.** Wait for the service to be stable, then call `http://<load balancer dns>/healthz`, and `/search` with the `X-API-Key` header. Later deploys can use `examples/workflows/deploy-aws.yml` copied into `.github/workflows/`, approving each run as the reviewer.
8. **Evidence.** Save the apply summary, `aws ecs describe-services` output, the curl output and one CloudWatch Logs screenshot into `docs/aws-run/`. Remove account ids and IP addresses from each before committing.
9. **Clean up.**
   - `terraform destroy` in `envs/dev`, then in `bootstrap` (empty the versioned state bucket first).
   - Delete the SSM parameter.
   - Check by hand that no load balancer, NAT gateway, elastic IP, ECR image or log group is left.
   - Look at Billing the next day, and delete the admin user.
10. **README.** Change the AWS column to "applied once on <date>, destroyed; evidence in docs/aws-run".

## What to expect

A first real apply usually fails on details mocks cannot see (a name too long, a missing permission, an ordering issue); allow two to five rounds. Paste the error text, never credentials, fix the code, and re-apply.

**Risks:**
- forgetting to destroy burns credits;
- the deploy role is only as safe as the `production` environment's protection;
- the admin user should not outlive the exercise.
