variable "name" {
  description = "Repository name."
  type        = string
}

variable "keep_images" {
  description = "How many images the lifecycle rule keeps; older ones expire."
  type        = number
  default     = 10

  validation {
    condition     = var.keep_images >= 1
    error_message = "keep_images must be at least 1."
  }
}
