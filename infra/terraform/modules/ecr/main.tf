# Container registry for the API image. Tags are immutable, so a tag such as
# sha-abc1234 always means the same image bytes.

resource "aws_ecr_repository" "this" {
  name                 = var.name
  image_tag_mutability = "IMMUTABLE"

  image_scanning_configuration {
    scan_on_push = true
  }

  # AES-256 with an AWS-owned key. The same image is published publicly on
  # GHCR, so a customer-managed KMS key would add a monthly cost and a key
  # policy to explain, and protect nothing secret.
  # trivy:ignore:AVD-AWS-0033
  encryption_configuration {
    encryption_type = "AES256"
  }
}

resource "aws_ecr_lifecycle_policy" "this" {
  repository = aws_ecr_repository.this.name

  policy = jsonencode({
    rules = [{
      rulePriority = 1
      description  = "Keep the newest ${var.keep_images} images"
      selection = {
        tagStatus   = "any"
        countType   = "imageCountMoreThan"
        countNumber = var.keep_images
      }
      action = { type = "expire" }
    }]
  })
}
