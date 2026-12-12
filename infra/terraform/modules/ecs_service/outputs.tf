output "cluster_arn" {
  value = aws_ecs_cluster.this.arn
}

output "service_name" {
  value = aws_ecs_service.this.name
}

output "execution_role_arn" {
  value = aws_iam_role.execution.arn
}

output "task_role_arn" {
  value = aws_iam_role.task.arn
}

output "task_security_group_id" {
  value = aws_security_group.task.id
}

output "ingress_source_security_group_id" {
  description = "The one security group allowed to reach the tasks."
  value       = aws_vpc_security_group_ingress_rule.from_alb.referenced_security_group_id
}

output "network" {
  description = "Where the tasks run: subnets and whether they get a public IP."
  value       = one(aws_ecs_service.this.network_configuration)
}
