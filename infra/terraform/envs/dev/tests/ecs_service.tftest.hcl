# modules/ecs_service: keys by reference only, least-privilege execution role,
# safe deploys, and the image and key-name guards. The shared variables set a
# model key, so they also say the image includes Gemini; the guard against a
# model key on the CI image (which lacks it) has its own run below.

mock_provider "aws" {
  source = "./tests/mocks"
}

variables {
  name                     = "rag-test"
  region                   = "us-east-1"
  vpc_id                   = "vpc-test"
  subnet_ids               = ["subnet-a", "subnet-b"]
  alb_security_group_id    = "sg-alb"
  target_group_arn         = "arn:aws:elasticloadbalancing:us-east-1:123456789012:targetgroup/rag-test/0123456789abcdef"
  ecr_repository_arn       = "arn:aws:ecr:us-east-1:123456789012:repository/rag-test"
  image                    = "registry.example/rag-test@sha256:0000000000000000000000000000000000000000000000000000000000000000"
  api_key_parameter_name   = "/rag/api-key"
  model_key_parameter_name = "/rag/model-key"
  image_includes_gemini    = true
}

run "keys_by_reference_and_scoped_role" {
  command = apply

  module {
    source = "../../modules/ecs_service"
  }

  # The SSM statement names exactly the listed parameters: no more, no wildcard.
  assert {
    condition = toset(flatten([
      for s in jsondecode(aws_iam_role_policy.execution.policy).Statement :
      flatten([s.Resource]) if contains(flatten([s.Action]), "ssm:GetParameters")
      ])) == toset([
      "arn:aws:ssm:us-east-1:123456789012:parameter/rag/api-key",
      "arn:aws:ssm:us-east-1:123456789012:parameter/rag/model-key",
    ])
    error_message = "ssm:GetParameters must name exactly the two listed parameter ARNs."
  }

  assert {
    condition = length([
      for s in jsondecode(aws_iam_role_policy.execution.policy).Statement : s
      if anytrue([for a in flatten([s.Action]) : startswith(a, "ssm:")])
    ]) == 1
    error_message = "Exactly one execution-role statement may grant SSM actions."
  }

  # Both keys under secrets, neither name nor value under environment.
  assert {
    condition = toset([
      for s in jsondecode(aws_ecs_task_definition.this.container_definitions)[0].secrets : s.name
    ]) == toset(["RAG_API_KEY", "GEMINI_API_KEY"])
    error_message = "Both keys must be passed through secrets[].valueFrom."
  }

  assert {
    condition = alltrue([
      for e in jsondecode(aws_ecs_task_definition.this.container_definitions)[0].environment :
      !contains(["RAG_API_KEY", "GEMINI_API_KEY"], e.name) && !startswith(e.value, "/rag/")
    ])
    error_message = "No key name or parameter name may appear under environment."
  }

  assert {
    condition     = jsondecode(aws_ecs_task_definition.this.container_definitions)[0].user == "10001:10001"
    error_message = "The container must run as the non-root user 10001."
  }

  assert {
    condition     = jsondecode(aws_ecs_task_definition.this.container_definitions)[0].readonlyRootFilesystem == true
    error_message = "The root filesystem must be read-only."
  }

  assert {
    condition     = aws_ecs_task_definition.this.runtime_platform[0].cpu_architecture == "X86_64"
    error_message = "The task must be X86_64, the architecture CI publishes."
  }

  assert {
    condition     = aws_vpc_security_group_ingress_rule.from_alb.referenced_security_group_id == "sg-alb" && aws_vpc_security_group_ingress_rule.from_alb.cidr_ipv4 == null
    error_message = "The only task ingress rule must come from the load balancer's group, not a CIDR."
  }

  assert {
    condition     = aws_cloudwatch_log_group.this.retention_in_days > 0
    error_message = "The log group must have a retention period."
  }

  assert {
    condition     = aws_ecs_service.this.desired_count >= 2
    error_message = "At least two tasks must run."
  }

  assert {
    condition     = aws_ecs_service.this.deployment_circuit_breaker[0].enable && aws_ecs_service.this.deployment_circuit_breaker[0].rollback
    error_message = "The deployment circuit breaker must be on, with rollback."
  }

  assert {
    condition     = one(aws_ecs_service.this.network_configuration).assign_public_ip == false
    error_message = "Tasks must not get a public IP unless asked for (demo mode)."
  }
}

run "offline_mode_has_only_the_api_key" {
  command = apply

  module {
    source = "../../modules/ecs_service"
  }

  variables {
    model_key_parameter_name = null
  }

  assert {
    condition = [
      for s in jsondecode(aws_ecs_task_definition.this.container_definitions)[0].secrets : s.name
    ] == ["RAG_API_KEY"]
    error_message = "Without a model key only RAG_API_KEY is passed."
  }

  assert {
    condition = toset(flatten([
      for s in jsondecode(aws_iam_role_policy.execution.policy).Statement :
      flatten([s.Resource]) if contains(flatten([s.Action]), "ssm:GetParameters")
    ])) == toset(["arn:aws:ssm:us-east-1:123456789012:parameter/rag/api-key"])
    error_message = "Without a model key the role may read the API-key parameter only."
  }
}

run "model_key_without_a_gemini_image_rejected" {
  command = plan

  module {
    source = "../../modules/ecs_service"
  }

  variables {
    image_includes_gemini = false
  }

  expect_failures = [var.model_key_parameter_name]
}

run "latest_tag_rejected" {
  command = plan

  module {
    source = "../../modules/ecs_service"
  }

  variables {
    image = "registry.example/rag-test:latest"
  }

  expect_failures = [var.image]
}

run "untagged_image_rejected" {
  command = plan

  module {
    source = "../../modules/ecs_service"
  }

  variables {
    image = "registry.example/rag-test"
  }

  expect_failures = [var.image]
}

run "empty_api_key_parameter_name_rejected" {
  command = plan

  module {
    source = "../../modules/ecs_service"
  }

  variables {
    api_key_parameter_name = ""
  }

  expect_failures = [var.api_key_parameter_name]
}

run "single_task_rejected" {
  command = plan

  module {
    source = "../../modules/ecs_service"
  }

  variables {
    desired_count = 1
  }

  expect_failures = [var.desired_count]
}
