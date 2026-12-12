variable "region" {
  type    = string
  default = "us-east-1"
}

variable "name" {
  description = "Name prefix for every resource. bootstrap's app_name must match it."
  type        = string
  default     = "rag-dev"
}

variable "azs" {
  type    = list(string)
  default = ["us-east-1a", "us-east-1b"]
}

variable "enable_nat" {
  description = "One NAT gateway for private-subnet egress. demo.tfvars turns it off."
  type        = bool
  default     = true
}

variable "tasks_in_public_subnets" {
  description = "Demo mode: run tasks in public subnets with public IPs, so no NAT gateway is needed."
  type        = bool
  default     = false

  validation {
    condition     = var.tasks_in_public_subnets || var.enable_nat
    error_message = "Tasks in private subnets need the NAT gateway (enable_nat = true) to pull the image."
  }
}

# No default and never in a committed file: pass it with -var or a git-ignored
# *.auto.tfvars. Validated in modules/alb.
variable "allowed_cidrs" {
  description = "IPv4 ranges allowed to reach the load balancer."
  type        = list(string)
}

variable "certificate_arn" {
  description = "ACM certificate for HTTPS; null means HTTP-only demo mode."
  type        = string
  default     = null
}

variable "image" {
  description = "ECR image by digest or sha-<commit> tag. Validated in modules/ecs_service."
  type        = string
}

variable "desired_count" {
  type    = number
  default = 2
}

# Names, never values. The load balancer is public, so the API key is required.
variable "api_key_parameter_name" {
  description = "SSM SecureString parameter NAME holding the API key, created by hand outside Terraform."
  type        = string
  nullable    = false

  validation {
    condition     = trimspace(var.api_key_parameter_name) != ""
    error_message = "api_key_parameter_name must be set: the load balancer is public, so the API needs its key."
  }
}

variable "model_key_parameter_name" {
  description = "SSM SecureString parameter NAME for the live-mode model key; null keeps the offline provider. Refused unless image_includes_gemini is true."
  type        = string
  default     = null
}

variable "image_includes_gemini" {
  description = "True only for an image built with the `gemini` extra. The Dockerfile in this repo does not build one."
  type        = bool
  default     = false
}
