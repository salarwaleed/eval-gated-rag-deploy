# Deploy role for GitHub Actions, assumed through OIDC: no stored AWS keys.
#
# Trust: only a workflow job in one repository that names one GitHub
# environment. Both conditions are StringEquals, so no wildcard can widen them.
# The real control on who may run such a job is that environment's protection
# rules in GitHub (branch limit and required reviewer), which this code cannot
# set: see docs/security.md.
#
# What the role is worth: it can register a task definition (of one family) and pass the
# execution role, so it can start a task that reads the SSM keys. It is as
# strong as the execution role.

locals {
  oidc_host = "token.actions.githubusercontent.com"
}

resource "aws_iam_role" "deploy" {
  name                 = var.role_name
  max_session_duration = 3600

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Federated = var.oidc_provider_arn }
      Action    = "sts:AssumeRoleWithWebIdentity"
      Condition = {
        StringEquals = {
          "${local.oidc_host}:aud" = "sts.amazonaws.com"
          "${local.oidc_host}:sub" = "repo:${var.github_repository}:environment:${var.github_environment}"
        }
      }
    }]
  })
}

resource "aws_iam_role_policy" "deploy" {
  name = "push-image-update-service"
  role = aws_iam_role.deploy.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        # Resource "*" is used for exactly two actions, because IAM offers no
        # resource-level scope for them: ecr:GetAuthorizationToken and
        # ecs:DescribeTaskDefinition.
        Sid      = "EcrAuth"
        Effect   = "Allow"
        Action   = "ecr:GetAuthorizationToken"
        Resource = "*"
      },
      {
        Sid    = "EcrPush"
        Effect = "Allow"
        Action = [
          "ecr:BatchCheckLayerAvailability",
          "ecr:BatchGetImage",
          "ecr:CompleteLayerUpload",
          "ecr:InitiateLayerUpload",
          "ecr:PutImage",
          "ecr:UploadLayerPart",
        ]
        Resource = var.ecr_repository_arn
      },
      {
        Sid      = "DescribeTaskDefinitions"
        Effect   = "Allow"
        Action   = "ecs:DescribeTaskDefinition"
        Resource = "*"
      },
      {
        # AWS sources disagree on whether RegisterTaskDefinition supports a
        # resource scope (the IAM service reference lists the task-definition
        # resource type; older ECS docs say "*" only). Scoped to the one family
        # here. If a real apply's deploy is denied with AccessDenied on this
        # action, change Resource to "*" for this one action and record it in
        # docs/security.md; the mock tests assert the scoped form.
        Sid      = "RegisterOneFamily"
        Effect   = "Allow"
        Action   = "ecs:RegisterTaskDefinition"
        Resource = var.task_definition_family_arn
      },
      {
        Sid      = "UpdateOneService"
        Effect   = "Allow"
        Action   = ["ecs:UpdateService", "ecs:DescribeServices"]
        Resource = var.ecs_service_arn
        Condition = {
          ArnEquals = { "ecs:cluster" = var.ecs_cluster_arn }
        }
      },
      {
        Sid      = "PassTaskRoles"
        Effect   = "Allow"
        Action   = "iam:PassRole"
        Resource = var.pass_role_arns
        Condition = {
          StringEquals = { "iam:PassedToService" = "ecs-tasks.amazonaws.com" }
        }
      },
    ]
  })
}
