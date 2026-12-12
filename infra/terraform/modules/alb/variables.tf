variable "name" {
  description = "Name of the load balancer, its target group and security group (32 characters at most)."
  type        = string

  validation {
    condition     = length(var.name) <= 32
    error_message = "name must be 32 characters or fewer (AWS limit for load balancers)."
  }
}

variable "vpc_id" {
  type = string
}

variable "vpc_cidr" {
  description = "VPC range; the load balancer may only send to the task port inside it."
  type        = string
}

variable "public_subnet_ids" {
  type = list(string)
}

variable "target_port" {
  description = "Container port the target group forwards to."
  type        = number
  default     = 8000
}

variable "health_check_path" {
  description = "Readiness path: a task gets traffic only once its index is built."
  type        = string
  default     = "/readyz"
}

variable "certificate_arn" {
  description = "ACM certificate for HTTPS. Null means demo mode: HTTP only."
  type        = string
  default     = null
}

# No default on purpose: whoever applies this must say who may connect.
variable "allowed_cidrs" {
  description = "IPv4 ranges allowed to reach the load balancer. In HTTP-only mode each must be /24 or narrower."
  type        = list(string)
  nullable    = false

  validation {
    condition     = length(var.allowed_cidrs) > 0 && alltrue([for c in var.allowed_cidrs : can(cidrnetmask(c))])
    error_message = "allowed_cidrs must list at least one IPv4 range in CIDR form."
  }

  # Plain HTTP sends the API key in clear, so demo mode must not be open to
  # the internet or to a wide range.
  validation {
    condition = var.certificate_arn != null || alltrue([
      for c in var.allowed_cidrs : can(cidrnetmask(c)) && tonumber(split("/", c)[1]) >= 24
    ])
    error_message = "Without certificate_arn (HTTP only) every allowed_cidrs entry must be /24 or narrower; 0.0.0.0/0 is refused."
  }
}
