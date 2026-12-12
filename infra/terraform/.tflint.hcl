# tflint for every Terraform folder: `tflint --init`, then
# `tflint --recursive --config "$PWD/.tflint.hcl"` from infra/terraform.
# Plugin version pinned (newest release at least 14 days old on 2026-12-11);
# tflint checks the release signature when it installs it.

config {
  call_module_type = "local"
}

plugin "terraform" {
  enabled = true
  preset  = "recommended"
}

plugin "aws" {
  enabled = true
  version = "0.50.0"
  source  = "github.com/terraform-linters/tflint-ruleset-aws"
}
