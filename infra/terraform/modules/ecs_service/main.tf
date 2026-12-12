# ECS Fargate cluster, task definition and service for the API.
#
# Secrets rule: Terraform holds SSM parameter NAMES, never values. The task
# definition passes both keys through `secrets[].valueFrom`, so no key value is
# in state, in a tfvars file, in plan output or in the ECS console.

data "aws_caller_identity" "current" {}

locals {
  container_name = "api"
  account_id     = data.aws_caller_identity.current.account_id

  # Parameter names start with "/", so the ARN is ...:parameter + name.
  ssm_parameters = merge(
    { RAG_API_KEY = var.api_key_parameter_name },
    var.model_key_parameter_name == null ? {} : { GEMINI_API_KEY = var.model_key_parameter_name },
  )
  ssm_parameter_arns = {
    for env_name, param in local.ssm_parameters :
    env_name => "arn:aws:ssm:${var.region}:${local.account_id}:parameter${param}"
  }

  environment = {
    RAG_PROVIDER = var.model_key_parameter_name == null ? "offline" : "gemini"
    RAG_CHAT_DB  = "/data/chat.db"
  }

  # Both roles are assumed by ECS tasks of this account only.
  ecs_tasks_trust = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "ecs-tasks.amazonaws.com" }
      Action    = "sts:AssumeRole"
      Condition = { StringEquals = { "aws:SourceAccount" = local.account_id } }
    }]
  })
}

resource "aws_ecs_cluster" "this" {
  name = var.name

  setting {
    name  = "containerInsights"
    value = "enabled"
  }
}

# Logs hold request lines and trace ids, never keys or bodies (see
# docs/security.md); the default CloudWatch encryption is enough and a
# customer-managed KMS key would add a monthly cost.
# trivy:ignore:AVD-AWS-0017
resource "aws_cloudwatch_log_group" "this" {
  name              = "/ecs/${var.name}"
  retention_in_days = var.log_retention_days
}

resource "aws_iam_role" "execution" {
  name               = "${var.name}-execution"
  assume_role_policy = local.ecs_tasks_trust
}

resource "aws_iam_role_policy" "execution" {
  name = "pull-log-read-keys"
  role = aws_iam_role.execution.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        # ecr:GetAuthorizationToken has no resource-level scope in IAM.
        Sid      = "EcrAuth"
        Effect   = "Allow"
        Action   = "ecr:GetAuthorizationToken"
        Resource = "*"
      },
      {
        Sid    = "EcrPull"
        Effect = "Allow"
        Action = [
          "ecr:BatchCheckLayerAvailability",
          "ecr:BatchGetImage",
          "ecr:GetDownloadUrlForLayer",
        ]
        Resource = var.ecr_repository_arn
      },
      {
        Sid      = "WriteLogs"
        Effect   = "Allow"
        Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = "${aws_cloudwatch_log_group.this.arn}:*"
      },
      {
        # Exactly the listed parameters; SecureStrings under the AWS-managed
        # key need no kms:Decrypt grant.
        Sid      = "ReadKeys"
        Effect   = "Allow"
        Action   = "ssm:GetParameters"
        Resource = values(local.ssm_parameter_arns)
      },
    ]
  })
}

# The app makes no AWS calls, so the task role has no policy at all.
resource "aws_iam_role" "task" {
  name               = "${var.name}-task"
  assume_role_policy = local.ecs_tasks_trust
}

resource "aws_ecs_task_definition" "this" {
  family                   = var.name
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = var.cpu
  memory                   = var.memory
  execution_role_arn       = aws_iam_role.execution.arn
  task_role_arn            = aws_iam_role.task.arn

  # CI publishes an amd64 image only (ADR-13).
  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = "X86_64"
  }

  # Writable scratch space; the root filesystem is read-only.
  volume {
    name = "data"
  }

  volume {
    name = "tmp"
  }

  container_definitions = jsonencode([{
    name                   = local.container_name
    image                  = var.image
    essential              = true
    user                   = "10001:10001"
    readonlyRootFilesystem = true

    portMappings = [{
      containerPort = var.container_port
      protocol      = "tcp"
    }]

    environment = [for k, v in local.environment : { name = k, value = v }]
    secrets     = [for k, arn in local.ssm_parameter_arns : { name = k, valueFrom = arn }]

    mountPoints = [
      { sourceVolume = "data", containerPath = "/data", readOnly = false },
      { sourceVolume = "tmp", containerPath = "/tmp", readOnly = false },
    ]

    logConfiguration = {
      logDriver = "awslogs"
      options = {
        awslogs-group         = aws_cloudwatch_log_group.this.name
        awslogs-region        = var.region
        awslogs-stream-prefix = local.container_name
      }
    }
  }])
}

resource "aws_security_group" "task" {
  name        = "${var.name}-task"
  description = "API tasks: load balancer in on the container port, HTTPS out"
  vpc_id      = var.vpc_id
}

resource "aws_vpc_security_group_ingress_rule" "from_alb" {
  security_group_id            = aws_security_group.task.id
  description                  = "Only the load balancer may reach the tasks"
  referenced_security_group_id = var.alb_security_group_id
  from_port                    = var.container_port
  to_port                      = var.container_port
  ip_protocol                  = "tcp"
}

# Tasks pull from ECR and read SSM and CloudWatch over public AWS endpoints (no
# VPC endpoints in this demo, they cost per hour), and the optional live mode
# calls the model API. HTTPS only.
# trivy:ignore:AVD-AWS-0104
resource "aws_vpc_security_group_egress_rule" "https_out" {
  security_group_id = aws_security_group.task.id
  description       = "HTTPS to AWS APIs and the model provider"
  cidr_ipv4         = "0.0.0.0/0"
  from_port         = 443
  to_port           = 443
  ip_protocol       = "tcp"
}

resource "aws_ecs_service" "this" {
  name            = var.name
  cluster         = aws_ecs_cluster.this.id
  task_definition = aws_ecs_task_definition.this.arn
  desired_count   = var.desired_count
  launch_type     = "FARGATE"

  deployment_minimum_healthy_percent = 100
  deployment_maximum_percent         = 200

  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }

  network_configuration {
    subnets          = var.subnet_ids
    security_groups  = [aws_security_group.task.id]
    assign_public_ip = var.assign_public_ip
  }

  load_balancer {
    target_group_arn = var.target_group_arn
    container_name   = local.container_name
    container_port   = var.container_port
  }

  # Autoscaling owns the running count after the first apply.
  lifecycle {
    ignore_changes = [desired_count]
  }
}

resource "aws_appautoscaling_target" "this" {
  service_namespace  = "ecs"
  resource_id        = "service/${aws_ecs_cluster.this.name}/${aws_ecs_service.this.name}"
  scalable_dimension = "ecs:service:DesiredCount"
  min_capacity       = var.desired_count
  max_capacity       = var.max_count
}

resource "aws_appautoscaling_policy" "cpu" {
  name               = "${var.name}-cpu"
  policy_type        = "TargetTrackingScaling"
  service_namespace  = aws_appautoscaling_target.this.service_namespace
  resource_id        = aws_appautoscaling_target.this.resource_id
  scalable_dimension = aws_appautoscaling_target.this.scalable_dimension

  target_tracking_scaling_policy_configuration {
    target_value = 70

    predefined_metric_specification {
      predefined_metric_type = "ECSServiceAverageCPUUtilization"
    }
  }
}
