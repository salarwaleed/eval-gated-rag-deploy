variable "name" {
  description = "Name of the cluster, service, task family, log group and roles."
  type        = string
}

variable "region" {
  description = "AWS region, used in SSM parameter ARNs and the log driver."
  type        = string
}

variable "vpc_id" {
  type = string
}

variable "subnet_ids" {
  description = "Subnets the tasks run in: private normally, public in demo mode."
  type        = list(string)
}

variable "assign_public_ip" {
  description = "Give each task a public address. Only for demo mode, where there is no NAT gateway."
  type        = bool
  default     = false
}

variable "alb_security_group_id" {
  description = "The only source allowed to reach the tasks."
  type        = string
}

variable "target_group_arn" {
  type = string
}

variable "ecr_repository_arn" {
  description = "The one repository the execution role may pull from."
  type        = string
}

variable "image" {
  description = "Image to run, by digest (repo@sha256:...) or by commit tag (repo:sha-<hex>). Never latest."
  type        = string

  validation {
    condition     = can(regex("(@sha256:[0-9a-f]{64}|:sha-[0-9a-f]{7,40})$", var.image))
    error_message = "image must end in @sha256:<digest> or :sha-<commit>; mutable tags such as latest are refused."
  }
}

variable "container_port" {
  type    = number
  default = 8000
}

variable "cpu" {
  description = "Task CPU units."
  type        = number
  default     = 256
}

variable "memory" {
  description = "Task memory in MiB."
  type        = number
  default     = 512
}

variable "desired_count" {
  description = "Tasks to run, and the autoscaling minimum."
  type        = number
  default     = 2

  validation {
    condition     = var.desired_count >= 2
    error_message = "desired_count must be at least 2 so a deploy or a zone loss never drops to zero."
  }
}

variable "max_count" {
  description = "Autoscaling maximum."
  type        = number
  default     = 4
}

variable "log_retention_days" {
  type    = number
  default = 30
}

# Names only. The values are SecureStrings created by hand, outside Terraform.
variable "api_key_parameter_name" {
  description = "SSM SecureString parameter NAME (not value) holding the API key, for example /rag/api-key."
  type        = string
  nullable    = false

  validation {
    condition     = can(regex("^/[A-Za-z0-9_./-]+$", var.api_key_parameter_name))
    error_message = "api_key_parameter_name must be a non-empty SSM parameter name starting with /. The load balancer is public, so the API key is required."
  }
}

variable "model_key_parameter_name" {
  description = "SSM SecureString parameter NAME for the live-mode model key. Null keeps the offline provider. Setting it switches the task to RAG_PROVIDER=gemini, so it is refused unless image_includes_gemini is true."
  type        = string
  default     = null

  validation {
    condition     = var.model_key_parameter_name == null || can(regex("^/[A-Za-z0-9_./-]+$", var.model_key_parameter_name))
    error_message = "model_key_parameter_name must be null or an SSM parameter name starting with /."
  }

  validation {
    condition     = var.model_key_parameter_name == null || var.image_includes_gemini
    error_message = "A model key switches the task to the Gemini provider, but the image does not include it: the CI image is built without the gemini extra. Leave model_key_parameter_name null, or build an image with the extra and set image_includes_gemini = true."
  }
}

variable "image_includes_gemini" {
  description = "True only for an image built with the `gemini` extra. The Dockerfile in this repo does not build one."
  type        = bool
  default     = false
  nullable    = false
}
