# Applied once, by a human, with a local state file: the S3 bucket that holds
# envs/dev state, the GitHub OIDC identity provider, and the deploy role.
# Never applied by this repo's CI.

provider "aws" {
  region = var.region

  default_tags {
    tags = {
      project    = "eval-gated-rag-deploy"
      managed_by = "terraform"
      stack      = "bootstrap"
    }
  }
}

data "aws_caller_identity" "current" {}

locals {
  account_id = data.aws_caller_identity.current.account_id

  # envs/dev names every resource from var.app_name in the same way
  # (modules/ecr, modules/ecs_service). Bootstrap runs first, so it builds the
  # ARNs from those names instead of reading them.
  ecr_repository_arn         = "arn:aws:ecr:${var.region}:${local.account_id}:repository/${var.app_name}"
  ecs_cluster_arn            = "arn:aws:ecs:${var.region}:${local.account_id}:cluster/${var.app_name}"
  task_definition_family_arn = "arn:aws:ecs:${var.region}:${local.account_id}:task-definition/${var.app_name}:*"
  ecs_service_arn            = "arn:aws:ecs:${var.region}:${local.account_id}:service/${var.app_name}/${var.app_name}"
  task_role_arns = [
    "arn:aws:iam::${local.account_id}:role/${var.app_name}-execution",
    "arn:aws:iam::${local.account_id}:role/${var.app_name}-task",
  ]
}

# Access logging for the state bucket would need a second bucket; the state is
# written by one person, and versioning keeps every revision.
# trivy:ignore:AVD-AWS-0089
resource "aws_s3_bucket" "state" {
  bucket = var.state_bucket_name
}

resource "aws_s3_bucket_versioning" "state" {
  bucket = aws_s3_bucket.state.id

  versioning_configuration {
    status = "Enabled"
  }
}

# SSE-S3 (AES-256) instead of a customer-managed KMS key: no monthly key cost,
# and the state holds no secret values (keys are SSM parameter names only).
# trivy:ignore:AVD-AWS-0132
resource "aws_s3_bucket_server_side_encryption_configuration" "state" {
  bucket = aws_s3_bucket.state.id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_public_access_block" "state" {
  bucket = aws_s3_bucket.state.id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_policy" "state" {
  bucket = aws_s3_bucket.state.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "DenyInsecureTransport"
      Effect    = "Deny"
      Principal = "*"
      Action    = "s3:*"
      Resource  = [aws_s3_bucket.state.arn, "${aws_s3_bucket.state.arn}/*"]
      Condition = { Bool = { "aws:SecureTransport" = "false" } }
    }]
  })

  depends_on = [aws_s3_bucket_public_access_block.state]
}

resource "aws_iam_openid_connect_provider" "github" {
  url            = "https://token.actions.githubusercontent.com"
  client_id_list = ["sts.amazonaws.com"]
}

module "deploy_role" {
  source = "../modules/github_oidc"

  role_name                  = "${var.app_name}-github-deploy"
  oidc_provider_arn          = aws_iam_openid_connect_provider.github.arn
  github_repository          = var.github_repository
  github_environment         = var.github_environment
  ecr_repository_arn         = local.ecr_repository_arn
  ecs_cluster_arn            = local.ecs_cluster_arn
  ecs_service_arn            = local.ecs_service_arn
  task_definition_family_arn = local.task_definition_family_arn
  pass_role_arns             = local.task_role_arns
}
