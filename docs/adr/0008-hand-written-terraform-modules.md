# 0008. Small hand-written Terraform modules

`network`, `ecr`, `alb`, `ecs_service`, `github_oidc`, instead of the community `terraform-aws-modules`. Every resource can be explained line by line; the community modules hide resources, are brittle under a mock provider, and bring scanner findings that cannot be fixed here.

**Cost:** about 500 lines of HCL. A team would normally use the community modules.
