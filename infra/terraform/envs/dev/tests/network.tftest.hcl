# modules/network: two zones, NAT switchable, flow logs on, default group shut.

mock_provider "aws" {
  source = "./tests/mocks"
}

variables {
  name = "rag-test"
  azs  = ["us-east-1a", "us-east-1b"]
}

run "with_nat" {
  command = apply

  module {
    source = "../../modules/network"
  }

  assert {
    condition     = length(aws_nat_gateway.this) == 1 && length(aws_route_table.private.route) == 1
    error_message = "Default mode has one NAT gateway and a private default route through it."
  }

  assert {
    condition     = alltrue([for s in aws_subnet.public : s.map_public_ip_on_launch == false])
    error_message = "Public subnets must not hand out public IPs to everything launched in them."
  }

  assert {
    condition     = toset([for s in aws_subnet.public : s.availability_zone]) == toset(var.azs)
    error_message = "Public subnets must span both zones."
  }

  assert {
    condition     = aws_flow_log.this.traffic_type == "ALL" && aws_cloudwatch_log_group.flow_logs.retention_in_days > 0
    error_message = "Flow logs must record all traffic into a log group with retention."
  }

  assert {
    condition     = length(aws_default_security_group.this.ingress) == 0 && length(aws_default_security_group.this.egress) == 0
    error_message = "The default security group must have no rules."
  }
}

run "demo_without_nat" {
  command = apply

  module {
    source = "../../modules/network"
  }

  variables {
    enable_nat = false
  }

  assert {
    condition     = length(aws_nat_gateway.this) == 0 && length(aws_eip.nat) == 0
    error_message = "With enable_nat = false there is no NAT gateway and no elastic IP."
  }
}

run "one_zone_rejected" {
  command = plan

  module {
    source = "../../modules/network"
  }

  variables {
    azs = ["us-east-1a", "us-east-1a"]
  }

  expect_failures = [var.azs]
}
