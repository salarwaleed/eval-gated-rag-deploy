# 0007. Terraform checked with mock tests, not a dummy-credential plan

`terraform test` with `mock_provider "aws"`, plus `fmt -check`, `validate`, tflint and `trivy config`.

- Mock tests need no credentials and no network after `init`. They are real unit tests with assertions, for example "tasks get no public IP" and "the OIDC trust has an exact `sub`".
- A plan with dummy keys needs fake access keys and skip flags in the provider block, breaks on any data source that calls AWS, and invites the question "why are there keys in CI".

**Limit, stated plainly:** mocks prove the configuration and its logic. They do not prove AWS accepts it; only an apply does ([aws-deploy-decision.md](../aws-deploy-decision.md)).
