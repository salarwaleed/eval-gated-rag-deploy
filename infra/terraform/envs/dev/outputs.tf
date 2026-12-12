output "load_balancer_dns_name" {
  value = module.alb.dns_name
}

output "ecr_repository_url" {
  value = module.ecr.repository_url
}

output "ecs_cluster_arn" {
  value = module.ecs_service.cluster_arn
}

output "ecs_service_name" {
  value = module.ecs_service.service_name
}
