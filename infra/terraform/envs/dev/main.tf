# The dev environment: wires the network, registry, load balancer and ECS
# service together. Written and mock-tested (tests/), never applied by this
# repo. See docs/aws-deploy-decision.md for the one-off manual run.

provider "aws" {
  region = var.region

  default_tags {
    tags = {
      project    = "eval-gated-rag-deploy"
      managed_by = "terraform"
      stack      = var.name
    }
  }
}

module "network" {
  source = "../../modules/network"

  name       = var.name
  azs        = var.azs
  enable_nat = var.enable_nat
}

module "ecr" {
  source = "../../modules/ecr"

  name = var.name
}

module "alb" {
  source = "../../modules/alb"

  name              = var.name
  vpc_id            = module.network.vpc_id
  vpc_cidr          = module.network.vpc_cidr
  public_subnet_ids = module.network.public_subnet_ids
  allowed_cidrs     = var.allowed_cidrs
  certificate_arn   = var.certificate_arn
}

module "ecs_service" {
  source = "../../modules/ecs_service"

  name                     = var.name
  region                   = var.region
  vpc_id                   = module.network.vpc_id
  subnet_ids               = var.tasks_in_public_subnets ? module.network.public_subnet_ids : module.network.private_subnet_ids
  assign_public_ip         = var.tasks_in_public_subnets
  alb_security_group_id    = module.alb.security_group_id
  target_group_arn         = module.alb.target_group_arn
  ecr_repository_arn       = module.ecr.repository_arn
  image                    = var.image
  desired_count            = var.desired_count
  api_key_parameter_name   = var.api_key_parameter_name
  model_key_parameter_name = var.model_key_parameter_name
  image_includes_gemini    = var.image_includes_gemini

  # The service can only attach to the target group once a listener uses it.
  depends_on = [module.alb]
}
