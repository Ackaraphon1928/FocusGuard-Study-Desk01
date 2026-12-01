mock_provider "aws" {
  override_data {
    target = data.aws_caller_identity.current
    values = {
      account_id = "123456789012"
    }
  }
}

mock_provider "local" {}

variables {
  alert_email = "guardian@example.com"
}

run "creates_14_dynamodb_tables_and_private_media_bucket" {
  command = plan

  assert {
    condition = length(aws_dynamodb_table.tables) == 14 && toset(keys(aws_dynamodb_table.tables)) == toset([
      "households", "memberships", "students", "devices", "pairing_codes",
      "assignments", "windows", "timeline", "handins", "evidence",
      "reports", "commands", "ingest_dedupe", "audit",
    ])
    error_message = "Expected all 14 frozen DynamoDB tables."
  }

  assert {
    condition     = alltrue([for t in values(aws_dynamodb_table.tables) : t.billing_mode == "PAY_PER_REQUEST"])
    error_message = "Expected every DynamoDB table to use PAY_PER_REQUEST billing."
  }

  assert {
    condition = alltrue([
      for name in ["pairing_codes", "commands", "ingest_dedupe"] :
      one(aws_dynamodb_table.tables[name].ttl).enabled && one(aws_dynamodb_table.tables[name].ttl).attribute_name == "expires_at"
    ])
    error_message = "Expected TTL on expires_at for pairing_codes, commands, and ingest_dedupe."
  }

  assert {
    condition     = anytrue([for g in aws_dynamodb_table.tables["assignments"].global_secondary_index : g.name == "by_id" && anytrue([for ks in g.key_schema : ks.attribute_name == "assignment_id" && ks.key_type == "HASH"])])
    error_message = "Expected assignments table to have GSI by_id on assignment_id."
  }

  assert {
    condition     = anytrue([for g in aws_dynamodb_table.tables["devices"].global_secondary_index : g.name == "by_household" && anytrue([for ks in g.key_schema : ks.attribute_name == "household_id" && ks.key_type == "HASH"])])
    error_message = "Expected devices table to have GSI by_household on household_id."
  }

  assert {
    condition     = anytrue([for g in aws_dynamodb_table.tables["handins"].global_secondary_index : g.name == "by_assignment" && anytrue([for ks in g.key_schema : ks.attribute_name == "assignment_id" && ks.key_type == "HASH"])])
    error_message = "Expected handins table to have GSI by_assignment on assignment_id."
  }

  assert {
    condition = (
      aws_s3_bucket_public_access_block.media.block_public_acls &&
      aws_s3_bucket_public_access_block.media.block_public_policy &&
      aws_s3_bucket_public_access_block.media.ignore_public_acls &&
      aws_s3_bucket_public_access_block.media.restrict_public_buckets
    )
    error_message = "Expected all four S3 public access block flags to be true."
  }

  assert {
    condition = (
      length(aws_s3_bucket_lifecycle_configuration.media.rule) == 2 &&
      toset([for r in aws_s3_bucket_lifecycle_configuration.media.rule : one(r.filter).prefix]) == toset(["handins/", "evidence/"]) &&
      alltrue([for r in aws_s3_bucket_lifecycle_configuration.media.rule : r.status == "Enabled" && one(r.expiration).days == 30])
    )
    error_message = "Expected two enabled 30-day lifecycle expiry rules for handins/ and evidence/."
  }
}

run "gemini_config_is_scoped_to_each_checker" {
  command = plan

  variables {
    handin_gemini = {
      project_id             = "handin-project"
      aws_credentials_config = "handin-federation"
    }
    vision_gemini = {
      project_id             = "vision-project"
      aws_credentials_config = "vision-federation"
    }
  }

  assert {
    condition = (
      local.lambda_gemini_env.handin_check.GEMINI_PROJECT_ID == "handin-project" &&
      local.lambda_gemini_env.handin_check.GEMINI_AWS_CREDENTIALS == "handin-federation" &&
      local.lambda_gemini_env.vision_check.GEMINI_PROJECT_ID == "vision-project" &&
      local.lambda_gemini_env.vision_check.GEMINI_AWS_CREDENTIALS == "vision-federation" &&
      toset(keys(local.lambda_gemini_env)) == toset(["handin_check", "vision_check", "report"])
    )
    error_message = "Each checker must receive only its own Gemini project and federation configuration; report falls back to the hand-in configuration."
  }
}

run "report_reuses_handin_gemini_unless_set" {
  command = plan

  variables {
    handin_gemini = {
      project_id             = "handin-project"
      aws_credentials_config = "handin-federation"
    }
  }

  assert {
    condition = (
      local.lambda_gemini_env.report.GEMINI_PROJECT_ID == "handin-project" &&
      local.lambda_gemini_env.report.GEMINI_AWS_CREDENTIALS == "handin-federation" &&
      !contains(keys(local.lambda_gemini_env), "vision_check") &&
      aws_lambda_function.fn["report"].environment[0].variables["GEMINI_PROJECT_ID"] == "handin-project" &&
      aws_lambda_function.fn["report"].environment[0].variables["GEMINI_AWS_CREDENTIALS"] == "handin-federation"
    )
    error_message = "The report Lambda must reuse the hand-in Gemini configuration when report_gemini is unset."
  }
}

run "explicit_report_gemini_wins" {
  command = plan

  variables {
    handin_gemini = {
      project_id             = "handin-project"
      aws_credentials_config = "handin-federation"
    }
    report_gemini = {
      project_id             = "report-project"
      aws_credentials_config = "report-federation"
    }
  }

  assert {
    condition = (
      local.lambda_gemini_env.report.GEMINI_PROJECT_ID == "report-project" &&
      local.lambda_gemini_env.report.GEMINI_AWS_CREDENTIALS == "report-federation"
    )
    error_message = "An explicit report_gemini must override the hand-in fallback."
  }
}

run "no_gemini_config_means_no_report_gemini_env" {
  command = plan

  assert {
    condition = (
      length(local.lambda_gemini_env) == 0 &&
      !contains(keys(aws_lambda_function.fn["report"].environment[0].variables), "GEMINI_PROJECT_ID") &&
      !contains(keys(aws_lambda_function.fn["report"].environment[0].variables), "GEMINI_AWS_CREDENTIALS")
    )
    error_message = "Without any Gemini configuration the report Lambda must get no Gemini environment."
  }
}
