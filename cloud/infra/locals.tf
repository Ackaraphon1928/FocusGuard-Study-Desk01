data "aws_caller_identity" "current" {}

data "aws_region" "current" {}

locals {
  name_prefix = "ps-${var.stage}"

  tags = {
    project = "parentsense"
    stage   = var.stage
  }
}
