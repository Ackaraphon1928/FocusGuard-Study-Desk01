locals {
  bedrock_region = var.bedrock_region != "" ? var.bedrock_region : data.aws_region.current.region
  region_name    = data.aws_region.current.region
  account_id     = data.aws_caller_identity.current.account_id

  bedrock_resources = [
    "arn:aws:bedrock:*::foundation-model/*",
    "arn:aws:bedrock:*:${local.account_id}:inference-profile/*",
  ]

  lambda_common_env = merge(
    {
      STAGE                   = var.stage
      MEDIA_BUCKET            = aws_s3_bucket.media.bucket
      INFLUX_URL              = local.influx_url
      INFLUX_TOKEN_PARAMETER  = local.influx_token_parameter
      IOT_DATA_ENDPOINT       = data.aws_iot_endpoint.data.endpoint_address
      BEDROCK_REGION          = local.bedrock_region
      BEDROCK_VISION_MODEL_ID = var.bedrock_vision_model_id
      BEDROCK_TEXT_MODEL_ID   = var.bedrock_text_model_id
    },
    { for k, t in aws_dynamodb_table.tables : "TABLE_${upper(k)}" => t.name }
  )

  lambda_specs = {
    portal_api = {
      handler = "parentsense_cloud.portal.handler.handler"
      timeout = 15
      memory  = 256
      statements = [
        {
          Sid    = "DynamoDBReadWrite"
          Effect = "Allow"
          Action = [
            "dynamodb:GetItem",
            "dynamodb:PutItem",
            "dynamodb:UpdateItem",
            "dynamodb:DeleteItem",
            "dynamodb:Query",
            "dynamodb:TransactWriteItems",
          ]
          Resource = flatten([
            for k in [
              "households", "memberships", "students", "devices", "pairing_codes",
              "assignments", "windows", "timeline", "handins", "evidence",
              "reports", "commands", "audit",
            ] : [aws_dynamodb_table.tables[k].arn, "${aws_dynamodb_table.tables[k].arn}/index/*"]
          ])
        },
        {
          Sid    = "IoTShadowsAndCommands"
          Effect = "Allow"
          Action = ["iot:GetThingShadow", "iot:UpdateThingShadow", "iot:Publish"]
          Resource = [
            "arn:aws:iot:${local.region_name}:${local.account_id}:thing/*",
            "arn:aws:iot:${local.region_name}:${local.account_id}:topic/parentsense/v1/*/cmd",
          ]
        },
        {
          Sid    = "MediaReadDelete"
          Effect = "Allow"
          Action = ["s3:GetObject", "s3:DeleteObject"]
          Resource = [
            "${aws_s3_bucket.media.arn}/handins/*",
            "${aws_s3_bucket.media.arn}/evidence/*",
          ]
        },
      ]
    }
    device_api = {
      handler = "parentsense_cloud.device.handler.handler"
      timeout = 15
      memory  = 256
      statements = [
        {
          Sid    = "DynamoDBReadWrite"
          Effect = "Allow"
          Action = ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem", "dynamodb:Query"]
          Resource = flatten([
            for k in ["devices", "assignments", "handins", "evidence", "timeline", "audit"] :
            [aws_dynamodb_table.tables[k].arn, "${aws_dynamodb_table.tables[k].arn}/index/*"]
          ])
        },
        {
          Sid    = "IoTShadowsAndHandinResult"
          Effect = "Allow"
          Action = ["iot:GetThingShadow", "iot:Publish"]
          Resource = [
            "arn:aws:iot:${local.region_name}:${local.account_id}:thing/*",
            "arn:aws:iot:${local.region_name}:${local.account_id}:topic/parentsense/v1/*/handin/result",
          ]
        },
        {
          Sid    = "MediaPutGet"
          Effect = "Allow"
          Action = ["s3:PutObject", "s3:GetObject"]
          Resource = [
            "${aws_s3_bucket.media.arn}/handins/*",
            "${aws_s3_bucket.media.arn}/evidence/*",
          ]
        },
      ]
    }
    ingest = {
      handler = "parentsense_cloud.ingest.handler.handler"
      timeout = 15
      memory  = 256
      statements = [
        {
          Sid    = "DynamoDBIngest"
          Effect = "Allow"
          Action = ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem", "dynamodb:DeleteItem", "dynamodb:Query"]
          Resource = flatten([
            for k in ["devices", "assignments", "windows", "timeline", "commands", "ingest_dedupe"] :
            [aws_dynamodb_table.tables[k].arn, "${aws_dynamodb_table.tables[k].arn}/index/*"]
          ])
        },
        {
          Sid      = "ReadInfluxToken"
          Effect   = "Allow"
          Action   = ["ssm:GetParameter"]
          Resource = ["arn:aws:ssm:${local.region_name}:${local.account_id}:parameter${local.influx_token_parameter}"]
        },
      ]
    }
    pairing = {
      handler = "parentsense_cloud.pairing.handler.handler"
      timeout = 15
      memory  = 256
      statements = [
        {
          Sid    = "DynamoDBPairing"
          Effect = "Allow"
          Action = ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem"]
          Resource = [
            aws_dynamodb_table.tables["devices"].arn,
            aws_dynamodb_table.tables["pairing_codes"].arn,
          ]
        },
      ]
    }
    vision_check = {
      handler = "parentsense_cloud.vision.handler.handler"
      timeout = 30
      memory  = 512
      statements = [
        {
          Sid    = "DynamoDBVision"
          Effect = "Allow"
          Action = ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem", "dynamodb:Query"]
          Resource = flatten([
            for k in ["devices", "assignments", "audit"] :
            [aws_dynamodb_table.tables[k].arn, "${aws_dynamodb_table.tables[k].arn}/index/*"]
          ])
        },
        {
          Sid      = "BedrockVision"
          Effect   = "Allow"
          Action   = ["bedrock:InvokeModel"]
          Resource = local.bedrock_resources
        },
      ]
    }
    handin_check = {
      handler = "parentsense_cloud.handin.handler.handler"
      timeout = 60
      memory  = 1024
      statements = [
        {
          Sid    = "DynamoDBHandin"
          Effect = "Allow"
          Action = ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem", "dynamodb:Query"]
          Resource = flatten([
            for k in ["devices", "assignments", "handins", "windows", "timeline"] :
            [aws_dynamodb_table.tables[k].arn, "${aws_dynamodb_table.tables[k].arn}/index/*"]
          ])
        },
        {
          Sid      = "ReadHandinObjects"
          Effect   = "Allow"
          Action   = ["s3:GetObject"]
          Resource = ["${aws_s3_bucket.media.arn}/handins/*"]
        },
        {
          Sid      = "PublishHandinResult"
          Effect   = "Allow"
          Action   = ["iot:Publish"]
          Resource = ["arn:aws:iot:${local.region_name}:${local.account_id}:topic/parentsense/v1/*/handin/result"]
        },
        {
          Sid      = "BedrockHandin"
          Effect   = "Allow"
          Action   = ["bedrock:InvokeModel"]
          Resource = local.bedrock_resources
        },
      ]
    }
    report = {
      handler = "parentsense_cloud.report.handler.handler"
      timeout = 60
      memory  = 512
      statements = [
        {
          Sid    = "DynamoDBReportRead"
          Effect = "Allow"
          Action = ["dynamodb:GetItem", "dynamodb:Query"]
          Resource = flatten([
            for k in ["households", "students", "devices", "assignments", "windows", "timeline", "handins"] :
            [aws_dynamodb_table.tables[k].arn, "${aws_dynamodb_table.tables[k].arn}/index/*"]
          ])
        },
        {
          Sid      = "DynamoDBReportWrite"
          Effect   = "Allow"
          Action   = ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem"]
          Resource = [aws_dynamodb_table.tables["reports"].arn]
        },
        {
          Sid      = "BedrockReport"
          Effect   = "Allow"
          Action   = ["bedrock:InvokeModel"]
          Resource = local.bedrock_resources
        },
      ]
    }
  }
}

resource "aws_iam_role" "lambda" {
  for_each = local.lambda_specs
  name     = "${local.name_prefix}-lambda-${each.key}"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "AllowLambda"
        Effect = "Allow"
        Principal = {
          Service = "lambda.amazonaws.com"
        }
        Action = "sts:AssumeRole"
      }
    ]
  })
}

resource "aws_iam_role_policy_attachment" "lambda_logs" {
  for_each   = local.lambda_specs
  role       = aws_iam_role.lambda[each.key].name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

resource "aws_iam_role_policy" "lambda" {
  for_each = local.lambda_specs
  name     = "${local.name_prefix}-lambda-${each.key}"
  role     = aws_iam_role.lambda[each.key].id

  policy = jsonencode({
    Version   = "2012-10-17"
    Statement = each.value.statements
  })
}

resource "aws_cloudwatch_log_group" "lambda" {
  for_each          = local.lambda_specs
  name              = "/aws/lambda/${local.name_prefix}-${each.key}"
  retention_in_days = 14
}

resource "aws_lambda_function" "fn" {
  for_each = local.lambda_specs

  function_name    = "${local.name_prefix}-${each.key}"
  role             = aws_iam_role.lambda[each.key].arn
  runtime          = "python3.12"
  architectures    = ["arm64"]
  handler          = each.value.handler
  timeout          = each.value.timeout
  memory_size      = each.value.memory
  filename         = "${path.module}/${var.lambda_zip}"
  source_code_hash = filebase64sha256("${path.module}/${var.lambda_zip}")

  environment {
    variables = each.key == "handin_check" && var.handin_gemini != null ? merge(local.lambda_common_env, {
      HANDIN_GEMINI_PROJECT     = var.handin_gemini.project_id
      HANDIN_GEMINI_CREDENTIALS = var.handin_gemini.aws_credentials_config
    }) : local.lambda_common_env
  }

  depends_on = [aws_cloudwatch_log_group.lambda]
}
