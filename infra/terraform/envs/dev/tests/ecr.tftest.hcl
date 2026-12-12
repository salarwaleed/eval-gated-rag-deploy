# modules/ecr: immutable tags, scan on push, bounded history.

mock_provider "aws" {
  source = "./tests/mocks"
}

run "immutable_and_scanned" {
  command = apply

  module {
    source = "../../modules/ecr"
  }

  variables {
    name = "rag-test"
  }

  assert {
    condition     = aws_ecr_repository.this.image_tag_mutability == "IMMUTABLE"
    error_message = "ECR tags must be immutable."
  }

  assert {
    condition     = aws_ecr_repository.this.image_scanning_configuration[0].scan_on_push
    error_message = "ECR must scan on push."
  }

  assert {
    condition     = jsondecode(aws_ecr_lifecycle_policy.this.policy).rules[0].selection.countNumber == 10
    error_message = "The lifecycle rule must keep the last 10 images."
  }
}
