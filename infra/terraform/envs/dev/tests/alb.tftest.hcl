# modules/alb: only the listed ranges and ports get in, and plain HTTP is
# refused for the open internet.

mock_provider "aws" {
  source = "./tests/mocks"
}

variables {
  name              = "rag-test"
  vpc_id            = "vpc-test"
  vpc_cidr          = "10.0.0.0/16"
  public_subnet_ids = ["subnet-a", "subnet-b"]
  allowed_cidrs     = ["203.0.113.0/24", "198.51.100.7/32"]
}

run "http_only_mode" {
  command = apply

  module {
    source = "../../modules/alb"
  }

  assert {
    condition     = toset([for r in aws_vpc_security_group_ingress_rule.clients : r.cidr_ipv4]) == toset(var.allowed_cidrs)
    error_message = "Ingress must come from exactly the listed CIDRs."
  }

  assert {
    condition     = toset([for r in aws_vpc_security_group_ingress_rule.clients : r.from_port]) == toset([80]) && length(aws_vpc_security_group_ingress_rule.clients) == 2
    error_message = "HTTP-only mode must open port 80 only, once per listed CIDR."
  }

  assert {
    condition     = length(aws_lb_listener.https) == 0 && aws_lb_listener.http.default_action[0].type == "forward"
    error_message = "Without a certificate there is one HTTP listener that forwards."
  }

  assert {
    condition     = aws_lb_target_group.this.health_check[0].path == "/readyz"
    error_message = "The target group must health-check the readiness route."
  }

  assert {
    condition     = aws_vpc_security_group_egress_rule.to_tasks.cidr_ipv4 == var.vpc_cidr && aws_vpc_security_group_egress_rule.to_tasks.from_port == 8000
    error_message = "The load balancer may only send to the task port inside the VPC."
  }
}

run "https_mode" {
  command = apply

  module {
    source = "../../modules/alb"
  }

  variables {
    certificate_arn = "arn:aws:acm:us-east-1:123456789012:certificate/00000000-0000-0000-0000-000000000000"
    allowed_cidrs   = ["0.0.0.0/0"]
  }

  assert {
    condition     = length(aws_lb_listener.https) == 1 && aws_lb_listener.https[0].port == 443
    error_message = "With a certificate there must be a 443 listener."
  }

  assert {
    condition     = aws_lb_listener.http.default_action[0].type == "redirect" && aws_lb_listener.http.default_action[0].redirect[0].protocol == "HTTPS"
    error_message = "With a certificate, port 80 must only redirect to HTTPS."
  }

  assert {
    condition     = toset([for r in aws_vpc_security_group_ingress_rule.clients : r.from_port]) == toset([80, 443])
    error_message = "HTTPS mode must open exactly ports 80 and 443."
  }
}

run "http_only_rejects_open_internet" {
  command = plan

  module {
    source = "../../modules/alb"
  }

  variables {
    allowed_cidrs = ["0.0.0.0/0"]
  }

  expect_failures = [var.allowed_cidrs]
}

run "http_only_rejects_range_wider_than_24" {
  command = plan

  module {
    source = "../../modules/alb"
  }

  variables {
    allowed_cidrs = ["203.0.113.7/32", "198.51.0.0/16"]
  }

  expect_failures = [var.allowed_cidrs]
}

# A missing allowed_cidrs is a hard error from Terraform itself (no default),
# which a test cannot catch; an empty list is the closest case and is refused.
run "empty_allowed_cidrs_rejected" {
  command = plan

  module {
    source = "../../modules/alb"
  }

  variables {
    allowed_cidrs = []
  }

  expect_failures = [var.allowed_cidrs]
}
