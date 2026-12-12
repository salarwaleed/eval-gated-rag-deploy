variable "role_name" {
  type = string
}

variable "oidc_provider_arn" {
  description = "ARN of the token.actions.githubusercontent.com identity provider."
  type        = string
}

variable "github_repository" {
  description = "owner/name of the only repository whose jobs may assume the role."
  type        = string

  validation {
    condition     = can(regex("^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$", var.github_repository))
    error_message = "github_repository must be owner/name with no wildcard."
  }
}

variable "github_environment" {
  description = "The only GitHub environment whose jobs may assume the role."
  type        = string
  default     = "production"

  validation {
    condition     = can(regex("^[A-Za-z0-9_.-]+$", var.github_environment))
    error_message = "github_environment must be a plain name with no wildcard."
  }
}

variable "ecr_repository_arn" {
  type = string
}

variable "ecs_cluster_arn" {
  type = string
}

variable "task_definition_family_arn" {
  description = "Task definitions of the one family, for example arn:aws:ecs:<region>:<account>:task-definition/<family>:*."
  type        = string

  validation {
    condition     = can(regex("^arn:aws:ecs:[a-z0-9-]+:[0-9]{12}:task-definition/[A-Za-z0-9_-]+:\\*$", var.task_definition_family_arn))
    error_message = "task_definition_family_arn must name one family, every revision (ending in :*), and nothing wider."
  }
}

variable "ecs_service_arn" {
  type = string
}

variable "pass_role_arns" {
  description = "The task execution role and task role, and nothing else."
  type        = list(string)

  validation {
    condition     = length(var.pass_role_arns) == 2 && alltrue([for a in var.pass_role_arns : !strcontains(a, "*")])
    error_message = "pass_role_arns must be exactly the two task roles, with no wildcard."
  }
}
