# modules/github_oidc: the trust is exact, and the deploy policy is as narrow
# as IAM allows. A test for "no *" alone would pass a trust with no sub
# condition, which any GitHub repository could assume, so both conditions and
# their operator are asserted.

mock_provider "aws" {
  source = "./tests/mocks"
}

variables {
  role_name                  = "rag-test-github-deploy"
  oidc_provider_arn          = "arn:aws:iam::123456789012:oidc-provider/token.actions.githubusercontent.com"
  github_repository          = "salarwaleed/eval-gated-rag-deploy"
  github_environment         = "production"
  ecr_repository_arn         = "arn:aws:ecr:us-east-1:123456789012:repository/rag-test"
  ecs_cluster_arn            = "arn:aws:ecs:us-east-1:123456789012:cluster/rag-test"
  ecs_service_arn            = "arn:aws:ecs:us-east-1:123456789012:service/rag-test/rag-test"
  task_definition_family_arn = "arn:aws:ecs:us-east-1:123456789012:task-definition/rag-test:*"
  pass_role_arns = [
    "arn:aws:iam::123456789012:role/rag-test-execution",
    "arn:aws:iam::123456789012:role/rag-test-task",
  ]
}

run "trust_is_exact" {
  command = apply

  module {
    source = "../modules/github_oidc"
  }

  assert {
    condition     = length(jsondecode(aws_iam_role.deploy.assume_role_policy).Statement) == 1
    error_message = "The trust policy must have exactly one statement."
  }

  assert {
    condition     = jsondecode(aws_iam_role.deploy.assume_role_policy).Statement[0].Action == "sts:AssumeRoleWithWebIdentity"
    error_message = "The trust must be for web identity only."
  }

  assert {
    condition     = keys(jsondecode(aws_iam_role.deploy.assume_role_policy).Statement[0].Condition) == ["StringEquals"]
    error_message = "The trust conditions must use StringEquals and no other operator."
  }

  assert {
    condition     = jsondecode(aws_iam_role.deploy.assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:aud"] == "sts.amazonaws.com"
    error_message = "The trust must have an aud condition equal to sts.amazonaws.com."
  }

  assert {
    condition     = jsondecode(aws_iam_role.deploy.assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:sub"] == "repo:salarwaleed/eval-gated-rag-deploy:environment:production"
    error_message = "The trust must have a sub condition equal to this repository's production environment."
  }
}

run "deploy_policy_is_narrow" {
  command = apply

  module {
    source = "../modules/github_oidc"
  }

  assert {
    condition = alltrue([
      for a in flatten([for s in jsondecode(aws_iam_role_policy.deploy.policy).Statement : flatten([s.Action])]) :
      !strcontains(a, "*") && (a == "iam:PassRole" || !startswith(a, "iam:"))
    ])
    error_message = "No wildcard action, and no IAM action other than iam:PassRole."
  }

  # Resource "*" on exactly two actions, which IAM cannot scope.
  assert {
    condition = toset(flatten([
      for s in jsondecode(aws_iam_role_policy.deploy.policy).Statement :
      flatten([s.Action]) if contains(flatten([s.Resource]), "*")
      ])) == toset([
      "ecr:GetAuthorizationToken",
      "ecs:DescribeTaskDefinition",
    ])
    error_message = "Resource \"*\" may appear for exactly ecr:GetAuthorizationToken and ecs:DescribeTaskDefinition."
  }

  assert {
    condition = alltrue([
      for s in jsondecode(aws_iam_role_policy.deploy.policy).Statement :
      s.Resource == var.task_definition_family_arn
      if contains(flatten([s.Action]), "ecs:RegisterTaskDefinition")
    ])
    error_message = "ecs:RegisterTaskDefinition must be scoped to the one task-definition family."
  }

  assert {
    condition = alltrue([
      for s in jsondecode(aws_iam_role_policy.deploy.policy).Statement :
      try(s.Condition.ArnEquals["ecs:cluster"], "") == var.ecs_cluster_arn && s.Resource == var.ecs_service_arn
      if contains(flatten([s.Action]), "ecs:UpdateService")
    ])
    error_message = "ecs:UpdateService must be limited to the one service and conditioned on the one cluster."
  }

  assert {
    condition = alltrue([
      for s in jsondecode(aws_iam_role_policy.deploy.policy).Statement :
      try(s.Condition.StringEquals["iam:PassedToService"], "") == "ecs-tasks.amazonaws.com" && toset(flatten([s.Resource])) == toset(var.pass_role_arns)
      if contains(flatten([s.Action]), "iam:PassRole")
    ])
    error_message = "iam:PassRole must name only the two task roles and be conditioned on ecs-tasks.amazonaws.com."
  }
}

run "wider_task_definition_scope_rejected" {
  command = plan

  module {
    source = "../modules/github_oidc"
  }

  variables {
    task_definition_family_arn = "arn:aws:ecs:us-east-1:123456789012:task-definition/*"
  }

  expect_failures = [var.task_definition_family_arn]
}

run "wildcard_repository_rejected" {
  command = plan

  module {
    source = "../modules/github_oidc"
  }

  variables {
    github_repository = "salarwaleed/*"
  }

  expect_failures = [var.github_repository]
}

run "wildcard_environment_rejected" {
  command = plan

  module {
    source = "../modules/github_oidc"
  }

  variables {
    github_environment = "*"
  }

  expect_failures = [var.github_environment]
}
