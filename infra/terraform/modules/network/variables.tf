variable "name" {
  description = "Name prefix for every resource in this module."
  type        = string
}

variable "cidr" {
  description = "VPC address range. Subnets are /24s carved out of it."
  type        = string
  default     = "10.0.0.0/16"

  validation {
    condition     = can(cidrnetmask(var.cidr)) && tonumber(split("/", var.cidr)[1]) <= 16
    error_message = "cidr must be an IPv4 range of /16 or wider."
  }
}

variable "azs" {
  description = "Exactly two availability zones, one public and one private subnet in each."
  type        = list(string)

  validation {
    condition     = length(var.azs) == 2 && length(distinct(var.azs)) == 2
    error_message = "azs must list exactly two different availability zones."
  }
}

variable "enable_nat" {
  description = "Create one NAT gateway so private subnets can reach the internet. Off in demo mode."
  type        = bool
  default     = true
}

variable "flow_log_retention_days" {
  description = "How long VPC flow logs are kept."
  type        = number
  default     = 30
}
