mock_provider "aws" {
  source = "./tests/mocks"
}
mock_provider "local" {}

variables {
  alert_email = "guardian@example.com"
}

run "creates_seven_arm64_lambdas_apis_cognito_and_iot_rules" {
  command = apply

  assert {
    condition = length(aws_lambda_function.fn) == 7 && toset(keys(aws_lambda_function.fn)) == toset([
      "portal_api", "device_api", "ingest", "pairing", "vision_check", "handin_check", "report",
    ])
    error_message = "Expected all seven ParentSense Lambda functions."
  }

  assert {
    condition = (
      aws_lambda_function.fn["portal_api"].handler == "parentsense_cloud.portal.handler.handler" &&
      aws_lambda_function.fn["device_api"].handler == "parentsense_cloud.device.handler.handler" &&
      aws_lambda_function.fn["ingest"].handler == "parentsense_cloud.ingest.handler.handler" &&
      aws_lambda_function.fn["pairing"].handler == "parentsense_cloud.pairing.handler.handler" &&
      aws_lambda_function.fn["vision_check"].handler == "parentsense_cloud.vision.handler.handler" &&
      aws_lambda_function.fn["handin_check"].handler == "parentsense_cloud.handin.handler.handler" &&
      aws_lambda_function.fn["report"].handler == "parentsense_cloud.report.handler.handler"
    )
    error_message = "Lambda handler names must match the frozen WP05/WP06 names."
  }

  assert {
    condition = alltrue([
      for fn in values(aws_lambda_function.fn) :
      fn.runtime == "python3.12" && toset(fn.architectures) == toset(["arm64"]) && length(fn.vpc_config) == 0
    ])
    error_message = "All Lambdas must run Python 3.12 on arm64 with no vpc_config."
  }

  assert {
    condition = alltrue([
      for route in values(aws_apigatewayv2_route.portal_v1) : route.authorization_type == "JWT"
    ]) && aws_apigatewayv2_authorizer.portal_jwt.authorizer_type == "JWT"
    error_message = "Expected every Portal API route to use a Cognito JWT authorizer."
  }

  assert {
    condition = (
      sort([for route in values(aws_apigatewayv2_route.portal_v1) : route.route_key]) ==
      sort(["DELETE /v1/{proxy+}", "GET /v1/{proxy+}", "PATCH /v1/{proxy+}", "POST /v1/{proxy+}"])
    )
    error_message = "Portal API routes must list methods explicitly: no ANY or OPTIONS route, so CORS preflights skip the JWT authorizer."
  }

  assert {
    condition     = aws_apigatewayv2_route.device_proxy.authorization_type == "AWS_IAM" && aws_apigatewayv2_route.device_vision_check.authorization_type == "AWS_IAM"
    error_message = "Expected both Device API routes to use AWS_IAM authorization."
  }

  assert {
    condition = (
      strcontains(aws_iot_topic_rule.ingest.sql, "FROM 'parentsense/v1/+/+' WHERE topic(4) <> 'cmd'") &&
      strcontains(aws_iot_topic_rule.ingest_cmd_ack.sql, "FROM 'parentsense/v1/+/cmd/ack'")
    )
    error_message = "Expected the general ingest rule to exclude cmd and a separate rule to handle cmd/ack."
  }

  assert {
    condition     = strcontains(aws_iot_topic_rule.pairing.sql, "$aws/things/+/shadow/name/settings/update/accepted")
    error_message = "Expected IoT pairing rule on settings/update/accepted."
  }

  assert {
    condition     = one(aws_s3_bucket_notification.media_handins.lambda_function).filter_prefix == "handins/"
    error_message = "Expected S3 ObjectCreated notification on handins/ prefix."
  }
}
