# Composition tests for the dev root: the modules wire together, and the two
# modes (default and demo) place the tasks as intended. Module-level detail is
# in the other files in this folder.

mock_provider "aws" {
  source = "./tests/mocks"
}

variables {
  # 203.0.113.0/24 is a documentation range (RFC 5737), not anyone's address.
  allowed_cidrs          = ["203.0.113.0/24"]
  image                  = "registry.example/rag-dev:sha-abc1234"
  api_key_parameter_name = "/rag/api-key"
}

run "default_mode_tasks_private_no_public_ip" {
  command = apply

  assert {
    condition     = module.ecs_service.network.assign_public_ip == false
    error_message = "Default mode must not give tasks a public IP."
  }

  assert {
    condition     = toset(module.ecs_service.network.subnets) == toset(module.network.private_subnet_ids)
    error_message = "Default mode must run tasks in the private subnets."
  }

  assert {
    condition     = module.ecs_service.ingress_source_security_group_id == module.alb.security_group_id
    error_message = "The task security group's only source must be the load balancer's group."
  }
}

# Same settings as demo.tfvars (a test cannot read a tfvars file).
run "demo_mode_tasks_public_with_ip" {
  command = apply

  variables {
    enable_nat              = false
    tasks_in_public_subnets = true
  }

  assert {
    condition     = module.ecs_service.network.assign_public_ip == true
    error_message = "Demo mode must give tasks a public IP (there is no NAT gateway)."
  }

  assert {
    condition     = toset(module.ecs_service.network.subnets) == toset(module.network.public_subnet_ids)
    error_message = "Demo mode must run tasks in the public subnets."
  }
}

run "private_tasks_without_nat_rejected" {
  command = plan

  variables {
    enable_nat              = false
    tasks_in_public_subnets = false
  }

  expect_failures = [var.tasks_in_public_subnets]
}

run "empty_api_key_parameter_name_rejected" {
  command = plan

  variables {
    api_key_parameter_name = ""
  }

  expect_failures = [var.api_key_parameter_name]
}
