variable "region" {
  type    = string
  default = "us-east-1"
}

variable "app_name" {
  description = "Must equal var.name in envs/dev: the deploy role is scoped to resources with this name."
  type        = string
  default     = "rag-dev"
}

variable "state_bucket_name" {
  description = "Globally unique name for the Terraform state bucket. No default: S3 names are global."
  type        = string
}

variable "github_repository" {
  type    = string
  default = "salarwaleed/eval-gated-rag-deploy"
}

variable "github_environment" {
  type    = string
  default = "production"
}
